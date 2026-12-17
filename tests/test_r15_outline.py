"""R15: 윤곽 기반 형상 판단(S13 outline-1.0). 뷰 윤곽 추출 → 후보(box·cylinder·prism·lathe·hull) → 투영 IoU로 고르기.
LLM은 후보 id만 고르고, 형상은 코드(후처리)가 채운다."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from shapely.geometry import MultiLineString
from shapely.ops import polygonize, unary_union

from eqtwin.geom import parts as P
from eqtwin.llm import LLMResolver, MockClient, envelope_text, serialize_context
from eqtwin.llm.base import LLMResponse
from eqtwin.pipeline import context as C
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from eqtwin.sites.rules import outline as OL
from eqtwin.sites.rules.unit_rules import s13_expand_candidate
from eqtwin.sites.base import SiteInput
from mock.build import write_bundle
from mock.eval_shape import e2e, shape_metrics, single
from mock.eval_sites import load_bundle

REG = SiteRegistry.load()


@pytest.fixture(scope="module")
def d0(tmp_path_factory):
    return write_bundle(tmp_path_factory.mktemp("r15"), "m3", "d0", 0)


@pytest.fixture(scope="module")
def d1(tmp_path_factory):
    return write_bundle(tmp_path_factory.mktemp("r15n"), "m3", "d1", 1)


def _contexts(bundle):
    lab, b = load_bundle(bundle)
    board = C.Board.from_labels(lab["sites"])
    out = {}
    for scope, truth in sorted(lab["sites"]["S13"].items()):
        uid = scope.split(":", 1)[1]
        out[scope] = (C.ctx_s13(b, board, uid), truth["shape"])
    return out


def test_circle_ring_closes_for_polygonize():
    """같은 중심의 원 두 개는 고리 면 1개 + 안쪽 원 면 1개로 나뉘어야 한다(닫힘 점 오차로 면이 사라지던 문제)."""
    outer = OL._circle_ring((0, 0), 50)
    inner = OL._circle_ring((0, 0), 14)
    assert outer[0] == outer[-1]
    faces = list(polygonize(unary_union(MultiLineString([outer, inner]))))
    assert len(faces) == 2
    assert abs(max(f.area for f in faces) - (math.pi * (50 ** 2 - 14 ** 2))) / (math.pi * 2304) < 0.01


def test_candidates_simple_first_and_ids(d0):
    for scope, (ctx, truth) in _contexts(d0).items():
        cands = ctx["candidates"]
        assert cands[0]["id"] == "C1" and cands[0]["kind"] == "box"
        assert [c["id"] for c in cands] == [f"C{i}" for i in range(1, len(cands) + 1)]
        assert all("iou_min" in c for c in cands)
        assert {"outline_summary", "candidate_summary"} <= set(ctx)


def test_rule_single_d0_and_noisy(d0, d1):
    """앞 자리를 정답으로 고정한 S13 단독: 종류·구멍 수 전부, 부피 IoU ≥ 0.98."""
    for b in (d0, d1):
        rows = single(b)
        assert len(rows) == 10
        bad = [r for r in rows if not r["kind_ok"] or not r["holes_ok"] or r["vol_iou"] < 0.98]
        assert not bad, bad


def test_through_hole_judgment(d0):
    """판(prism) 유닛의 원은 다른 뷰 숨은선이 있으면 관통 구멍, 아니면 특징 원."""
    holes_total = 0
    for scope, (ctx, truth) in _contexts(d0).items():
        n_truth = P.hole_count(truth)
        n_out = (sum(len(o["holes"]) for o in ctx["outlines"].values()) if truth["kind"] == "hull"
                 else max((len(o["holes"]) for o in ctx["outlines"].values()), default=0))
        assert n_out == n_truth, (scope, n_out, n_truth)
        holes_total += n_truth
    assert holes_total > 0


def test_postprocess_expands_and_rejects_unknown(d0):
    ctx, truth = next(iter(_contexts(d0).values()))
    inp = SiteInput(site_id="S13", scope_id="unit:U01", context=ctx)
    site = REG.get("S13")
    out = s13_expand_candidate(site, inp, {"candidate": "C1", "shape": {"kind": "box", "params": {}}})
    assert out["shape"]["params"]["size"] == ctx["candidates"][0]["shape"]["params"]["size"]
    with pytest.raises(ValueError):
        s13_expand_candidate(site, inp, {"candidate": "C99", "shape": {"kind": "box", "params": {}}})
    same = {"shape": {"kind": "box", "params": {"size": [1, 2, 3]}}}
    assert s13_expand_candidate(site, inp, dict(same)) == same          # 후보 없이 형상 직접 → 그대로


def test_llm_context_hides_coordinates(d0):
    ctx, _ = next(iter(_contexts(d0).values()))
    text = serialize_context(ctx)
    obj = json.loads(text)
    assert "candidates" not in obj and "outlines" not in obj and "llm_hide" not in obj
    assert "candidate_summary" in obj and "outline_summary" in obj
    assert REG.get("S13").prompt == "S13_shape_approx_v2.md"


def _truth_candidate(ctx, truth):
    same = [c for c in ctx["candidates"] if c["kind"] == truth["kind"]] or ctx["candidates"]
    best = max(same, key=lambda c: P.volume_iou(c["shape"], truth, n=32))
    return best["id"], best["kind"]


def test_mock_llm_picks_candidate_ids(d0, d1):
    """LLM(mock)은 후보 id만 돌려준다 → 후처리가 형상을 채워 정답과 같아진다."""
    for b in (d0, d1):
        cs = _contexts(b)
        answers = {s: _truth_candidate(ctx, t) for s, (ctx, t) in cs.items()}
        client = MockClient(oracle=lambda site, scope: {"candidate": answers[scope][0],
                                                        "shape": {"kind": answers[scope][1], "params": {}}})
        runner = SiteRunner(REG, {"llm": LLMResolver(client, REG)}, overrides={"S13": ["llm", "human"]})
        for scope, (ctx, truth) in cs.items():
            d = runner.run(SiteInput(site_id="S13", scope_id=scope, context=ctx))
            assert d.accepted, scope
            m = shape_metrics(d.call.output["shape"], truth)
            assert m["kind_ok"] and m["vol_iou"] >= 0.98 and m["holes_ok"], (scope, m)


class _Scripted:
    def __init__(self, texts):
        self.texts = list(texts)

    def complete(self, req):
        return LLMResponse(self.texts.pop(0), usage={}, model="scripted")


def test_unknown_candidate_id_is_retried(d0):
    ctx, truth = next(iter(_contexts(d0).values()))
    cid, kind = _truth_candidate(ctx, truth)
    bad = envelope_text({"candidate": "C99", "shape": {"kind": "box", "params": {}}}, 0.95, [])
    good = envelope_text({"candidate": cid, "shape": {"kind": kind, "params": {}}}, 0.95, [])
    res = LLMResolver(_Scripted([bad, good]), REG)
    p = res.resolve(REG.get("S13"), SiteInput(site_id="S13", scope_id="unit:U01", context=ctx))
    assert p is not None and p.output["candidate"] == cid
    assert res.trace[-1]["attempts"] == 2 and "없는 후보" in res.trace[-1]["errors"][0]


def test_box_rule_kept_when_all_views_rect():
    """윤곽이 모두 사각형이면 이전 상자 규칙(M1·M2 결과 유지)."""
    o = {"outer": [[0, 0], [10, 0], [10, 5], [0, 5]], "holes": [], "features": [], "circle": None, "fill": 1.0,
         "size_uv": [10, 5]}
    assert OL.view_kind(o) == "rect"
    assert OL.view_kind(dict(o, fill=0.8)) == "profile"
    assert OL.view_kind(dict(o, holes=[{"c": [5, 2], "r": 1}])) == "profile"


def test_e2e_d0_all_units(d0):
    """전체 통로(S07 블록 윤곽 유닛 포함)로 만든 명세의 형상이 정답과 같다(D0)."""
    rows = e2e(d0)
    bad = [r for r in rows if not r["kind_ok"] or r["vol_iou"] < 0.98]
    assert not bad, bad


def test_e2e_d0_self_compare_ok(d0):
    """자기 대조(verify-1.1): 같은 중심 원(롤러·축)과 구멍 있는 유닛도 도면 실루엣 = 명세 투영."""
    from eqtwin.pipeline.run import Pipeline, default_runner
    from mock.eval_sites import fixture_for_llm_sites
    lab = json.loads((d0 / "labels.json").read_text(encoding="utf-8"))
    res = Pipeline(default_runner(fixture_for_llm_sites(lab))).run([d0 / sh["file"] for sh in lab["sheets"]])
    assert res.verify and all(v["ok"] for v in res.verify), res.verify
    assert min(v["min_view_iou"] for v in res.verify) >= 0.999
