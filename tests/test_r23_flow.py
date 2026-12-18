"""R23 도구형 워크플로우(문서 08): S0 번호·S3 치수 결합·S4 형상·S5 검증 V1~V5, G1 채점.

G1(문서 08 10.3) = 세트 A에서 정답 계획 → S3~S5 통과, 부피 IoU ≥ 0.98, 틀린 계획 통과 0.
전체 45장은 `python run.py mock gen-seta --seeds 0-4` → `mock eval-flow`로 잰다. 여기서는 시드 0의 9종.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from eqtwin.cli import main
from eqtwin.flow.index import build_index
from eqtwin.flow.plan import check_plan, normalize
from eqtwin.flow.run import run_flow
from eqtwin.flow.shapes import build_part, shape_mesh
from eqtwin.geom import parts as P
from eqtwin.io.dxf_parser import parse_dxf
from mock.eval_flow import eval_set, inside
from mock.set_a import KINDS, gen_set, resolve_plan


@pytest.fixture(scope="module")
def seta(tmp_path_factory):
    root = tmp_path_factory.mktemp("seta")
    gen_set(root, seeds=[0])
    return root


def _load(root: Path, name: str):
    d = root / name / f"{name}.dxf"
    idx = build_index(parse_dxf(str(d)).ir, name)
    rec = json.loads((root / name / "truth.json").read_text(encoding="utf-8"))
    return d, idx, rec


def test_set_a_generates_all_kinds(seta):
    names = sorted(p.name for p in seta.iterdir() if p.is_dir())
    assert len(names) == len(KINDS) == 9
    for n in names:
        rec = json.loads((seta / n / "truth.json").read_text(encoding="utf-8"))
        assert rec["oracle"] and rec["wrong"]
        assert (seta / n / "truth.glb").exists()


def test_g1_seed0(seta):
    r = eval_set(seta)
    assert r["n"] == 9
    assert r["oracle_pass"] == 9, r["false_reject"]
    assert r["oracle_iou_ok"] == 9 and r["oracle_iou_min"] >= 0.98
    assert r["wrong_pass"] == []
    assert r["wrong_n"] >= 20
    assert r["G1"]


def test_index_numbers(seta):
    _, idx, _ = _load(seta, "plate_s000")
    j = idx.json()
    assert {r["view"] for r in j["regions"] if r["kind"] == "view"} >= {"front", "top"}
    assert all(c["id"].startswith("C") for c in j["circles"])
    assert all(l["id"].startswith("L") for l in j["loops"])
    assert len(j["circles"]) >= 5


def test_plan_check_errors(seta):
    _, idx, _ = _load(seta, "tube_s000")
    errs = check_plan({"parts": [{"base": {"kind": "cylinder", "axis": "Z", "ref": {"d": "D99"}},
                                  "features": [{"kind": "hole", "circles": ["C77"]}]}]}, idx)
    assert any("D99" in e for e in errs) and any("C77" in e for e in errs)
    assert check_plan({"parts": [{"base": {"kind": "sphere"}}]}, idx)
    assert check_plan({"parts": []}, idx)


def test_lathe_apex_and_bore():
    cone = P.part_mesh("lathe", {"axis": "Z", "length": 20, "profile": [[0, 10], [20, 0]]})
    assert cone.is_watertight and abs(cone.volume - np.pi * 100 * 20 / 3) / (np.pi * 100 * 20 / 3) < 0.02
    tube = P.part_mesh("lathe", {"axis": "Z", "length": 30, "profile": [[0, 10], [30, 10]],
                                    "inner": [[0, 4], [30, 4]]})
    assert tube.is_watertight and abs(tube.volume - np.pi * (100 - 16) * 30) / (np.pi * 84 * 30) < 0.02


def test_inside_matches_volume(seta):
    _, idx, rec = _load(seta, "flange_s000")
    shape, _ = build_part(normalize(resolve_plan(rec["oracle"], idx))["parts"][0], idx)
    m = shape_mesh(shape)
    lo, hi = m.bounds
    pts = np.random.default_rng(1).uniform(lo, hi, (8000, 3))
    frac = inside(m, pts).mean()
    assert abs(frac - m.volume / np.prod(hi - lo)) < 0.02


def test_run_flow_files_and_cli(seta, tmp_path):
    d, idx, rec = _load(seta, "cone_s000")
    plan = resolve_plan(rec["oracle"], idx)
    rep = run_flow(d, tmp_path / "a", plan=plan)
    assert rep["ok"] and rep["pass"]
    for f in ("index.json", "plan.json", "bound.json", "shape.json", "model.glb", "verify.json", "report.json"):
        assert (tmp_path / "a" / f).exists(), f
    assert [s["stage"] for s in rep["stages"]] == ["S0", "S1", "S2", "S3", "S4", "S5"]
    # 계획 없음·잘못된 번호 → report에 이유, 예외 없음
    rep = run_flow(d, tmp_path / "b")
    assert not rep["ok"] and "계획" in rep["error"]
    rep = run_flow(d, tmp_path / "c", plan={"parts": [{"base": {"kind": "cone", "axis": "Z", "ref": {"height": "D99"}}}]})
    assert not rep["ok"] and (tmp_path / "c" / "report.json").exists()
    # CLI
    pf = tmp_path / "plan.json"
    pf.write_text(json.dumps(plan), encoding="utf-8")
    assert main(["flow", "--dxf", str(d), "--plan", str(pf), "--out", str(tmp_path / "cli"), "--regions-confirm", "none"]) == 0
    # 틀린 계획은 검증에서 떨어져 0이 아니다
    wrong = resolve_plan(rec["wrong"][sorted(rec["wrong"])[0]], idx)
    pf.write_text(json.dumps(wrong), encoding="utf-8")
    assert main(["flow", "--dxf", str(d), "--plan", str(pf), "--out", str(tmp_path / "cli2"), "--regions-confirm", "none"]) != 0


def test_flow_no_mock_import():
    root = Path(__file__).resolve().parent.parent / "eqtwin" / "flow"
    for f in root.glob("*.py"):
        assert "mock" not in [ln.split()[1].split(".")[0] for ln in f.read_text(encoding="utf-8").splitlines()
                              if ln.startswith(("import ", "from "))], f
