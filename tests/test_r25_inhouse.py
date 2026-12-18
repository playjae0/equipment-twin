"""R25: llm-probe 새 항목(pick·agree·usage), 호출별 토큰·초 한 줄, 그림 설정, 사내 명령 하나(inhouse)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.flow.calls import call_line
from eqtwin.llm.base import LLMRequest, LLMResponse, Message
from eqtwin.llm.clients import MockClient, OpenAIClient
from eqtwin.llm.probe import (build_cases, check_exportable, oracle_for, plan_signature, recommend_flow, run_probe,
                              summarize)


@pytest.fixture(scope="module")
def flow_sheets(tmp_path_factory):
    from mock.probe_sheets import make_flow_sheets
    return make_flow_sheets(tmp_path_factory.mktemp("fs"), quick=True)


@pytest.fixture(scope="module")
def dxf_dir(tmp_path_factory):
    from mock.set_a import gen_set
    d = tmp_path_factory.mktemp("dxf")
    gen_set(d, seeds=[0], kinds=["cone", "tube"])
    return d


def test_pick_agree_cases_and_mock_perfect(flow_sheets, tmp_path):
    cases = build_cases(tmp_path / "w", quick=True, items=("pick", "agree", "usage"), flow_fn=lambda w, q: flow_sheets)
    picks = [c for c in cases if c.item == "pick"]
    agrees = [c for c in cases if c.item == "agree"]
    assert picks and all(len(c.messages[1].images) == 1 for c in picks)
    # 목록 없이 그림만: 사용자 글에 크기·지름 목록이 없다
    assert all("지름 " not in c.messages[1].text.split("형식")[0].replace("지름이", "") for c in picks)
    assert len(agrees) == len(flow_sheets) * 2 * 3 and len({c.cid for c in agrees}) == len(agrees)
    assert {c.meta["temperature"] for c in agrees} == {0.0, 0.3}
    res = run_probe(MockClient(oracle_for(cases)), cases, tmp_path / "o", quick=True, client_kind="mock",
                    log=lambda s: None)
    it = res["items"]
    assert it["pick"]["acc"] == 1.0
    for v in it["agree"]["by_temp"].values():
        assert v["agree"] == 1.0 and v["valid"] == 1.0 and v["kind_ok"] == 1.0 and v["pass"] == 1.0
    assert it["usage"]["with_tokens"] == 0.0 and it["usage"]["keys"] == ["mock_kind"]
    assert check_exportable(res) == []
    y = (tmp_path / "o" / "probe_recommend.yaml").read_text(encoding="utf-8")
    assert "flow:" in y and "temperature:" in y


def test_agree_detects_disagreement_and_usage_tokens(flow_sheets, tmp_path):
    cases = build_cases(tmp_path / "w", quick=True, items=("agree",), flow_fn=lambda w, q: flow_sheets[:1])
    truth = cases[0].truth
    wrong = json.loads(json.dumps(truth))
    wrong["parts"][0]["base"] = {"kind": "box"}

    class Flaky:
        name = "flaky"

        def complete(self, req: LLMRequest) -> LLMResponse:
            t = req.meta["temperature"]
            k = int(req.meta["scope_id"].rsplit("-s", 1)[1])
            ans = wrong if (t > 0 and k == 2) else truth
            return LLMResponse(json.dumps(ans), seconds=0.1, usage={"prompt_tokens": 100, "completion_tokens": 20})

    res = run_probe(Flaky(), cases, tmp_path / "o", quick=True, client_kind="x", log=lambda s: None)
    bt = res["items"]["agree"]["by_temp"]
    assert bt["0.0"]["agree"] == 1.0 and bt["0.3"]["agree"] == 0.0 and bt["0.3"]["kind_ok"] < 1.0
    u = res["items"]["usage"]
    assert u["with_tokens"] == 1.0 and u["in_tokens"] == 100 * len(cases) and "prompt_tokens" in u["keys"]
    rec, why = recommend_flow(res["items"])
    assert rec["temperature"] == 0.0 and "0.3" in why["temperature"]


def test_plan_signature_safe():
    s = plan_signature({"parts": [{"base": {"kind": "cylinder", "axis": "Z"},
                                   "features": [{"kind": "hole", "circles": ["C2", "C3"]}, {"kind": "bore"}]}]})
    assert s == "cylinder:Z:-:bore0+hole2" and check_exportable(s) == []
    assert plan_signature({}) == "invalid"


def test_recommend_flow_defaults_and_ties():
    rec, _ = recommend_flow({})
    assert rec == {"region_px": 1600, "zoom_px": 1024, "max_images": 3, "max_calls": 4, "temperature": 0.0}
    items = {"views": {"by_px": {"1024": {"iou_median": 0.9, "kind_acc": 1.0}, "1600": {"iou_median": 0.9, "kind_acc": 1.0}}},
             "pick": {"by_px": {"1024": {"acc": 0.5}, "1600": {"acc": 0.8}}},
             "images": {"by_n": {"1": {"all_ok": 1.0}, "2": {"all_ok": 1.0}, "4": {"all_ok": 0.0}}}}
    rec, _ = recommend_flow(items)
    assert rec["region_px"] == 1600 and rec["zoom_px"] == 1600 and rec["max_images"] == 2


def test_openai_temperature_from_meta():
    import httpx
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["temperature"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}})
    c = OpenAIClient("http://x/v1", "m", api_key_env="", transport=httpx.MockTransport(handler), temperature=0.0)
    c.complete(LLMRequest([Message("user", "a")]))
    c.complete(LLMRequest([Message("user", "a")], meta={"temperature": 0.3}))
    assert seen == [0.0, 0.3]


def test_call_line_measured_and_estimated():
    row = {"n": 3, "stage": "S2", "prompt_tokens": 1200, "completion_tokens": 80, "est_in_tokens": 999,
           "est_out_tokens": 50, "seconds": 2.5, "n_images": 2, "ok": True}
    ln = call_line(row)
    assert "입력   1200" in ln and "출력    80" in ln and "실측" in ln and "2.5초" in ln and "그림 2" in ln
    row.update(prompt_tokens=None, completion_tokens=None)
    assert "추정" in call_line(row) and "999" in call_line(row)


def test_flow_echo_and_look(dxf_dir, tmp_path):
    from eqtwin.flow.run import run_flow
    dxf = next(dxf_dir.rglob("*.dxf"))
    lines = []
    rep = run_flow(dxf, tmp_path / "o", client=MockClient(None), confirm="none", on_call=lines.append,
                   look={"zoom_px": 768, "region_px": 900, "max_images": 1})
    assert len(lines) == rep["llm"]["total"]["calls"] > 0 and all(l.strip().startswith("LLM") for l in lines)
    rows = [json.loads(x) for x in (tmp_path / "o" / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    s1 = [r for r in rows if r["stage"] == "S1"]
    s2 = [r for r in rows if r["stage"] == "S2"]
    run_flow(dxf, tmp_path / "d", client=MockClient(None), confirm="none")
    d1 = [json.loads(x) for x in (tmp_path / "d" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
          if json.loads(x)["stage"] == "S1"]
    # S1 그림 크기는 region_px에 비례한다(긴 변이 아님): 900/1600 비율로 줄어야 한다.
    assert s1 and d1 and abs(s1[0]["image_px"] / d1[0]["image_px"] - 900 / 1600) < 0.02
    assert s2 and all(r["n_images"] <= 1 and r["image_px"] <= 768 for r in s2)


def test_config_flow_block():
    f = load_config(None)["flow"]
    assert f == {"region_px": 1600, "zoom_px": 1024, "max_images": 3, "max_calls": 4}


def test_inhouse_mock_end_to_end(dxf_dir, tmp_path, capsys):
    out = tmp_path / "ih"
    assert main(["inhouse", str(dxf_dir), "--llm", "mock", "--out", str(out)]) == 0
    text = capsys.readouterr().out
    for k in ("[1/5]", "[2/5]", "[3/5]", "[4/5]", "[5/5]", "반출할 것", "LLM  1 S1"):
        assert k in text
    exp = out / "export"
    assert sorted(p.name for p in exp.iterdir()) == ["flow_bench_summary.json", "flow_bench_summary.md",
                                                     "inhouse.json", "probe.json"]
    ih = json.loads((exp / "inhouse.json").read_text(encoding="utf-8"))
    assert ih["steps"] == {"check": "ok", "probe": "ok", "config": "ok", "bench": "ok", "export": "ok"}
    assert ih["bench"]["sheets"] == 2 and check_exportable(ih) == []
    for p in exp.iterdir():   # 도면 이름·경로가 반출 묶음에 없다
        t = p.read_text(encoding="utf-8")
        assert "cone_s000" not in t and str(dxf_dir) not in t
    assert (out / "config_used.yaml").exists() and (out / "bench" / "S001" / "report.json").exists()


def test_inhouse_stops_on_fail(tmp_path, capsys):
    assert main(["inhouse", str(tmp_path), "--llm", "none", "--out", str(tmp_path / "o")]) == 1
    text = capsys.readouterr().out
    assert "[FAIL] LLM 설정" in text and "[2/5]" not in text
    ih = json.loads((tmp_path / "o" / "export" / "inhouse.json").read_text(encoding="utf-8"))
    assert ih["steps"] == {"check": "fail"} and ih["checks"]["llm"] == "FAIL"


def test_inhouse_skip_probe_no_dxf(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert main(["inhouse", str(tmp_path / "empty"), "--llm", "mock", "--probe", "skip",
                 "--out", str(tmp_path / "o")]) == 1
    text = capsys.readouterr().out
    assert "건너뜀" in text and "DXF 0개" in text


def test_lock_diff_reads_markers(tmp_path):
    from eqtwin.inhouse import lock_diff
    p = tmp_path / "lock.txt"
    p.write_text("# c\npyyaml==0.0.1 ; python_version >= '3.10'\nno-such-pkg-xyz==1.0\n", encoding="utf-8")
    missing, other = lock_diff(p)
    assert missing == ["no-such-pkg-xyz"] and other and other[0].startswith("pyyaml 0.0.1->")
