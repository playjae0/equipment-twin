"""R5 규칙 resolver·전체 통로 시험.
완료 기준: 전 도면에서 명세 생성까지 중단 없이 완료, 규칙 자리 정답률 목표 달성, D0 유닛 위치 오차 최대 ≤ 5 mm."""
import json
from pathlib import Path

import pytest

from eqtwin.cli import main
from eqtwin.pipeline.run import Pipeline, default_runner
from eqtwin.score.site_scorers import by_site, stroke_ends
from eqtwin.sites.base import SiteInput
from eqtwin.sites.registry import SiteRegistry
from eqtwin.sites.rules import default_rules
from eqtwin.sites.rules.unit_rules import contact_class, s21_stroke
from mock.build import write_bundle
from mock.eval_sites import RULE_SITES, TARGETS, e2e, fixture_for_llm_sites, single_site, table
from mock.eval_verify import truth_spec

KD = [("m1", "d0"), ("m1", "d1"), ("m2", "d0"), ("m2", "d1")]
REG = SiteRegistry.load()


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    root = tmp_path_factory.mktemp("r5")
    return {(k, d): write_bundle(root, k, d, 3) for k, d in KD}


def _files(b: Path):
    lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
    return lab, [b / s["file"] for s in lab["sheets"]]


def test_rule_set_covers_planned_sites():
    """R5 규칙 자리 = LLM 전용 자리(S08, S20)와 진단·태그 자리(S22~S25)를 뺀 19개. R7에서 S22~S24 규칙 추가."""
    assert sorted(default_rules()) == sorted(RULE_SITES + ["S22", "S23", "S24", "S26"])  # R11 S26 처리 가능성
    assert set(TARGETS) == set(RULE_SITES)
    for s in RULE_SITES:
        assert REG.get(s).scorer and REG.scorer(s)


@pytest.mark.parametrize("kind,diff", KD)
def test_single_site_targets(bundles, kind, diff):
    """앞 자리 정답 고정, 규칙만 실행했을 때 자리별 정답률이 목표 이상."""
    rows = table(single_site(bundles[(kind, diff)]))
    assert {r["site"] for r in rows} == set(RULE_SITES)
    for r in rows:
        assert r["met"], r


@pytest.mark.parametrize("kind,diff", KD)
def test_e2e_matches_truth(bundles, kind, diff):
    """전체 통로: 명세 생성·검사 통과, 자기 대조 통과, 유닛 위치 오차 ≤ 5 mm, 누락 없음."""
    r = e2e(bundles[(kind, diff)])
    s = r["summary"]
    assert s["error"] is None and s["units"] > 0 and not s["validation_errors"]
    assert s["verify_ok"] == s["verify_sheets"] > 0
    assert s["human_queue"] == 0 and s["provisional"] == 0
    assert not r["pos_missing"] and r["pos_err_max"] is not None and r["pos_err_max"] <= 5.0
    assert min(r["sites"].values()) >= 0.9, r["sites"]


def test_e2e_spec_fields(bundles):
    """통로 명세의 부모·형상·관절·반복이 정답 명세와 같다."""
    for b in bundles.values():
        lab, files = _files(b)
        spec = Pipeline(default_runner(fixture_for_llm_sites(lab))).run(files).spec
        truth = {u.id: u for u in truth_spec(b).units}
        got = {u.id: u for u in spec.units}
        assert set(got) == set(truth)
        for k, t in truth.items():
            g = got[k]
            assert g.parent == t.parent, k
            assert g.shape.kind == t.shape.kind, k
            assert (g.repeat is None) == (t.repeat is None), k
            if t.joint is not None:
                assert g.joint is not None and g.joint.type == t.joint.type, k
                assert [round(x) for x in g.joint.range or []] == [round(x) for x in t.joint.range or []], k


def test_pipeline_without_llm_goes_to_human_queue(bundles):
    """LLM·fixture가 없으면 S08·S20은 사람 확인 큐로 가고, 통로는 멈추지 않는다."""
    _, files = _files(bundles[("m2", "d1")])
    res = Pipeline(default_runner()).run(files)
    s = res.summary()
    assert s["error"] is None and res.spec is not None
    sites = {k.split("|")[0] for k in res.runner.queue.items}
    assert sites == {"S08", "S20"}
    assert s["open_issues"] == s["human_queue"]


def test_pipeline_survives_broken_sheet(bundles, tmp_path):
    """깨진 DXF가 섞여도 예외로 멈추지 않고 결과(오류 포함)를 돌려준다."""
    _, files = _files(bundles[("m1", "d0")])
    bad = tmp_path / "M1-0003-009.dxf"
    bad.write_text("not a dxf", encoding="utf-8")
    res = Pipeline(default_runner()).run(files + [bad])
    assert res.spec is not None and res.error is None
    assert len(res.skipped) == 1 and res.skipped[0].startswith(bad.name)
    assert any("건너뜀" in i.message for i in res.issues)
    assert Pipeline(default_runner()).run([bad]).error is not None


def test_cli_pipeline(bundles, tmp_path):
    b = bundles[("m1", "d1")]
    out = tmp_path / "out"
    assert main(["pipeline", str(b), "--out", str(out), "--fixture", str(b / "labels.json")]) == 0
    for f in ("spec.json", "model.glb", "calls.jsonl", "human_queue.json", "report.json"):
        assert (out / f).exists(), f
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["verify_ok"] == rep["summary"]["verify_sheets"]


def test_contact_class():
    # a가 b 윗면에 얹힘
    assert contact_class((0, 0, 100), (10, 10, 120), (0, 0, 0), (50, 50, 100))[0] == 3
    # b가 a 위에 얹힘(반대 관계)
    assert contact_class((0, 0, 0), (50, 50, 100), (0, 0, 100), (10, 10, 120))[0] == -1
    # 옆면 접촉
    assert contact_class((50, 0, 0), (60, 10, 10), (0, 0, 0), (50, 50, 50))[0] == 2
    # 떨어짐
    assert contact_class((60, 0, 0), (70, 10, 10), (0, 0, 0), (50, 50, 50))[0] == 0


@pytest.mark.parametrize("notes,hanging,rng", [
    (["X STROKE 1200"], False, [0, 1200]),
    (["Z STROKE 300"], True, [-300, 0]),
    (["ROTATION -90~90 DEG"], False, [-90, 90]),
])
def test_s21_stroke(notes, hanging, rng):
    p = s21_stroke(REG.get("S21"), SiteInput(site_id="S21", scope_id="unit:U01",
                                             context={"notes": notes, "hanging": hanging}))
    assert p is not None and p.output["range"] == rng
    assert stroke_ends(p.output, {"range": rng, "home": p.output["home"]}) == 1.0


def test_scorers_tolerant():
    v = lambda x: {"values": [{"param": "height", "method": "measured", "value": x}]}  # noqa: E731
    assert by_site("S16")(v(101.0), v(100.0)) == 1.0
    assert by_site("S16")(v(110.0), v(100.0)) == 0.0
    assert by_site("S18")({"pos": [0, 0, 4.0], "rot": [0, 0, 0]}, {"pos": [0, 0, 0], "rot": [0, 0, 0]}) == 1.0
    assert by_site("S18")({"pos": [0, 0, 9.0], "rot": [0, 0, 0]}, {"pos": [0, 0, 0], "rot": [0, 0, 0]}) < 1.0


PUBLIC = Path(__file__).resolve().parent.parent / "samples" / "public"


@pytest.mark.skipif(not any(PUBLIC.glob("*.dxf")), reason="공개 샘플 없음(tools/fetch_public_samples.py)")
def test_pipeline_on_public_samples_never_crashes():
    """설비 도면이 아닌 공개 DXF에서도 통로가 예외 없이 끝나고, 모르는 것은 사람 확인 큐로 보낸다."""
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    for f in sorted(PUBLIC.glob("*.dxf")):
        res = Pipeline(default_runner()).run([f])
        assert res.error is None, (f.name, res.error)
        assert res.summary()["human_queue"] > 0, f.name
