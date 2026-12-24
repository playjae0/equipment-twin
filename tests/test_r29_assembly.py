"""R29: 조립도 배치(T3)·구매품(T4)·사유 코드(T5)·노드 glb(m)·고친 코드 다시 돌리기."""
import json

import cadquery as cq
import ezdxf
import pytest

from eqtwin.assy import run as AR
from eqtwin.cad import export as E
from eqtwin.model import reasons as RS
from eqtwin.model.pipeline import run_code_part
from eqtwin.read import run as RR
from eqtwin.testset.assy import ASSEMBLIES

_REP = {}


def _rep(assyset, name, tmp_path_factory, purchased=None):
    key = (name, bool(purchased))
    if key not in _REP:
        out, _ans, models = assyset
        _REP[key] = AR.assemble(out / name, tmp_path_factory.mktemp(name), models=models, purchased=purchased)
    return _REP[key]


@pytest.mark.parametrize("name", list(ASSEMBLIES))
def test_assembly_position_link_solid(assyset, tmp_path_factory, name):
    rep = _rep(assyset, name, tmp_path_factory)
    ev = AR.evaluate(rep, assyset[1][name])
    assert ev["link_ok"] and ev["solid_ok"], ev["rows"]
    assert ev["pos_ok"] and ev["err_rel_max"] <= 0.01, ev["rows"]


def test_scan_reads_each_drawing_once(assyset):
    """Windows는 glob 패턴의 대소문자를 구분하지 않는다. 도면 한 장은 한 번만 읽어야 한다."""
    folder = assyset[0] / "a01_bracket_unit"
    asm, parts = AR.scan(folder)
    names = sorted(x["path"].name for x in asm + parts)
    assert names == sorted(p.name for p in folder.iterdir() if p.suffix.lower() == ".dxf")


def test_rotated_parts_found(assyset, tmp_path_factory):
    rep = _rep(assyset, "a04_turned_unit", tmp_path_factory)
    rot = {it["no"]: it["instances"][0]["rot_z"] for it in rep["units"][0]["items"]}
    assert rot == {"1": 0, "2": 90, "3": 180}


def test_glb_nodes_hierarchy_ids_units_m(assyset, tmp_path_factory):
    rep = _rep(assyset, "a01_bracket_unit", tmp_path_factory)
    out = next(p for p in tmp_path_factory.getbasetemp().glob("a01_bracket_unit*") if (p / "assembly.glb").exists())
    j = E.read_glb_json(out / "assembly.glb")
    nodes = j["nodes"]
    root = nodes[j["scenes"][0]["nodes"][0]]
    assert root["extras"]["kind"] == "equipment"
    unit = nodes[root["children"][0]]
    assert unit["extras"] == {"id": "U1", "dwg_no": "EQ-A01", "rev": "B", "kind": "unit"}
    parts = [nodes[i] for i in unit["children"]]
    ex = {p["extras"]["id"]: p["extras"] for p in parts}
    assert set(ex) == {"U1.P1", "U1.P2", "U1.P3"}
    assert ex["U1.P2"]["dwg_no"] == "EQ-A01-002" and ex["U1.P2"]["rev"] == "B" and ex["U1.P2"]["name"] == "L BRACKET"
    p2 = next(p for p in parts if p["extras"]["id"] == "U1.P2")
    assert p2["translation"] == pytest.approx([0.005, 0.010, 0.015], abs=1e-6)     # mm → m
    acc = j["accessors"][j["meshes"][p2["mesh"]]["primitives"][0]["attributes"]["POSITION"]]
    assert acc["max"] == pytest.approx([0.080, 0.050, 0.040], abs=1e-4)        # L 브래킷 80×50×40 mm
    assert rep["units"][0]["dwg_no"] == "EQ-A01"


def test_missing_dwg_no_rev_runs_with_warnings(assyset, tmp_path_factory):
    rep = _rep(assyset, "a03_cover_unit", tmp_path_factory)
    n = AR.numbers(rep)
    assert n["instances"] == n["qty_total"] == 4
    assert n["warnings"]["dwg_no_missing"] == 3 and n["warnings"]["unit_rev_missing"] == 1
    assert all(it["dwg_no"] == "" and it["link_by"] == "file_name" for it in rep["units"][0]["items"])


def test_purchased_box_then_step(assyset, tmp_path_factory, tmp_path):
    rep = _rep(assyset, "a02_rail_unit", tmp_path_factory)
    it = {i["no"]: i for i in rep["units"][0]["items"]}
    assert it["3"]["purchased"] and it["3"]["instances"][0]["source"] == "purchased_box"
    assert [r["code"] for r in it["3"]["reasons"]] == ["OUT_PURCHASED"]
    assert it["4"]["instances"][0]["source"] == "box"
    assert {r["code"] for r in it["4"]["reasons"]} == {"OUT_MISSING_INFO", "OUT_ASSEMBLY_EXACT"}
    E.write_step(cq.Workplane().box(40, 40, 50, centered=False).val(), tmp_path / "MTR-40.step")
    rep2 = _rep(assyset, "a02_rail_unit", tmp_path_factory, purchased=tmp_path)
    it2 = {i["no"]: i for i in rep2["units"][0]["items"]}
    assert it2["3"]["instances"][0]["source"] == "purchased_step" and it2["3"]["instances"][0]["score"] >= 0.9
    assert AR.evaluate(rep2, assyset[1]["a02_rail_unit"])["pos_ok"]


def test_numbers_export_has_no_names(assyset, tmp_path_factory):
    from eqtwin.llm.probe import check_exportable
    n = AR.numbers(_rep(assyset, "a02_rail_unit", tmp_path_factory))
    assert not check_exportable(n)
    assert "GUIDE" not in json.dumps(n) and "EQ-A02" not in json.dumps(n)


# ---- 사유 코드 5종 ----------------------------------------------------------------------------------------
def _plate(m, x0=0, y0=0, w=100, h=60):
    m.add_lwpolyline([(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)], close=True)


def test_reason_freeform_missing_thread():
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    m.add_spline([(0, 0), (30, 20), (60, -10), (100, 0)])
    m.add_line((0, 0), (0, 40))
    m.add_line((0, 40), (100, 40))
    m.add_line((100, 40), (100, 0))
    m.add_text("M6x1.0-6H THRU", height=3).set_placement((40, 20))
    r = RR.read_doc(d)
    codes = {x["code"] for x in RS.part_reasons(r["parts"][0], r["s1"]["sheets"][0])}
    assert {"OUT_FREEFORM", "OUT_MISSING_INFO", "OUT_THREAD_WELD"} <= codes


def test_reason_codes_five_of_five(assyset, tmp_path_factory):
    rep = _rep(assyset, "a02_rail_unit", tmp_path_factory)
    got = {r["code"] for it in rep["units"][0]["items"] for r in it["reasons"]}
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    m.add_spline([(0, 0), (30, 20), (60, -10), (100, 0)])
    m.add_line((0, 0), (0, 40))
    m.add_line((0, 40), (100, 40))
    m.add_line((100, 40), (100, 0))
    m.add_text("WELD ALL AROUND", height=3).set_placement((40, 20))
    r = RR.read_doc(d)
    got |= {x["code"] for x in RS.part_reasons(r["parts"][0], r["s1"]["sheets"][0])}
    assert got == set(RS.CODES)


def test_clean_part_has_no_reasons(testset):
    out, _ = testset
    r = RR.read_file(out / "m05_pocket_plate.dxf")
    assert RS.part_reasons(r["parts"][0], r["s1"]["sheets"][0]) == []


# ---- 고친 코드 다시 돌리기 ----------------------------------------------------------------------------------
def test_rerun_with_edited_code(testset, tmp_path):
    from eqtwin.testset.gen import MODELS_DIR
    out, _ = testset
    p = RR.read_file(out / "m01_l_bracket.dxf")["parts"][0]
    good = (MODELS_DIR.parent / "models_dwg" / "m01_l_bracket.py").read_text(encoding="utf-8")
    bad = good.replace("def build(dwg):", "def build(dwg):\n    raise ValueError('x')")
    r1 = run_code_part(p, bad, tmp_path)
    assert r1["code"] == "MODEL_FAIL" and r1["attempts"][-1]["n"] == 1
    r2 = run_code_part(p, good, tmp_path)
    assert r2["code"] == "MODEL_PASS" and r2["attempts"][-1]["n"] == 2 and r2["attempts"][-1]["source"] == "human"
    assert (tmp_path / "model.step").exists() and (tmp_path / "model.py").read_text(encoding="utf-8") == good


# ---- 작업대: 단계 즉시 표시·겹쳐 보기·고친 코드 -----------------------------------------------------------
def _ui(testset, tmp_path, factory):
    import shutil

    from fastapi.testclient import TestClient

    from eqtwin.config import load_config
    from eqtwin.ui.app import create_app
    src = tmp_path / "eq"
    src.mkdir()
    shutil.copy(testset[0] / "m01_l_bracket.dxf", src / "m01_l_bracket.dxf")
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "work"), "upload_dir": str(tmp_path / "up"),
                      "drawings_root": str(tmp_path), "sheet_px": 512})
    app = create_app(cfg)
    app.state.session.client_factory = factory
    c = TestClient(app)
    assert c.post("/api/open", json={"path": str(src)}).status_code == 200
    return c


def test_ui_stage_shown_while_llm_runs_then_overlay_and_code(testset, tmp_path):
    import threading
    import time

    from eqtwin.llm import ScriptClient
    from eqtwin.model.bench import oracle_client
    gate = threading.Event()
    good = oracle_client("m01_l_bracket")

    def slow(req):
        gate.wait(30)
        return good.complete(req).text
    c = _ui(testset, tmp_path, lambda: ScriptClient(fn=slow))
    stem = "m01_l_bracket"
    c.post("/api/run", json={"stem": stem})
    seen = None
    for _ in range(200):
        j = c.get("/api/run/state", params={"stem": stem}).json()
        names = [(s["name"], s["status"]) for s in j["stages"]]
        if any("모델 만들기(LLM)" in n and st == "running" for n, st in names):
            seen = names
            break
        time.sleep(0.05)
    assert seen and seen[0][1] == "ok" and seen[1][1] == "ok", seen     # 끝난 단계는 LLM이 도는 동안 이미 보임
    gate.set()
    for _ in range(600):
        j = c.get("/api/run/state", params={"stem": stem}).json()
        if j["status"] in ("ok", "fail"):
            break
        time.sleep(0.1)
    assert j["status"] == "ok", j
    assert j["stages"][-1]["note"].startswith("통과") and j["stages"][-1]["status"] == "ok"
    parts = c.get("/api/parts", params={"stem": stem}).json()
    assert parts[0]["code"] == "MODEL_PASS" and set(parts[0]["views"]) >= {"front", "top"}
    svg = c.get("/api/overlay.svg", params={"stem": stem, "part": parts[0]["part"], "view": "front"})
    assert svg.status_code == 200 and svg.text.startswith("<svg") and "빨강(도면에만) 0" in svg.text
    code = c.get("/api/code", params={"stem": stem, "part": parts[0]["part"]}).json()["code"]
    assert "def build" in code
    bad = c.post("/api/code", json={"stem": stem, "part": parts[0]["part"], "code": code.replace("return", "x = 1\n    return 1/0 or")})
    assert bad.json()["code"] == "MODEL_FAIL"
    ok = c.post("/api/code", json={"stem": stem, "part": parts[0]["part"], "code": code}).json()
    assert ok["code"] == "MODEL_PASS" and ok["attempt"] == 3
    m = c.get("/api/model", params={"stem": stem}).json()
    assert m["instances"]


# ---- 사내 실행: 부품 모델·조립·합성 세트 정확도가 반출 묶음에 숫자로 ------------------------------------------
def test_inhouse_model_assembly_bench_exported(testset, assyset, tmp_path):
    import shutil

    from eqtwin.config import load_config
    from eqtwin.inhouse import run_inhouse
    from eqtwin.llm.probe import check_exportable
    from eqtwin.model.bench import oracle_client
    src = tmp_path / "eq"
    shutil.copytree(assyset[0] / "a01_bracket_unit", src)
    (src / "assembly.answer.json").unlink()
    ts = tmp_path / "out" / "testset"
    ts.mkdir(parents=True)
    for f in ("m01_l_bracket.dxf", "m01_l_bracket.answer.json"):
        shutil.copy(testset[0] / f, ts / f)
    cfg = load_config()
    good = oracle_client("m01_l_bracket")
    code, res = run_inhouse(src, cfg, "none", tmp_path / "out", probe="skip", limit=2, log=lambda s: None,
                            model="run", bench="m01_l_bracket", client=good)
    assert code == 0, res["steps"]
    assert res["steps"]["model"] == "ok" and res["model"]["parts"] >= 2
    assert res["steps"]["assembly"] == "ok" and res["assembly"]["items"] == 3 and res["assembly"]["linked"] == 3
    assert res["steps"]["bench"] == "ok" and res["bench"]["base"]["s5_pass"] == 1
    assert res["bench"]["base"]["dims"].endswith("/" + res["bench"]["base"]["dims"].split("/")[1])
    exp = json.loads((tmp_path / "out" / "export" / "inhouse.json").read_text(encoding="utf-8"))
    assert not check_exportable(exp) and "BRACKET" not in json.dumps(exp) and "EQ-A01" not in json.dumps(exp)
