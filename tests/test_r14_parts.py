"""R14: 윤곽 기반 형상(prism·lathe·hull)과 D3 mock(M3 부품 이송 모듈)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pytest

from eqtwin.geom import parts as P
from eqtwin.geom.build import Assembly, GeomError, unit_mesh
from eqtwin.spec.schema import EquipmentSpec, Shape, Unit
from eqtwin.spec.validate import validate_spec
from eqtwin.verify.compare import project_mesh
from mock.build import (D3_SEEDS, DIFFICULTIES, GENERATOR_VERSION, bundle_name, check_bundle, render_bundle,
                        write_bundle)
from mock.gen_m3 import build as build_m3

GOLDEN = json.loads((Path(__file__).parent / "data" / "r14_golden.json").read_text(encoding="utf-8"))


def U(kind, **params):
    return Unit(id="T", name="T", shape=Shape(kind=kind, params=params))


PLATE = dict(axis="Z", length=20.0, outer=[[0, 0], [300, 0], [300, 200], [0, 200]],
             holes=[P.circle_poly(30, 30, 10), P.circle_poly(270, 170, 10)])
MOTOR = dict(axis="X", length=170.0, profile=[[0, 30], [20, 30], [20, 45], [140, 45], [140, 12], [170, 12]])
BRACKET = dict(size=[200, 80, 120], views={
    "side_right": {"outer": [[0, 0], [80, 0], [80, 15], [15, 15], [15, 120], [0, 120]]},
    "front": {"outer": [[0, 0], [200, 0], [200, 120], [0, 120]],
              "holes": [P.circle_poly(50, 70, 8), P.circle_poly(150, 70, 8)]}})


def _poly_area_ratio(n):
    return n / (2 * math.pi) * math.sin(2 * math.pi / n)


@pytest.mark.parametrize("axis", ["X", "Y", "Z"])
def test_prism_volume_bounds_watertight(axis):
    m = unit_mesh(U("prism", **dict(PLATE, axis=axis)))
    assert m.is_watertight
    hole = math.pi * 100 * _poly_area_ratio(P.CIRCLE_SEGS)
    exp = (300 * 200 - 2 * hole) * 20
    assert abs(m.volume - exp) / exp < 1e-6
    lo, hi = P.shape_bounds({"kind": "prism", "params": dict(PLATE, axis=axis)})
    assert np.allclose(m.bounds, [lo, hi])


def test_lathe_volume_and_axis():
    m = unit_mesh(U("lathe", **MOTOR))
    assert m.is_watertight
    exp = math.pi * (30 ** 2 * 20 + 45 ** 2 * 120 + 12 ** 2 * 30) * _poly_area_ratio(P.LATHE_SECTIONS)
    assert abs(m.volume - exp) / exp < 1e-3
    assert np.allclose(m.bounds, [[0, 0, 0], [170, 90, 90]], atol=1e-6)


def test_hull_l_bracket_volume():
    m = unit_mesh(U("hull", **BRACKET))
    hole = math.pi * 64 * _poly_area_ratio(P.CIRCLE_SEGS)
    exp = 200 * (80 * 15 + 15 * 105) - 2 * hole * 15
    assert abs(m.volume - exp) / exp < 1e-3
    assert np.allclose(m.bounds, [[0, 0, 0], [200, 80, 120]], atol=1e-6)


def test_hull_sloped_edge_within_one_percent():
    p = dict(size=[100, 50, 80], views={"front": {"outer": [[0, 0], [100, 0], [0, 80]]}})
    m = unit_mesh(U("hull", **p))
    exp = 0.5 * 100 * 80 * 50
    assert abs(m.volume - exp) / exp < 0.01


def test_contains_matches_mesh_volume():
    for kind, p in (("prism", PLATE), ("lathe", MOTOR), ("hull", BRACKET)):
        sh = {"kind": kind, "params": p}
        assert P.volume_iou(sh, sh) == 1.0
        lo, hi = P.shape_bounds(sh)
        rng = np.random.default_rng(0)
        pts = lo + rng.random((20000, 3)) * (hi - lo)
        frac = P.contains(sh, pts).mean()
        vol = unit_mesh(U(kind, **p)).volume
        assert abs(frac * np.prod(hi - lo) - vol) / vol < 0.03


def test_box_vs_lbracket_iou_is_low():
    """상자 근사가 실제 형상과 다르다는 것을 지표가 잡는다(판정 기준의 출발점)."""
    iou = P.volume_iou({"kind": "box", "params": {"size": [200, 80, 120]}}, {"kind": "hull", "params": BRACKET})
    assert iou < 0.4


def test_bad_params_are_geom_errors():
    with pytest.raises(GeomError):
        unit_mesh(U("prism", axis="Q", length=10, outer=[[0, 0], [1, 0], [1, 1]]))
    with pytest.raises(GeomError):
        unit_mesh(U("lathe", axis="X", length=10, profile=[[0, 5], [10, -1]]))
    with pytest.raises(GeomError):
        unit_mesh(U("hull", size=[10, 10, 10], views={"front": {"outer": [[20, 20], [30, 20], [30, 30]]}}))


def test_validate_flags_bad_new_kinds():
    spec = EquipmentSpec.model_validate({"equipment": {"id": "E", "name": "E"}, "units": [
        {"id": "A", "name": "A", "shape": {"kind": "prism", "params": {"axis": "Z", "length": 5}}},
    ]})
    assert any(i.code == "SHAPE_PARAM" for i in validate_spec(spec).issues)


@pytest.mark.parametrize("seed", [0, 7, 13])
def test_m3_truth_silhouettes_match_meshes(seed):
    d = build_m3(seed)
    assert validate_spec(d.spec).ok
    kinds = {u.shape.kind for u in d.spec.units}
    assert {"prism", "lathe", "hull", "box", "cylinder"} <= kinds
    for u in d.spec.units:
        sh = u.shape.model_dump()
        m = unit_mesh(u)
        sil = P.view_silhouettes(sh)
        for v, (ui, vi, _) in P.VIEWS.items():
            pm = project_mesh(m, "XYZ"[ui], "XYZ"[vi])
            iou = pm.intersection(sil[v]).area / pm.union(sil[v]).area
            assert iou >= 0.999, (u.id, v, iou)
    Assembly(d.spec).to_scene()


def test_d3_golden_hashes():
    assert GOLDEN["generator"] == GENERATOR_VERSION
    assert len(GOLDEN["bundles"]) == len(DIFFICULTIES) * len(D3_SEEDS) == 40
    for d in DIFFICULTIES:
        for s in (0, 5, 19):
            h = hashlib.sha256(render_bundle("m3", d, s)["manifest.json"].encode("utf-8")).hexdigest()
            assert GOLDEN["bundles"][bundle_name("m3", d, s)] == h


@pytest.mark.parametrize("diff", DIFFICULTIES)
def test_d3_bundle_check(tmp_path, diff):
    b = write_bundle(tmp_path, "m3", diff, 3)
    r = check_bundle(b)
    assert r["ok"], r["errors"][:5]
    lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
    roles = set(lab["sites"]["S05"][f"sheet:M3-0003-001"]["layer_roles"].values())
    assert "hidden" in roles


def test_eval_shape_baseline_runs(tmp_path):
    from mock.eval_shape import single, shape_metrics
    b = write_bundle(tmp_path, "m3", "d0", 0)
    rows = single(b)
    assert len(rows) == 10
    assert all(r["error"] is None for r in rows)
    truth = {"kind": "hull", "params": BRACKET}
    assert shape_metrics(truth, truth)["vol_iou"] == 1.0
    assert shape_metrics(None, truth)["kind_ok"] is False
