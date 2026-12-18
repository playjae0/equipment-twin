"""R24 형상 보강(원기둥 + 축 방향 관통 구멍)과 G2 채점기(mock/eval_g2)의 판별력."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eqtwin.flow.index import build_index
from eqtwin.flow.llm_plan import evaluate
from eqtwin.flow.shapes import shape_mesh
from eqtwin.io.dxf_parser import parse_dxf
from mock.eval_flow import load_glb, vol_iou
from mock.eval_g2 import _feat_items, prep, score_s2
from mock.set_a import gen_set, resolve_plan


@pytest.fixture(scope="module")
def seta(tmp_path_factory):
    root = tmp_path_factory.mktemp("seta24g")
    gen_set(root, seeds=[0], kinds=["flange", "tube"])
    return root


def _load(root: Path, name: str):
    d = root / name
    idx = build_index(parse_dxf(str(d / f"{name}.dxf")).ir, name)
    rec = json.loads((d / "truth.json").read_text(encoding="utf-8"))
    return idx, rec, load_glb(d / "truth.glb")


def _cyl(outline, feats, kind="cylinder"):
    base = {"kind": kind, "axis": "Z"}
    if outline:
        base["outline"] = outline
    return {"parts": [{"name": "p", "regions": ["R2", "R3"], "base": base, "features": feats}]}


def test_flange_as_cylinder_with_bore_and_holes(seta):
    idx, _, truth = _load(seta, "flange_s000")
    for feats in ([{"kind": "hole", "circles": ["C3", "C4", "C5", "C6"]}, {"kind": "bore", "ref": {"d": "measure:C2"}}],
                  [{"kind": "hole", "circles": ["C2", "C3", "C4", "C5", "C6"]}]):
        e = evaluate(_cyl("L2", feats), idx)
        assert e["ok"] and e["verify"]["pass"], e["errors"]
        assert vol_iou(truth, shape_mesh(e["shape"]), e["shape"])["mesh"] >= 0.98


def test_unsupported_hole_combinations_are_errors(seta):
    idx, _, _ = _load(seta, "flange_s000")
    e = evaluate(_cyl("L2", [{"kind": "hole", "circles": ["C3"], "through": False}]), idx)
    assert not e["ok"]
    e = evaluate(_cyl(None, [{"kind": "hole", "circles": ["C3"]}], kind="cone"), idx)
    assert not e["ok"] and any("hole" in x for x in e["errors"])


def test_s2_scorer_separates_right_and_swapped_refs(seta):
    idx, rec, truth = _load(seta, "tube_s000")
    oracle = resolve_plan(rec["oracle"], idx)
    ds = {d.id: d.value for d in idx.dims}
    od = next(k for k, v in ds.items() if abs(v - 100) < 1e-6 and k != "D1" and idx.get(k).kind == "diameter")
    ln = next(k for k, v in ds.items() if abs(v - 40) < 1e-6)
    good = json.loads(json.dumps(oracle))
    good["parts"][0]["base"]["ref"] = {"d": od, "length": ln}
    bad = json.loads(json.dumps(oracle))
    bad["parts"][0]["base"]["ref"] = {"d": ln, "length": od}
    sg, sb = score_s2(good, idx, oracle, truth), score_s2(bad, idx, oracle, truth)
    assert sg["refs"] == 2 and sg["refs_ok"] == 2 and sg["iou"] >= 0.98
    assert sb["refs"] == 2 and sb["refs_ok"] == 0


def test_bore_counts_as_same_void_as_circle(seta):
    idx, _, _ = _load(seta, "flange_s000")
    a = _feat_items(_cyl("L2", [{"kind": "bore", "ref": {"d": "D2"}}]), idx)
    b = _feat_items(_cyl("L2", [{"kind": "hole", "circles": ["C2"]}]), idx)
    assert a == b == {"void:C2"}


def test_prep_hides_shape_names(seta, tmp_path):
    rows = prep(seta, tmp_path)
    alias = json.loads((tmp_path / "alias.json").read_text(encoding="utf-8"))
    assert sorted(alias.values()) == ["flange_s000", "tube_s000"] and len(rows) == 2
    for a in alias:
        f = tmp_path / "dxf" / f"{a}.dxf"
        assert f.exists()
        text = f.read_text(encoding="utf-8", errors="ignore")
        assert "flange" not in text and "tube" not in text
