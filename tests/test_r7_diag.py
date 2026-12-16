"""R7 진단 루프 시험.
완료 기준: 루프 종료 100%, 악화 패치 되돌림 100%, oracle Mock 회복률 ≥ 90%, 통과 판정 후 기준 미달 0건."""
import json
from pathlib import Path

import pytest

from eqtwin.cli import main
from eqtwin.diag.loop import run_loop
from eqtwin.diag.patch import PatchError, apply_patch, spec_diff, spec_matches
from eqtwin.diag.report import SheetSrc, verify_run
from eqtwin.diag.rules import diag_rules, diagnose, s24_rule, validate_s22, validate_s23
from eqtwin.sites.base import Proposal, SiteInput
from eqtwin.sites.io_models import S22Out, S23Out
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from eqtwin.sites.resolvers import RuleResolver
from mock.build import write_bundle
from mock.eval_diag import run as eval_run
from mock.eval_verify import load_ir, sheet_inputs, truth_spec
from mock.inject import ERROR_TYPES, inject

REG = SiteRegistry.load()


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("r7")
    write_bundle(r, "m1", "d0", 0)
    write_bundle(r, "m2", "d0", 1)
    return r


def _case(root, name, kind):
    b = root / name
    lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
    roots = [x["root_unit"] for x in lab["sheets"] if x["root_unit"]]
    srcs = [SheetSrc(load_ir(p), si) for p, si in sheet_inputs(b)]
    truth = truth_spec(b)
    sp, rec = (truth, None) if kind is None else inject(truth, kind, lab["meta"]["seed"], roots)
    return b, srcs, truth, sp, rec


def _rule_runner(extra=None):
    res = {"rule": RuleResolver(diag_rules())}
    res.update(extra or {})
    return SiteRunner(REG, res)


# ---- 패치 ---------------------------------------------------------------------------------
def test_patch_ops_and_errors(root):
    _, _, truth, _, _ = _case(root, "m1_d0_s000", None)
    leaf = next(u.id for u in truth.units if not any(c.parent == u.id for c in truth.units) and u.parent)
    s2 = apply_patch(truth, [{"op": "replace", "path": f"/units/{leaf}/attach/pos/0", "value": 7.0},
                             {"op": "replace", "path": f"/units/{leaf}/name", "value": "N"}])
    assert s2.unit(leaf).attach.pos[0] == 7.0 and s2.unit(leaf).name == "N"
    assert truth.unit(leaf).name != "N"                                   # 원본 불변
    s3 = apply_patch(truth, [{"op": "remove", "path": f"/units/{leaf}"}])
    assert leaf not in {u.id for u in s3.units}
    s4 = apply_patch(s3, [{"op": "add", "path": f"/units/{leaf}",
                           "value": truth.unit(leaf).model_dump(mode="json")}])
    assert spec_matches(s4, truth)
    root_id = next(u.id for u in truth.units if u.parent is None)
    bad = [([], "빈"), ([{"op": "replace", "path": "/units/NOPE/name", "value": "x"}], "없는"),
           ([{"op": "replace", "path": "/equipment/id", "value": "x"}], "형식"),
           ([{"op": "replace", "path": f"/units/{leaf}/id", "value": "x"}], "수정할 수 없는"),
           ([{"op": "remove", "path": f"/units/{root_id}"}], "자식"),
           ([{"op": "add", "path": f"/units/{leaf}", "value": {}}], "이미"),
           ([{"op": "replace", "path": f"/units/{leaf}/parent", "value": "ZZ"}], "부모")]
    for ops, word in bad:
        with pytest.raises(PatchError, match=word):
            apply_patch(truth, ops)


@pytest.mark.parametrize("kind", ERROR_TYPES)
def test_spec_diff_roundtrip(root, kind):
    _, _, truth, sp, _ = _case(root, "m2_d0_s001", kind)
    ops = spec_diff(sp, truth)
    assert ops and spec_matches(apply_patch(sp, ops), truth)
    assert spec_diff(truth, truth) == []


# ---- 대조 보고·진단 ---------------------------------------------------------------------------
def test_report_truth_and_position(root):
    _, srcs, truth, sp, rec = _case(root, "m1_d0_s000", "position")
    v0 = verify_run(truth, srcs)
    assert v0.ok and v0.defect == 0.0 and not v0.report["flags"]
    v = verify_run(sp, srcs)
    assert not v.ok and v.defect > 0
    ax = rec["detail"].split("[")[1][0]
    assert v.report["units"][rec["unit"]]["d_center"][ax] == pytest.approx(-50.0, abs=0.5)


@pytest.mark.parametrize("kind", ERROR_TYPES)
def test_diagnose_names_injected_unit(root, kind):
    _, srcs, _, sp, rec = _case(root, "m1_d0_s000", kind)
    causes = diagnose(verify_run(sp, srcs).report, sp)
    assert causes and causes[0]["unit"] == rec["unit"]
    if kind != "scale":                    # 축척 오류는 크기 오류로도 읽힐 수 있다(둘 다 같은 패치로 회복)
        assert causes[0]["type"] == kind


# ---- 루프 ---------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ERROR_TYPES)
def test_rule_loop(root, kind):
    _, srcs, truth, sp, rec = _case(root, "m1_d0_s000", kind)
    runner = _rule_runner()
    r = run_loop(sp, srcs, runner)
    if kind == "missing_unit":            # 규칙은 유닛을 새로 만들지 않는다 → 사람 확인
        assert r.status == "handoff" and r.queued and r.queued[0].startswith("S23|")
        assert r.spec is sp
    else:
        assert r.status == "pass" and r.final.ok and spec_matches(r.spec, truth)
        assert all(a.action == "accepted" for a in r.attempts)


class _Fake:
    kind = "llm"

    def __init__(self, fn):
        self.fn, self.calls = fn, 0

    def resolve(self, site, inp):
        self.calls += 1
        return self.fn(site, inp)


def test_worse_patch_rolled_back(root):
    _, srcs, _, sp, rec = _case(root, "m1_d0_s000", "position")
    u = sp.unit(rec["unit"])

    def fn(site, inp):
        if site.id == "S22":
            return Proposal(output={"causes": [{"type": "position", "unit": u.id}]}, confidence=0.9)
        return Proposal(output={"patch": [{"op": "replace", "path": f"/units/{u.id}/attach/pos",
                                           "value": [p + 300.0 for p in u.attach.pos]}]}, confidence=0.95)
    r = run_loop(sp, srcs, SiteRunner(REG, {"llm": _Fake(fn)}), kinds=("llm",))
    assert r.status == "handoff" and "되돌려짐" in r.reason
    assert [a.action for a in r.attempts] == ["rolled_back"]
    assert r.attempts[0].defect_after > r.attempts[0].defect_before
    assert r.spec is sp and r.final.defect == r.initial_defect


def test_rule_rollback_then_llm(root):
    """규칙 패치가 되돌려지면 같은 상태에서 규칙은 다시 쓰지 않고 LLM으로 넘어간다."""
    _, srcs, truth, sp, rec = _case(root, "m1_d0_s000", "position")
    bad_rule = RuleResolver(dict(diag_rules(), S23=lambda s, i: Proposal(
        output={"patch": [{"op": "replace", "path": f"/units/{rec['unit']}/attach/pos", "value": [0.0, 0.0, -999.0]}]},
        confidence=0.9)))
    good = _Fake(lambda s, i: Proposal(output={"patch": spec_diff(sp, truth)}, confidence=0.95) if s.id == "S23"
                 else Proposal(output={"causes": [{"type": "position", "unit": rec["unit"]}]}, confidence=0.9))
    r = run_loop(sp, srcs, SiteRunner(REG, {"rule": bad_rule, "llm": good}))
    assert r.status == "pass"
    assert [(a.s23_by, a.action) for a in r.attempts] == [("rule", "rolled_back"), ("llm", "accepted")]


def test_iteration_cap(root):
    """조금씩만 나아지는 패치 → 반복 상한에서 사람 이관."""
    _, srcs, _, sp, rec = _case(root, "m1_d0_s000", "position")
    ax = "XYZ".index(rec["detail"].split("[")[1][0])

    def fn(site, inp):
        if site.id == "S22":
            return Proposal(output={"causes": [{"type": "position", "unit": rec["unit"]}]}, confidence=0.9)
        cur = [u for u in inp.context["spec"]["units"] if u["id"] == rec["unit"]][0]["attach"]["pos"]
        new = list(cur)
        new[ax] -= 5.0
        return Proposal(output={"patch": [{"op": "replace", "path": f"/units/{rec['unit']}/attach/pos",
                                           "value": new}]}, confidence=0.95)
    r = run_loop(sp, srcs, SiteRunner(REG, {"llm": _Fake(fn)}), kinds=("llm",), max_iter=3)
    assert r.status == "handoff" and r.iterations == 3 and "상한" in r.reason
    assert len(r.attempts) == 3 and all(a.action == "accepted" for a in r.attempts)
    assert r.final.defect < r.initial_defect


def test_s24_rule_and_validators(root):
    site = REG.get("S24")

    def st(hist, it, **kw):
        return s24_rule(site, SiteInput(site_id="S24", scope_id="x", context=dict(
            metrics_history=hist, iteration=it, max_iter=5, **kw))).output["status"]
    assert st([{"ok": True, "defect": 0}], 2) == "pass"
    assert st([{"ok": False, "defect": 3}], 1) == "continue"
    assert st([{"ok": False, "defect": 3}], 5) == "handoff"
    assert st([{"ok": False, "defect": 3}], 1, exhausted=True) == "handoff"
    _, srcs, _, sp, _ = _case(root, "m1_d0_s000", "position")
    rep = verify_run(sp, srcs).report
    inp = SiteInput(site_id="S22", scope_id="x", context={"compare_report": rep, "spec": sp.model_dump(mode="json")})
    assert validate_s22(None, inp, S22Out(causes=[]))
    assert validate_s22(None, inp, S22Out.model_validate({"causes": [{"type": "size", "unit": "ZZ9"}]}))
    assert not validate_s22(None, inp, S22Out.model_validate({"causes": [{"type": "size", "unit": sp.units[1].id}]}))
    assert validate_s23(None, inp, S23Out.model_validate({"patch": [{"op": "remove", "path": "/units/ZZ9"}]}))


# ---- 측정(축소판)·통로 연결 -------------------------------------------------------------------------
def test_eval_diag_small(root):
    rep = eval_run(root, configs=["rule", "rule_oracle", "llm_mock50"], bundles=["m1_d0_s000", "m2_d0_s001"])
    s = rep["summary"]
    assert rep["ok"], rep["criteria"]
    assert s["rule_oracle"]["pass"] == 14 and s["rule_oracle"]["truth_match"] == 14
    assert s["rule"]["pass"] >= 12
    assert s["llm_mock50"]["worse_patches"] == s["llm_mock50"]["worse_rolled_back"]


def test_subject_paths(root):
    from mock.eval_diag import subject_paths
    r = subject_paths(root, ["m1_d0_s000"])["modes"]
    for m in ("rule", "llm", "human"):
        assert r[m]["finished"] == 1 and not r[m]["exceptions"], (m, r[m])
    assert r["rule"]["human_queue"] == 0 and r["rule"]["units"] == 9
    assert r["llm"]["by_resolver"] == {"llm": r["llm"]["accepted"]} and r["llm"]["units"] == 9
    assert r["human"]["accepted"] == 0 and r["human"]["human_queue"] > 0


def test_pipeline_diag(root):
    from eqtwin.pipeline.run import Pipeline, default_runner
    b = root / "m1_d0_s000"
    lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
    fx = {(s, sc): v for s in ("S08", "S20") for sc, v in lab["sites"][s].items()}
    pl = Pipeline(default_runner(fx), diag=True)
    res = pl.run(sorted(b.glob("*.dxf")))
    assert res.spec is not None and all(v["ok"] for v in res.verify)
    roots = [x["root_unit"] for x in lab["sheets"] if x["root_unit"]]
    res.spec, rec = inject(res.spec, "size", lab["meta"]["seed"], roots)
    res.verify = pl._self_verify(res)
    assert not all(v["ok"] for v in res.verify)
    pl._diagnose(res)
    assert res.diag["status"] == "pass" and all(v["ok"] for v in res.verify)
    assert any(i.site == "S23" for i in res.issues)


def test_cli_eval_diag(root, tmp_path, capsys):
    rc = main(["mock", "eval-diag", "--out", str(root), "--configs", "rule_oracle", "--bundles", "m1_d0_s000",
               "--report", str(tmp_path / "d.json")])
    out = capsys.readouterr().out
    assert rc == 0 and "rule_oracle" in out and (tmp_path / "d.json").exists()
