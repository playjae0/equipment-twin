"""R40 (계획서 11 P4): 장면 ↔ CAD 연결 — 경로 선택(5절)·S2 초기 조건(6절)·정밀 부품 끼워 넣기(E7)·장면 → CadQuery 코드."""
import json
import math
import random
from pathlib import Path

import pytest

from eqtwin.cad import export as E
from eqtwin.cad.sandbox import run_code
from eqtwin.llm.calls import CallLog, Caller
from eqtwin.model import prompt as P
from eqtwin.model.bench import oracle_client
from eqtwin.read import run as RR
from eqtwin.scene import build as SB
from eqtwin.scene import cad_link as CL
from eqtwin.scene import inlet as SI
from eqtwin.scene import schema as SC


def _nodes_random(seed):
    rng = random.Random(seed)
    out = []
    for i in range(6):
        t = rng.choice(["box", "cylinder", "extrude"])
        if t == "box":
            sh = {"type": "box", "w": rng.uniform(10, 300), "d": rng.uniform(10, 300), "h": rng.uniform(10, 300)}
        elif t == "cylinder":
            sh = {"type": "cylinder", "d": rng.uniform(5, 100), "h": rng.uniform(5, 200), "axis": rng.choice("xyz")}
        else:
            w, h = rng.uniform(20, 200), rng.uniform(20, 200)
            sh = {"type": "extrude", "plane": rng.choice(["XY", "XZ", "YZ"]), "h": rng.uniform(5, 50),
                  "points": [[0, 0, 0], [w, 0, rng.choice([0.0, 1.0])], [w, h, 0], [0, h, 0]]}
        out.append({"id": f"P{i + 1}", "kind": "part", "shape": sh})
    return out


def test_scene_code_runs_and_matches_100pct(tmp_path):
    """기본 도형 장면 → CadQuery 코드 → 샌드박스 실행 성공 100%, 부피·외곽이 build.local_solid와 같음."""
    n_ok, n = 0, 0
    for seed in range(5):
        for node in _nodes_random(seed):
            n += 1
            r = run_code(CL.scene_code(node), {}, tmp_path / f"{seed}_{node['id']}")
            assert r.ok, (node, r.error)
            got = E.load(tmp_path / f"{seed}_{node['id']}" / "model.step")
            want = SB.local_solid(node["shape"])
            assert abs(got.Volume() - want.Volume()) / want.Volume() <= 0.001, node
            a, b = got.BoundingBox(), want.BoundingBox()
            assert max(abs(x - y) for x, y in zip((a.xmin, a.ymin, a.zmin, a.xmax, a.ymax, a.zmax),
                                                 (b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax))) <= 0.01, node
            n_ok += 1
    assert n_ok == n == 30


def test_s2_prompt_unchanged_without_init(testset):
    """바로 CAD(지금 방식)의 S2 입력은 그대로, 장면 → CAD 모드에서만 초기 조건 칸이 붙는다."""
    out, _ = testset
    res = RR.read_file(out / "m01_l_bracket.dxf")
    p = res["parts"][0]
    base = P.s2_user(p["summary"], True, p.get("geom"))
    assert P.s2_user(p["summary"], True, p.get("geom"), None) == base and "초기 조건" not in base
    node = SI.from_read(res)["nodes"][1]
    t = P.s2_user(p["summary"], True, p.get("geom"), CL.init_of(node))
    assert t.startswith(base) and "[초기 조건: 장면 노드(참고용)]" in t and "도면 치수를 따르고" in t


def test_choose_path_four_conditions(testset, tmp_path):
    out, _ = testset
    res = RR.read_file(out / "m01_l_bracket.dxf")
    s = SI.from_read(res)
    node, part = s["nodes"][1], res["parts"][0]
    assert CL.choose_path(node, part) == ("cad", ["views_dims"])              # 1 뷰·치수 충분 → CAD
    held = dict(node, note=["depth_assumed"])
    path, why = CL.choose_path(held, part)
    assert path == "hold" and "depth_assumed" in why                            # 2 깊이 추정 → 장면에서 멈춤
    one = {"summary": dict(part["summary"], views=part["summary"]["views"][:1])}
    assert CL.choose_path(node, one)[0] == "hold" and "one_view" in CL.choose_path(node, one)[1]
    assert CL.choose_path(dict(node, scale_source="drawing_1to1"), part)[0] == "hold"
    assert CL.choose_path(dict(node, grade="hand"), part) == ("scene", ["no_drawing"])   # 3 손·스캔·PPT
    # 4 CAD 경로 실패: 장면 형상 유지 + inferred + 경고(빈 노드 0)
    shape0 = json.dumps(node["shape"], sort_keys=True)
    rep = CL.to_cad(s, res, None, tmp_path, run=lambda *a, **k: {"code": "MODEL_FAIL"})
    n = SC.parts(s)[0]
    assert rep[n["id"]]["code"] == "MODEL_FAIL" and json.dumps(n["shape"], sort_keys=True) == shape0
    assert n["grade"] == "inferred" and "cad_failed" in n["note"]
    assert all(x.get("shape") for x in SC.parts(s))


def test_insert_ref_keeps_id_pos_tag(tmp_path):
    s = SC.normalize({"format": SC.FORMAT, "units": "mm", "nodes": [
        {"id": "EQ", "parent": None, "kind": "equipment", "scale_source": "user_input", "grade": "hand"},
        {"id": "U1", "parent": "EQ", "kind": "unit", "pos": [100, 0, 0], "rot": [0, 0, 90], "scale_source": "user_input", "grade": "hand"}]
        + [dict(n, parent="U1", pos=[i * 200.0, 50.0, 0.0], rot=[0, 0, 0], scale_source="user_input", grade="hand",
                tag=f"T{i}", name=f"부품 {i}", dwg_no=f"D-{i}") for i, n in enumerate(_nodes_random(3))]})
    before = {n["id"]: (n["parent"], n["pos"], n["rot"], n["tag"], n["name"], n["dwg_no"]) for n in SC.parts(s)}
    step = tmp_path / "pump.step"
    E.write_step(E.to_origin(SB.local_solid({"type": "cylinder", "d": 80, "h": 150, "axis": "x"})), step)
    for nid in before:
        CL.insert_ref(s, nid, step, source="purchased")
    after = {n["id"]: (n["parent"], n["pos"], n["rot"], n["tag"], n["name"], n["dwg_no"]) for n in SC.parts(s)}
    assert after == before                                                      # ID·위치·태그 유지 100%
    assert all(n["shape"]["type"] == "ref" and n["grade"] == "precise" for n in SC.parts(s))
    assert SC.check(s)["errors"] == []
    ws = SB.world_solids(s)
    assert all(abs(ws[n["id"]].Volume() - math.pi * 40 ** 2 * 150) / (math.pi * 40 ** 2 * 150) < 0.001 for n in SC.parts(s))
    out = SB.export_all(s, tmp_path / "exp")
    assert all(out["files"].values()), out


def _bench(ts, tmp, mode):
    rows = {}
    for dxf in sorted(ts.glob("m*.dxf")):
        ans = json.loads((ts / f"{dxf.stem}.answer.json").read_text(encoding="utf-8"))
        res = RR.read_file(dxf)
        s = SI.from_read(res, dxf.stem)
        cl = oracle_client(ans["parts"][0]["name"])
        d = tmp / mode / dxf.stem
        rep = CL.to_cad(s, res, Caller(cl, CallLog(d, "oracle")), d, mode=mode)
        for nid, r in rep.items():
            rows[f"{dxf.stem}.{nid}"] = (r["path"], r["code"])
        assert all(n.get("shape") for n in SC.parts(s))                      # 빈 노드 0
    return rows


def test_scene_to_cad_vs_direct_15(testset, tmp_path):
    """합성 15종: 장면 → CAD(S2 초기 조건)와 바로 CAD를 같은 모델(대본)로. 통과 수 장면 → CAD ≥ 바로 CAD.
    대본 모델은 입력을 보지 않으므로 이 시험은 연결 통로 확인이다. 실제 모델 비교는 P6(실도면)."""
    out, _ = testset
    a, b = _bench(out, tmp_path, "direct"), _bench(out, tmp_path, "scene")
    assert len(a) == len(b) >= 15
    cad = [k for k, v in b.items() if v[0] == "cad"]
    passed = lambda rows: sum(1 for k in cad if rows[k][1] == "MODEL_PASS")
    assert len(cad) >= 12, b
    assert passed(b) >= passed(a) and passed(b) >= len(cad) - 1, (a, b)
    init = json.loads((tmp_path / "scene" / Path(cad[0].split(".")[0]) / cad[0].split(".", 1)[1].replace(".", "_") /
                       "result.json").read_text(encoding="utf-8")).get("init")
    assert init and "외곽_mm" in init


def test_insert_ref_api(tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.config import load_config
    from eqtwin.ui.app import create_app
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "work"), "upload_dir": str(tmp_path / "up"), "drawings_root": str(tmp_path / "dw")})
    (tmp_path / "work" / "eq" / "s1" / "parts" / "P1").mkdir(parents=True)
    (tmp_path / "dw").mkdir()
    step = tmp_path / "work" / "eq" / "s1" / "parts" / "P1" / "model.step"
    E.write_step(E.to_origin(SB.local_solid({"type": "box", "w": 40, "d": 30, "h": 20})), step)
    outside = tmp_path / "elsewhere.step"
    E.write_step(E.to_origin(SB.local_solid({"type": "box", "w": 1, "d": 1, "h": 1})), outside)
    c = TestClient(create_app(cfg))
    files = c.get("/api/scene/models").json()["files"]
    assert [f["path"] for f in files] == [str(step)]
    sc = {"format": SC.FORMAT, "units": "mm", "nodes": [
        {"id": "EQ", "parent": None, "kind": "equipment", "scale_source": "user_input", "grade": "hand"},
        {"id": "P1", "parent": "EQ", "kind": "part", "shape": {"type": "box", "w": 10, "d": 10, "h": 10}, "pos": [5, 6, 7],
         "rot": [0, 0, 90], "tag": "T1", "scale_source": "user_input", "grade": "hand"}]}
    r = c.post("/api/scene/insert-ref", json={"scene": sc, "node": "P1", "path": str(step)})
    assert r.status_code == 200, r.text
    n = r.json()["node"]
    assert n["shape"]["type"] == "ref" and [n["shape"][k] for k in "wdh"] == [40, 30, 20]
    assert n["pos"] == [5, 6, 7] and n["rot"] == [0, 0, 90] and n["tag"] == "T1" and n["grade"] == "precise"
    assert c.post("/api/scene/insert-ref", json={"scene": sc, "node": "P1", "path": str(outside)}).status_code == 400
    assert c.post("/api/scene/insert-ref", json={"scene": sc, "node": "EQ", "path": str(step)}).status_code == 400
