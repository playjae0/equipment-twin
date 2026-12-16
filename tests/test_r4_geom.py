"""R4 형상·조립·투영 대조 시험.
완료 기준: 정답 명세 뷰 실루엣 IoU ≥ 0.95 (M1·M2), 주입 오류 7종 검출, 관절 이동 시 하위 유닛 동반 이동."""
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from eqtwin.cli import main
from eqtwin.geom.build import Assembly, GeomError, check_joint_follow, unit_mesh
from eqtwin.spec.schema import EquipmentSpec, Unit
from eqtwin.verify.compare import project_mesh
from mock.build import write_bundle
from mock.eval_verify import flagged_units, joint_checks, summarize, truth_spec, verify_spec
from mock.inject import ERROR_TYPES, inject
from mock.model import instances

KD = [("m1", "d0"), ("m1", "d1"), ("m2", "d0"), ("m2", "d1")]


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    root = tmp_path_factory.mktemp("r4")
    return {(k, d, s): write_bundle(root, k, d, s) for k, d in KD for s in (0, 5)}


def test_assembly_matches_mock_generator(bundles):
    """mock 생성기(mock/model.py)와 독립 구현인 eqtwin.geom이 같은 위치·크기를 낸다."""
    for d in bundles.values():
        spec = truth_spec(d)
        asm = Assembly(spec)
        ref = {i.key: i for i in instances(spec)}
        assert set(ref) == set(asm.order)
        for k, i in ref.items():
            b = asm.world_mesh(k).bounds
            assert np.allclose(b[0], i.lo, atol=1e-6) and np.allclose(b[1], i.hi, atol=1e-6), k


@pytest.mark.parametrize("kind,diff", KD)
def test_truth_spec_iou(bundles, kind, diff):
    for s in (0, 5):
        res = verify_spec(truth_spec(bundles[(kind, diff, s)]), bundles[(kind, diff, s)])
        sm = summarize(res)
        assert sm["errors"] == [] and sm["flagged"] == []
        assert sm["ok"] == sm["sheets"]
        assert sm["min_view_iou"] >= 0.95 and sm["min_unit_iou"] >= 0.95


@pytest.mark.parametrize("etype", ERROR_TYPES)
def test_injected_error_detected(bundles, etype):
    for key in [("m1", "d0", 0), ("m2", "d1", 5)]:
        d = bundles[key]
        lab = json.loads((d / "labels.json").read_text(encoding="utf-8"))
        roots = [x["root_unit"] for x in lab["sheets"] if x["root_unit"]]
        sp, rec = inject(truth_spec(d), etype, key[2], roots)
        fl = flagged_units(verify_spec(sp, d))
        assert rec["unit"] in fl, (key, rec, fl)


def test_inject_deterministic(bundles):
    d = bundles[("m2", "d0", 0)]
    a, ra = inject(truth_spec(d), "position", 3)
    b, rb = inject(truth_spec(d), "position", 3)
    assert ra == rb and a.model_dump() == b.model_dump()


def test_joint_follow_all(bundles):
    for d in bundles.values():
        js = joint_checks(truth_spec(d))
        assert js and all(j["ok"] for j in js), js


def test_revolute_and_rotation():
    spec = EquipmentSpec.model_validate({
        "equipment": {"id": "T", "name": "t"},
        "units": [
            {"id": "B", "name": "base", "shape": {"kind": "box", "params": {"size": [400, 400, 100]}}},
            {"id": "R", "name": "table", "parent": "B", "attach": {"pos": [200, 200, 100]},
             "shape": {"kind": "cylinder", "params": {"radius": 150, "height": 50, "axis": "Z"}},
             "joint": {"type": "revolute", "axis": [0, 0, 1], "range": [0, 180]}},
            {"id": "A", "name": "arm", "parent": "R", "attach": {"pos": [100, 0, 50], "rot": [0, 0, 90]},
             "shape": {"kind": "box", "params": {"size": [50, 20, 20]}}},
        ]})
    asm = Assembly(spec)
    # attach.rot Z 90: 팔 box의 X 길이 50이 설비 Y 방향으로 놓인다
    b = asm.world_mesh("A").bounds
    assert np.allclose(b[1] - b[0], (20, 50, 20), atol=1e-6)
    assert np.allclose(asm.world_origin("A"), (300, 200, 150), atol=1e-6)
    r = check_joint_follow(asm, "R", 90.0)
    assert r["ok"] and r["descendants"] == 1
    asm.set_joint("R", 90.0)
    assert np.allclose(asm.world_origin("A"), (200, 300, 150), atol=1e-6)


def test_shapes_and_errors():
    def u(kind, **params):
        return Unit(id="X", name="x", shape={"kind": kind, "params": params})
    assert np.allclose(unit_mesh(u("cylinder", radius=10, height=30, axis="X")).bounds,
                       [[0, -10, -10], [30, 10, 10]], atol=1e-6)
    assert np.allclose(unit_mesh(u("cylinder", radius=10, height=30, axis="Y")).bounds,
                       [[-10, 0, -10], [10, 30, 10]], atol=1e-6)
    m = unit_mesh(u("extrude", profile=[[0, 0], [100, 0], [100, 20], [20, 20], [20, 80], [0, 80]], height=10))
    assert m.is_watertight and np.isclose(m.volume, (100 * 20 + 20 * 60) * 10)
    assert np.isclose(project_mesh(m, "X", "Y").area, 100 * 20 + 20 * 60)   # 오목 다각형 투영
    assert np.isclose(project_mesh(m, "X", "Z").area, 100 * 10)
    m = unit_mesh(u("revolve", profile=[[0, 0], [50, 0], [50, 10], [20, 10], [20, 60], [0, 60]]))
    assert np.allclose(m.bounds[1][2], 60) and m.is_watertight
    with pytest.raises(GeomError):
        unit_mesh(u("box", size=[10, 0, 10]))
    with pytest.raises(GeomError):
        unit_mesh(u("cylinder", radius=5))
    with pytest.raises(GeomError):
        unit_mesh(u("library", library_id="SMC-CY1"))


def test_glb_hierarchy_and_cli(bundles, tmp_path):
    d = bundles[("m1", "d0", 0)]
    out = tmp_path / "m1.glb"
    assert main(["build", str(d / "spec.json"), "--out", str(out), "--joint", "U02=500", "--png"]) == 0
    sc = trimesh.load(out)
    spec = truth_spec(d)
    parents = {n: sc.graph.transforms.parents.get(n) for n in sc.graph.nodes_geometry}
    for u_ in spec.units:
        assert parents[u_.id] == (u_.parent or "world")
    side = json.loads(out.with_suffix(".joints.json").read_text(encoding="utf-8"))
    assert set(side["joints"]) == {u_.id for u_ in spec.units if u_.joint.type != "fixed"}
    # glb 안 U02 노드는 관절 값 500 만큼 X로 이동해 있다
    t = sc.graph.get("U02")[0]
    a = Assembly(spec)
    assert np.isclose(t[0, 3] - a.nodes["U02"].local[0, 3], 500.0)
    assert out.with_suffix(".png").exists()


def test_cli_eval_verify(bundles, tmp_path):
    root = next(iter(bundles.values())).parent
    rep = tmp_path / "r.json"
    assert main(["mock", "eval-verify", "--out", str(root), "--inject", "position", "--report", str(rep)]) == 0
    r = json.loads(rep.read_text(encoding="utf-8"))
    assert r["bundles"] == 8 and r["inject"]["position"]["detected"] == 8
