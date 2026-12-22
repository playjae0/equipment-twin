"""R37 (계획서 11 P1): 장면 파일 형식·검사, 도면 입구, 조립 → 장면, 장면 → STEP·glb·삼면도 DXF."""
import copy
import json
import math
import random

import pytest

from eqtwin.cad import export as E
from eqtwin.read import run as RR
from eqtwin.scene import build as SB
from eqtwin.scene import inlet as SI
from eqtwin.scene import schema as SC


def _node(i, parent, shape, **kw):
    return {"id": f"P{i}", "parent": parent, "kind": "part", "shape": shape, "pos": [i * 150.0, 0.0, 0.0],
            "rot": [0.0, 0.0, 0.0], "scale_source": "user_input", "grade": "hand", **kw}


def _scene(nodes, **kw):
    root = {"id": "EQ", "parent": None, "kind": "equipment", "name": "시험 설비", "scale_source": "user_input",
            "grade": "hand"}
    return {"format": SC.FORMAT, "units": "mm", "nodes": [root] + nodes, **kw}


def _random_scene(seed):
    rng = random.Random(seed)
    nodes = [{"id": "U1", "parent": "EQ", "kind": "unit", "name": "유닛", "pos": [0, 0, 0], "rot": [0, 0, 90],
              "scale_source": "user_input", "grade": "hand"}]
    for i in range(rng.randint(2, 6)):
        t = rng.choice(["box", "cylinder", "extrude"])
        if t == "box":
            sh = {"type": "box", "w": rng.uniform(10, 300), "d": rng.uniform(10, 300), "h": rng.uniform(10, 300)}
        elif t == "cylinder":
            sh = {"type": "cylinder", "d": rng.uniform(5, 100), "h": rng.uniform(5, 200), "axis": rng.choice("xyz")}
        else:
            w, h = rng.uniform(20, 200), rng.uniform(20, 200)
            sh = {"type": "extrude", "plane": rng.choice(["XY", "XZ", "YZ"]), "h": rng.uniform(5, 50),
                  "points": [[0, 0, 0], [w, 0, 0], [w, h, rng.choice([0.0, 0.5])], [0, h, 0]]}
        n = _node(i, rng.choice(["EQ", "U1"]), sh, name=f"부품 {i}", tag=rng.choice(["", f"TAG_{i}"]),
                  dwg_no=rng.choice(["", f"EQ-{i:03d}"]))
        n["rot"] = [0.0, 0.0, rng.choice([0.0, 90.0, 180.0])]
        nodes.append(n)
    return _scene(nodes, underlays=[{"path": "plan.png", "face": "floor", "pos": [0, 0, 0], "size": [1000, 800],
                                     "opacity": 0.5}],
                  scale_refs=[{"a": [0, 0, 0], "b": [1200, 0, 0], "length": 1200.0, "scope": "scene"}])


# ---- 형식 검사 ----------------------------------------------------------------------------------------------
def test_check_errors_only_for_required():
    good = _scene([_node(1, "EQ", {"type": "box", "w": 10, "d": 20, "h": 30})])
    assert SC.check(good) == {"errors": [], "warnings": []}
    cases = {
        "format": lambda s: s.update(format="scene-0"),
        "shape_type": lambda s: s["nodes"][1].update(shape={"type": "mesh", "v": [], "f": []}),   # 자유 메시 금지
        "box_size": lambda s: s["nodes"][1]["shape"].update(w=0),
        "id_duplicate": lambda s: s["nodes"].append(copy.deepcopy(s["nodes"][1])),
        "parent_missing": lambda s: s["nodes"][1].update(parent="NOPE"),
        "scale_source": lambda s: s["nodes"][1].update(scale_source="guess"),
        "grade": lambda s: s["nodes"][1].update(grade="great"),
        "kind": lambda s: s["nodes"][1].update(kind="thing"),
    }
    for code, f in cases.items():
        s = copy.deepcopy(good)
        f(s)
        codes = [c for _w, c in SC.check(s)["errors"]]
        assert code in codes, (code, codes)
        with pytest.raises(SC.SceneError):
            SC.save(s, "/tmp/never.json")


def test_optional_missing_is_not_error(tmp_path):
    """원칙 8: 이름·도면번호·태그·밑그림·배율 기록·메모가 없어도 오류 없이 저장·내보내기."""
    s = _random_scene(3)
    for n in s["nodes"]:
        for k in ("name", "dwg_no", "tag", "rev", "item_no", "note"):
            n.pop(k, None)
    s.pop("underlays")
    s.pop("scale_refs")
    r = SC.check(s)
    assert r["errors"] == []
    rep = SB.export_all(SC.normalize(s), tmp_path / "out")
    assert all(rep["files"].values()), rep
    s2 = copy.deepcopy(s)
    s2["nodes"][2]["scale_source"] = "ratio_only"
    assert ("nodes[2]", "ratio_only") in SC.check(s2)["warnings"] and not SC.check(s2)["errors"]


# ---- 왕복 무손실 --------------------------------------------------------------------------------------------
def test_roundtrip_lossless_10(tmp_path):
    for seed in range(10):
        s = _random_scene(seed)
        p = SC.save(s, tmp_path / f"s{seed}.json")
        back = SC.load(p)
        assert back == SC.normalize(s), seed
        SC.save(back, tmp_path / f"t{seed}.json")
        assert json.loads((tmp_path / f"t{seed}.json").read_text(encoding="utf-8")) == back


# ---- 기본 도형 → STEP 부피 ------------------------------------------------------------------------------------
def _vol_after_step(scene, tmp_path, name):
    SB.write_step(SC.normalize(scene), tmp_path / name)
    return E.load(tmp_path / name).Volume()


def test_primitive_volume_error_under_0_1pct(tmp_path):
    w, d, h = 120.0, 80.0, 45.0
    box = _vol_after_step(_scene([_node(1, "EQ", {"type": "box", "w": w, "d": d, "h": h})]), tmp_path, "b.step")
    assert abs(box - w * d * h) / (w * d * h) <= 0.001
    for ax in "xyz":
        cyl = _vol_after_step(_scene([_node(1, "EQ", {"type": "cylinder", "d": 50.0, "h": 70.0, "axis": ax})]),
                              tmp_path, f"c{ax}.step")
        want = math.pi * 25.0 ** 2 * 70.0
        assert abs(cyl - want) / want <= 0.001, ax
    # 직사각형 + 끝 반원(bulge 1 = 반시계 180°): 넓이 = 100×40 + π·20²/2
    pts = [[0, 0, 0], [100, 0, 1.0], [100, 40, 0], [0, 40, 0]]
    for plane in ("XY", "XZ", "YZ"):
        ex = _vol_after_step(_scene([_node(1, "EQ", {"type": "extrude", "plane": plane, "points": pts, "h": 10.0})]),
                             tmp_path, f"e{plane}.step")
        want = (100 * 40 + math.pi * 20 ** 2 / 2) * 10.0
        assert abs(ex - want) / want <= 0.001, (plane, ex, want)


def test_rotation_and_parent_transform():
    s = _scene([{"id": "U1", "parent": "EQ", "kind": "unit", "pos": [1000, 0, 0], "rot": [0, 0, 90],
                 "scale_source": "user_input", "grade": "hand"},
                _node(1, "U1", {"type": "box", "w": 100, "d": 20, "h": 10})])
    s["nodes"][2]["pos"] = [50, 0, 0]
    bb = SB.world_solids(SC.normalize(s))["P1"].BoundingBox()
    # 자식 (50,0,0)에 폭 100 → 부모가 Z 90° 돌려 y 방향으로, 다시 x 1000으로
    assert abs(bb.xmin - 990) < 1e-6 and abs(bb.xmax - 1010) < 1e-6
    assert abs(bb.ymin - 0) < 1e-6 and abs(bb.ymax - 100) < 1e-6


# ---- 장면 → 삼면도 DXF 다시 읽기 ----------------------------------------------------------------------------
def test_dxf_reread_views_dims_extent(tmp_path):
    scenes = [_scene([_node(1, "EQ", {"type": "box", "w": 300, "d": 120, "h": 80})]),
              _scene([_node(1, "EQ", {"type": "box", "w": 200, "d": 100, "h": 50}),
                      _node(2, "EQ", {"type": "cylinder", "d": 60, "h": 140, "axis": "z"})]),
              _scene([_node(1, "EQ", {"type": "extrude", "plane": "XZ", "h": 30,
                                      "points": [[0, 0, 0], [160, 0, 0], [160, 40, 0], [60, 90, 0], [0, 90, 0]]})])]
    for i, s in enumerate(scenes):
        s = SC.normalize(s)
        out = SB.write_dxf(s, tmp_path / f"s{i}.dxf")
        bb = SB.compound(s).BoundingBox()
        res = RR.read_file(out["dxf"])
        assert len(res["parts"]) == 1, i
        sm = res["parts"][0]["summary"]
        assert sorted(v["name"] for v in sm["views"]) == ["front", "right", "top"], i
        got = sm["size"]
        for a, b in zip(got, (bb.xlen, bb.ylen, bb.zlen)):
            assert a is not None and abs(a - b) <= 0.5, (i, got)
        dims = sm["dimensions"]
        assert dims and all(d["link"].get("ok") for d in dims), i


# ---- 도면 입구 ----------------------------------------------------------------------------------------------
def test_drawing_inlet_testset_all(testset, tmp_path):
    out, rep = testset
    dxfs = sorted(out.glob("*.dxf"))
    assert len(dxfs) == 27
    empty = []
    for f in dxfs:
        s = SI.from_dxf(f)
        r = SC.check(s)
        assert r["errors"] == [], (f.name, r["errors"])
        ps = SC.parts(s)
        if not ps or any(not n.get("shape") for n in ps):
            empty.append(f.name)
    assert empty == []


def test_drawing_inlet_size_matches_read(testset):
    out, _ = testset
    for f in sorted(out.glob("*.dxf"))[:6]:
        res = RR.read_file(f)
        s = SC.normalize(SI.from_read(res, f.stem))
        ws = SB.world_solids(s)
        for p, n in zip(res["parts"], SC.parts(s)):
            size = p["summary"]["size"]
            bb = ws[n["id"]].BoundingBox()
            for a, b in zip(size, (bb.xlen, bb.ylen, bb.zlen)):
                if a:
                    assert abs(a - b) <= 0.01 * a + 0.05, (f.name, size, (bb.xlen, bb.ylen, bb.zlen))


def test_profile_points_chain_reverses_and_closes():
    segs = [{"type": "line", "p": [0, 0, 10, 0]}, {"type": "line", "p": [10, 5, 10, 0]},     # 둘째는 거꾸로
            {"type": "arc", "c": [5, 5], "r": 5, "a0": 0.0, "a1": 180.0, "ccw": True}, {"type": "line", "p": [0, 5, 0, 0]}]
    pts = SI.profile_points(segs)
    assert pts is not None and len(pts) == 4
    assert [round(p[0], 3) for p in pts] == [0.0, 10.0, 10.0, 0.0]
    assert abs(pts[2][2] - 1.0) < 1e-6           # 반원 bulge 1
    assert SI.profile_points([{"type": "line", "p": [0, 0, 1, 0]}, {"type": "line", "p": [5, 5, 6, 6]}]) is None


def test_scale_source_rules():
    assert SI.scale_source([{"scale_why": "dims"}, {"scale_why": "dims"}]) == "drawing_dims"
    assert SI.scale_source([{"scale_why": "dims"}, {"scale_why": "title"}]) == "remaining_dims"
    assert SI.scale_source([{"scale_why": "title"}]) == "title_scale"
    assert SI.scale_source([{"scale_why": "default"}]) == "drawing_1to1"


# ---- 조립 → 장면 --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["a01_bracket_unit", "a02_rail_unit", "a03_cover_unit", "a04_turned_unit"])
def test_assembly_to_scene_positions(assyset, tmp_path, name):
    from eqtwin.assy import run as AR
    out, ans, models = assyset
    rep = AR.assemble(out / name, tmp_path / name, models=models)
    s = SC.normalize(SI.from_assembly(rep, tmp_path / name, models, name))
    assert SC.check(s)["errors"] == []
    ws = SB.world_solids(s)
    a = ans[name]
    diag = math.sqrt(sum(x * x for x in a["size"]))
    unit = rep["units"][0]
    worst = 0.0
    for tp in a["parts"]:
        it = next(x for x in unit["items"] if x["no"] == tp["no"])
        boxes = []
        for ins in it["instances"]:
            bb = ws[ins["id"]].BoundingBox()
            boxes.append([bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax])
        for tb in tp["boxes"]:
            e = min(max(abs(g[k] - tb[k]) for k in range(6)) for g in boxes)
            worst = max(worst, e / diag)
    assert worst <= 0.01, (name, worst)
    refs = [n for n in SC.parts(s) if n["shape"]["type"] == "ref"]
    assert refs, name                        # 부품도가 있는 부품은 실솔리드 참조


def test_scene_glb_opens_in_twin(tmp_path):
    from eqtwin.twin.scene import load_scene
    s = SC.normalize(_random_scene(5))
    SB.write_glb(s, tmp_path / "scene.glb")
    sc = load_scene(tmp_path / "scene.glb")
    ids = {n["id"] for n in sc["nodes"]}
    assert {n["id"] for n in SC.parts(s)} <= ids
    ex = {n["id"]: n["extras"] for n in sc["nodes"]}
    assert all(ex[n["id"]]["grade"] == "hand" for n in SC.parts(s))
