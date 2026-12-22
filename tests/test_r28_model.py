"""R28 S2~S6: 투영 대조·치수 재측정, 오답 거부, 헬퍼, 파이프라인 고리(실행 오류 수정·S6·최선 후보), 빼고 돌리기."""
import tempfile
from pathlib import Path

import ezdxf
import pytest

from eqtwin.cad import export as E
from eqtwin.cad.sandbox import run_code
from eqtwin.llm import ScriptClient
from eqtwin.llm.answers import extract_code
from eqtwin.llm.calls import CallLog, Caller
from eqtwin.model.bench import oracle_client, run_bench
from eqtwin.model.features import feature_recall
from eqtwin.model.mutants import make_mutants
from eqtwin.model.pipeline import run_part
from eqtwin.model.verify import verify
from eqtwin.read import run as RR
from eqtwin.testset.gen import MODELS_DIR, run_model

WORK = Path(tempfile.mkdtemp(prefix="r28_"))
GOOD_M02 = 'import cadquery as cq\n\n\ndef build(dwg):\n    return dwg.extrude_profile("front", "L1")\n'


def _ans(code):
    return '```json\n{"part": "t", "views": {}, "plan": [], "assumed": []}\n```\n```python\n' + code + "```\n"


def _part(testset, name):
    out, _ = testset
    return RR.read_file(out / f"{name}.dxf")["parts"][0]


@pytest.mark.parametrize("name", ["m01_l_bracket", "m07_flange", "m12_guide_rail"])
def test_truth_passes_and_dims_match(testset, name):
    truth, _ = run_model(name, WORK)
    v = verify(_part(testset, name), truth)
    assert v["pass"] and v["dims_ok"] == v["dims_checked"] > 0


@pytest.mark.parametrize("name", ["m04_stepped_shaft", "m13_bearing_housing"])
def test_mutants_rejected(testset, name):
    truth, _ = run_model(name, WORK)
    part = _part(testset, name)
    k = [0]

    def run(code):
        k[0] += 1
        r = run_code(code, {}, WORK / f"{name}_m{k[0]}")
        return E.to_origin(E.load(r.brep)) if r.ok else None
    ms = make_mutants(MODELS_DIR / f"{name}.py", 3, run,
                      lambda s: E.volume_iou(s, truth) >= 0.9999 and E.stats(s)["bbox"] == E.stats(truth)["bbox"])
    assert len(ms) == 3
    assert all(not verify(part, m["shape"])["pass"] for m in ms)


def test_extract_code_after_json_block():
    code, why = extract_code(_ans(GOOD_M02))
    assert why is None and "def build" in code and "```" not in code


def test_safe_fillet_failure_is_warning(tmp_path):
    code = ('import cadquery as cq\n\n\ndef build(dwg):\n    b = cq.Workplane("XY").box(10, 10, 10)\n'
            '    return dwg.safe_fillet(b, "|Z", 50)\n')
    r = run_code(code, {"size": [10, 10, 10]}, tmp_path)
    assert r.ok and r.stats["warnings"][0]["code"] == "fillet_failed"


def _run(part, answers, tmp_path, **lim):
    log = CallLog(tmp_path, "script")
    return run_part(part, Caller(ScriptClient(answers=[_ans(a) for a in answers]), log), tmp_path, lim), log


def test_exec_fix_loop_capped_and_recovers(testset, tmp_path):
    part = _part(testset, "m02_z_frame")
    bad = 'import cadquery as cq\n\n\ndef build(dwg):\n    return dwg.extrude_profile("front", "L99")\n'
    r, log = _run(part, [bad, bad, GOOD_M02], tmp_path / "a")
    assert r["code"] == "MODEL_PASS" and r["calls"] == {"S2": 1, "exec_fix": 2, "shape_fix": 0}
    r, _ = _run(part, [bad, bad, bad, GOOD_M02], tmp_path / "b")
    assert r["code"] == "MODEL_FAIL" and r["calls"]["exec_fix"] == 2
    assert log.totals()["total"]["calls"] == 3


def test_shape_fix_capped_and_best_kept(testset, tmp_path):
    part = _part(testset, "m02_z_frame")
    near = GOOD_M02.replace('return dwg.extrude_profile("front", "L1")', 'return dwg.extrude_profile("front", "L1", depth=110)')
    far = GOOD_M02.replace('return dwg.extrude_profile("front", "L1")',
                           'return cq.Workplane("XY").box(80, 120, 30, centered=False)')
    r, _ = _run(part, [near, far, far, far], tmp_path)
    assert r["code"] == "MODEL_BEST" and r["calls"]["shape_fix"] == 3 and r["best"] == 1
    assert (tmp_path / "model.py").read_text(encoding="utf-8") == near
    assert (tmp_path / "model.step").exists() and (tmp_path / "verify.json").exists()


def test_llm_unset_is_code_not_error(testset, tmp_path):
    r = run_part(_part(testset, "m02_z_frame"), None, tmp_path)
    assert r["code"] == "LLM_UNSET"


@pytest.mark.parametrize("what", ["dims", "title", "symbol", "hidden"])
def test_strip_optional_model_runs_to_end(testset, tmp_path, what):
    out, _ = testset
    d = ezdxf.readfile(out / "m11_step_support.dxf")
    hit = {"dims": lambda e: e.dxftype() == "DIMENSION", "title": lambda e: e.dxf.layer == "TITLE" and e.dxftype() != "INSERT",
           "symbol": lambda e: e.dxftype() == "INSERT", "hidden": lambda e: e.dxf.layer == "HIDDEN"}[what]
    for e in [e for e in d.modelspace() if hit(e)]:
        d.modelspace().delete_entity(e)
    part = RR.read_doc(d)["parts"][0]
    log = CallLog(tmp_path, "script")
    r = run_part(part, Caller(oracle_client("m11_step_support"), log), tmp_path)
    assert r["code"] in ("MODEL_PASS", "MODEL_BEST")


def test_bench_script_base_subset(testset, tmp_path):
    out, _ = testset
    rep = run_bench(out, "script", tmp_path, only=["m01_l_bracket", "m05_pocket_plate", "m14_cone_nozzle",
                                                    "v06_dim_override"], log=lambda s: None)
    s = rep["summary"]["all"]
    assert s["s5_pass"] == 4 and s["iou_ge_095"] == 4
    v06 = next(r for r in rep["rows"] if r["sheet"] == "v06_dim_override")
    assert v06["s5"]


def test_feature_recall_detects_missing_holes():
    truth, _ = run_model("m11_step_support", WORK)
    import cadquery as cq
    blank = cq.Workplane("XZ").polyline([(0, 0), (90, 0), (90, 20), (60, 20), (60, 40), (30, 40), (30, 60), (0, 60)]).close().extrude(-50)
    assert feature_recall("m11_step_support", truth, truth)["by_kind"]["hole"] == [2, 2]
    assert feature_recall("m11_step_support", truth, E.to_origin(blank.val()))["by_kind"]["hole"] == [0, 2]
