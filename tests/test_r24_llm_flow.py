"""R24 LLM 워크플로우(문서 08): S1 영역 라벨·S2 계획 호출과 복구·S6 수정·호출 계측·exchange 클라이언트.

LLM 자리는 단계 이름(meta site_id = flow.S1 등)을 보고 답하는 대본 클라이언트로 채운다.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eqtwin.flow import regions as RG
from eqtwin.flow.calls import summarize_calls, usage_tokens
from eqtwin.flow.index import build_index
from eqtwin.flow.llm_plan import S2_SYSTEM, candidates, extract_json, ranked_candidates
from eqtwin.flow.run import run_flow
from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.llm.base import LLMResponse
from eqtwin.llm.clients import ExchangeClient, ExchangePending
from mock.set_a import gen_set, resolve_plan


@pytest.fixture(scope="module")
def seta(tmp_path_factory):
    root = tmp_path_factory.mktemp("seta24")
    gen_set(root, seeds=[0], kinds=["cone", "plate", "tube"])
    return root


def _load(root: Path, name: str):
    d = root / name / f"{name}.dxf"
    ir = parse_dxf(str(d)).ir
    rec = json.loads((root / name / "truth.json").read_text(encoding="utf-8"))
    return d, ir, build_index(ir, name), rec


class Script:
    """단계별 답 목록을 차례로 내는 가짜 LLM. 답이 함수면 요청을 받아 글을 만든다."""
    name = "script"

    def __init__(self, answers):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.seen = []

    def complete(self, req):
        stage = req.meta["site_id"].split(".", 1)[1]
        self.seen.append(stage)
        a = self.answers[stage].pop(0)
        text = a(req) if callable(a) else a
        return LLMResponse(text, seconds=0.01, usage={"prompt_tokens": 1000, "completion_tokens": 50})


def _labels(idx):
    return json.dumps({"regions": [{"id": r.id, "kind": r.kind if r.kind in ("view", "frame") else "other",
                                    **({"view": r.view} if r.kind == "view" else {})} for r in idx.regions]})


def test_extract_json_takes_last_object():
    assert extract_json('생각: {"a": 1}\n답:\n```json\n{"parts": []}\n```') == {"parts": []}
    assert extract_json('앞 {"x": 1} 뒤 {"y": {"z": 2}} 끝') == {"y": {"z": 2}}
    assert extract_json("JSON 없음") is None


def test_usage_and_summary():
    assert usage_tokens({"prompt_tokens": 10, "completion_tokens": 3}) == (10, 3)
    assert usage_tokens({"input_tokens": 7, "output_tokens": 2}) == (7, 2)
    assert usage_tokens({}) == (None, None)
    rows = [{"stage": "S1", "prompt_tokens": 100, "completion_tokens": 10, "est_in_tokens": 90, "est_out_tokens": 12,
             "seconds": 1.0, "n_images": 1, "ok": True, "format_retry": 0},
            {"stage": "S2", "prompt_tokens": None, "completion_tokens": None, "est_in_tokens": 500, "est_out_tokens": 40,
             "seconds": 2.5, "n_images": 3, "ok": True, "format_retry": 0}]
    s = summarize_calls(rows)
    assert s["total"]["calls"] == 2 and s["by_stage"]["S2"]["tokens"] == "estimated"
    assert s["total"]["tokens"] == "mixed" and s["by_stage"]["S1"]["tokens"] == "measured"
    assert s["total"]["in_tokens"] == 600 and s["total"]["seconds"] == 3.5


def test_s2_prompt_budget():
    assert len(S2_SYSTEM) <= 2500


def test_given_regions_reproduce_index(seta):
    for name in ("cone_s000", "plate_s000"):
        _, ir, idx, _ = _load(seta, name)
        doc = RG.propose(idx)
        idx2 = build_index(ir, name, regions=RG.given_regions(doc))
        assert [(r.kind, r.view) for r in idx.regions] == [(r.kind, r.view) for r in idx2.regions]
        assert len(idx.loops) == len(idx2.loops) and len(idx.circles) == len(idx2.circles)
        assert len(idx.dims) == len(idx2.dims)


def test_given_regions_relabel_and_outside(seta):
    _, ir, idx, _ = _load(seta, "plate_s000")
    doc = RG.propose(idx)
    top = next(r for r in doc["regions"] if r.get("view") == "top")
    top["view"] = "front"
    other = next(r for r in doc["regions"] if r.get("view") == "front" and r is not top)
    other["kind"], other["view"] = "other", None
    idx2 = build_index(ir, "p", regions=RG.given_regions(doc))
    assert idx2.view_region("front").box == pytest.approx(idx.view_region("top").box, abs=1e-6)
    # 프레임을 빼면 상자 밖 엔티티 경고
    doc2 = RG.propose(idx)
    doc2["regions"] = [r for r in doc2["regions"] if r["kind"] == "view"]
    idx3 = build_index(ir, "p", regions=RG.given_regions(doc2))
    assert any(w.startswith("OUTSIDE_REGIONS") for w in idx3.warnings)


def test_rule_candidates_pass_on_set_a(seta):
    for name in ("cone_s000", "plate_s000", "tube_s000"):
        _, _, idx, _ = _load(seta, name)
        assert candidates(idx)
        assert ranked_candidates(idx)[0]["pass"], name


def test_run_flow_llm_two_calls(seta, tmp_path):
    d, _, idx, rec = _load(seta, "cone_s000")
    plan = resolve_plan(rec["oracle"], idx)
    cl = Script({"S1": [_labels(idx)], "S2": ["계획입니다.\n```json\n" + json.dumps(plan) + "\n```"]})
    rep = run_flow(d, tmp_path / "a", client=cl, confirm="auto")
    assert rep["status"] == "pass", rep
    assert cl.seen == ["S1", "S2"]
    assert rep["llm"]["total"]["calls"] == 2 and rep["llm"]["total"]["in_tokens"] == 2000
    rows = [json.loads(x) for x in (tmp_path / "a" / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["stage"] for r in rows] == ["S1", "S2"] and rows[1]["n_images"] >= 2
    assert (tmp_path / "a" / "llm" / "02_S2_request.txt").exists()
    regs = json.loads((tmp_path / "a" / "regions.json").read_text(encoding="utf-8"))
    assert regs["confirmed"] and regs["confirmed_by"] == "auto"


def test_run_flow_human_check_stops_then_resumes(seta, tmp_path):
    d, _, idx, rec = _load(seta, "cone_s000")
    cl = Script({"S1": [_labels(idx)]})
    rep = run_flow(d, tmp_path / "a", client=cl, confirm="human")
    assert rep["status"] == "needs_region_check" and cl.seen == ["S1"]
    regs = json.loads((tmp_path / "a" / "regions.json").read_text(encoding="utf-8"))
    plan = resolve_plan(rec["oracle"], idx)
    cl2 = Script({"S2": [json.dumps(plan)]})
    rep = run_flow(d, tmp_path / "a", client=cl2, regions=regs, confirm="human")
    assert rep["status"] == "pass" and cl2.seen == ["S2"]


def test_run_flow_retry_then_m6_choice(seta, tmp_path):
    d, _, idx, _ = _load(seta, "plate_s000")
    cl = Script({"S1": [_labels(idx)], "S2": ["형상은 판입니다.", '{"parts":[{"base":{"kind":"box","ref":{"size_x":"D99"}}}]}'],
                 "S2_choice": ['{"pick": 1}']})
    rep = run_flow(d, tmp_path / "a", client=cl, confirm="none")
    assert cl.seen == ["S1", "S2", "S2", "S2_choice"]
    assert rep["status"] == "pass" and rep["llm"]["total"]["calls"] == 4
    assert any("M6" in n or "후보" in n for n in rep["notes"])


def test_run_flow_s6_fix_and_call_cap(seta, tmp_path):
    d, _, idx, rec = _load(seta, "tube_s000")
    good = resolve_plan(rec["oracle"], idx)
    wrong = json.loads(json.dumps(good))
    wrong["parts"][0]["features"] = []          # 속빔 빠짐 → 검증 불통
    cl = Script({"S1": [_labels(idx)], "S2": [json.dumps(wrong)], "S6": [json.dumps(good)]})
    rep = run_flow(d, tmp_path / "a", client=cl, confirm="none")
    assert cl.seen == ["S1", "S2", "S6"] and rep["status"] == "pass" and rep["fixes"] == 1
    # 상한 3이면 S6를 한 번만 하고 끝(틀린 답 반복)
    cl = Script({"S1": [_labels(idx)], "S2": [json.dumps(wrong)], "S6": [json.dumps(wrong)] * 3})
    rep = run_flow(d, tmp_path / "b", client=cl, confirm="none", max_calls=3)
    assert cl.seen == ["S1", "S2", "S6"] and rep["status"] == "fail"


def test_exchange_client_pending_then_answer(seta, tmp_path):
    d, _, idx, _ = _load(seta, "cone_s000")
    ex = tmp_path / "ex"
    rep = run_flow(d, tmp_path / "a", client=ExchangeClient(ex), confirm="none")
    assert rep["status"] == "pending"
    req = Path(rep["pending"])
    assert req.exists() and "[images]" in req.read_text(encoding="utf-8")
    req.with_name(req.name.replace(".request.txt", ".answer.txt")).write_text(_labels(idx), encoding="utf-8")
    rep = run_flow(d, tmp_path / "a", client=ExchangeClient(ex), confirm="none")
    assert rep["status"] == "pending" and Path(rep["pending"]) != req      # 같은 S1 키 재사용, 다음은 S2
    with pytest.raises(ExchangePending):
        ExchangeClient(ex).complete(type("R", (), {"key": lambda s: "k", "messages": []})())
