"""R30: 트윈 장면(노드 glb → 화면), 태그 연결표(없는 노드·없는 태그는 경고만), 상태 신호, 사진 근사."""
import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from eqtwin.config import load_config
from eqtwin.twin import scene as TS

HERE = Path(__file__).resolve().parent
NODE = shutil.which("node")


@pytest.fixture(scope="module")
def mock(tmp_path_factory):
    from eqtwin.twin.mock import make_mock
    return make_mock(tmp_path_factory.mktemp("mock"))


def test_scene_nodes_ids_drawing_numbers(mock):
    sc = TS.load_scene(mock["glb"])
    parts = [n for n in sc["nodes"] if n["has_mesh"]]
    assert [n["id"] for n in parts] == ["U1.P1", "U1.P2", "U1.P3", "U1.P4"]
    assert sc["nodes"][0]["extras"]["kind"] == "equipment" and sc["nodes"][1]["extras"]["id"] == "U1"
    assert parts[1]["extras"]["dwg_no"] == "EQ-A02-002" and parts[1]["path"][-1] == "BEARING HOUSING"
    b = sc["payload"]["bounds"]
    assert b[1] == pytest.approx([208.0, 60.0, 90.0], abs=0.01)                 # glb m → 화면 mm
    m = {i["key"]: i["m"] for i in sc["payload"]["instances"]}
    assert m["U1.P2"][3] == pytest.approx(65.0, abs=0.01) and m["U1.P2"][11] == pytest.approx(30.0, abs=0.01)


def test_tags_missing_node_and_tag_are_warnings(mock):
    tw = TS.Twin(mock["glb"], mock["tags"])
    codes = sorted(w["code"] for w in tw.warnings)
    assert codes == ["node_no_tag", "tag_no_node"]
    st = tw.state(0.0)
    assert st["nodes"]["U1.P4"]["state"] == "none" and st["nodes"]["U1.P4"]["color"] is None
    assert all(st["nodes"][k]["value"] is not None for k in ("U1.P1", "U1.P2", "U1.P3"))
    info = tw.info("U1.P2")
    assert info["dwg_no"] == "EQ-A02-002" and info["rev"] == "C" and info["tag"] == "BRG_VIB"


def test_fake_signal_changes_state_and_color(mock):
    tw = TS.Twin(mock["glb"], mock["tags"])
    seen = {nid: set() for nid in ("U1.P1", "U1.P2")}
    for t in range(0, 120, 2):
        st = tw.state(float(t))
        for nid in seen:
            seen[nid].add(st["nodes"][nid]["state"])
    assert all({"normal", "warn"} <= s for s in seen.values()), seen
    assert TS.fake_value("RAIL_TEMP", 12.0) == TS.fake_value("RAIL_TEMP", 12.0)         # 재현


def test_runs_without_tags_and_with_bad_rows(mock, tmp_path):
    tw = TS.Twin(mock["glb"], None)
    assert {w["code"] for w in tw.warnings} == {"no_tag_table", "node_no_tag"}
    assert all(v["state"] == "none" for v in tw.state(0)["nodes"].values())
    bad = tmp_path / "bad.csv"
    bad.write_text("node_id,tag,warn,alarm\nU1.P1,,1,2\nU1.P2,VIB,abc,80\nU1.P2,VIB2,1,2\n", encoding="utf-8")
    sig = tmp_path / "sig.csv"
    sig.write_text("tag,value\nVIB,85\nX,notnum\n", encoding="utf-8")
    tw2 = TS.Twin(mock["glb"], bad, sig)
    codes = [w["code"] for w in tw2.warnings]
    for c in ("bad_row", "bad_threshold", "duplicate_node", "bad_signal_row"):
        assert c in codes, codes
    st = tw2.state(0)["nodes"]
    assert st["U1.P2"]["value"] == 85.0 and st["U1.P2"]["state"] == "alarm"
    assert TS.Twin(mock["glb"], tmp_path / "none.csv").warnings[0]["code"] == "tag_table_missing"


def test_tag_template(mock, tmp_path):
    p = TS.write_tag_template(TS.load_scene(mock["glb"])["nodes"], tmp_path / "t.csv")
    rows = p.read_text(encoding="utf-8-sig").splitlines()
    assert rows[0].startswith("node_id,name,dwg_no,tag") and len(rows) == 5 and rows[2].startswith("U1.P2,BEARING HOUSING")


def test_twin_api(mock, tmp_path):
    from fastapi.testclient import TestClient

    from eqtwin.ui.app import create_app
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "w"), "upload_dir": str(tmp_path / "u")})
    c = TestClient(create_app(cfg))
    assert c.get("/twin").status_code == 200
    assert c.get("/api/twin/scene").status_code == 400                       # 아직 안 엶
    s = c.post("/api/twin/open", json={"path": str(mock["glb"]), "tags": str(mock["tags"])}).json()
    assert s["parts"] == 4 and s["tagged"] == 3
    assert len(c.get("/api/twin/scene").json()["instances"]) == 4
    st = c.get("/api/twin/state", params={"t": 13}).json()
    assert st["nodes"]["U1.P1"]["tag"] == "RAIL_TEMP"
    assert c.get("/api/twin/info", params={"id": "U1.P3"}).json()["dwg_no"] == "MTR-40"
    assert c.post("/api/twin/open", json={"path": str(tmp_path / "x.glb")}).status_code == 400


@pytest.mark.skipif(NODE is None, reason="node 없음")
def test_twin_page_select_and_colors(mock, tmp_path):
    import uvicorn

    from eqtwin.ui.app import create_app
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "w"), "upload_dir": str(tmp_path / "u")})
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(create_app(cfg), host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.1)
    try:
        html = HERE.parent / "eqtwin" / "ui" / "static" / "twin.html"
        p = subprocess.run([NODE, str(HERE / "js" / "smoke_twin.js"), f"http://127.0.0.1:{port}", str(html),
                            str(mock["glb"]), str(mock["tags"])], capture_output=True, text=True, timeout=120,
                           encoding="utf-8")
        line = [x for x in p.stdout.splitlines() if x.startswith("{")]
        assert line, p.stdout + p.stderr
        out = json.loads(line[-1])
    finally:
        srv.should_exit = True
        th.join(timeout=10)
    assert "fatal" not in out, out.get("fatal")
    assert out["open"] is True and out["instances"] == 4
    assert "태그가 연결되지 않은 부품 1건: U1.P4(STOPPER)" in out["warn_text"]
    assert "장면에 없는 부품 ID를 가리키는 태그 1건: OLD_SENSOR" in out["warn_text"]
    assert out["colors_changed"] and out["colored"] == ["U1.P1", "U1.P2", "U1.P3"]
    assert "EQ-A02-002" in out["info"] and "BRG_VIB" in out["info"] and "BEARING HOUSING" in out["info"]
    assert out["hl"] == ["U1.P2"] and out["state_rows"] == 4
    assert out["open_no_tags"] is True and "태그 표를 주지 않음" in out["warn_no_tags"] and "태그 표를 주지 않음 1건" not in out["warn_no_tags"]
    assert out["open_bad"] is False and "장면 열기 실패" in out["bad_status"]


# ---- 사진 근사(해보기, 게이트 아님) -------------------------------------------------------------------
PHOTO_ANS = {"overall": [62, 61, 838, 397], "parts": [
    {"name": "BASE", "kind": "box", "bbox": [62, 285, 808, 397], "depth_ratio": 0.4},
    {"name": "BLOCK", "kind": "box", "bbox": [305, 61, 677, 285], "depth_ratio": 0.5},
    {"name": "SHAFT", "kind": "cylinder", "bbox": [689, 99, 838, 285], "axis": "y"},
    {"name": "관통홀", "kind": "cylinder", "bbox": [417, 91, 565, 239], "axis": "y"},
    {"name": "BAD", "kind": "box", "bbox": [10, 10, 5, 5]},
    {"name": "BAD2", "kind": "box"}]}


def test_photo_to_parts_scale_and_warnings():
    from eqtwin.twin.photo import to_parts
    rows, warns = to_parts(PHOTO_ANS, {"width_mm": 776.0})          # 1 px = 1 mm
    assert [r["name"] for r in rows] == ["BASE", "BLOCK", "SHAFT"]
    assert rows[0]["size"] == pytest.approx([746.0, 298.4, 112.0])
    assert rows[1]["box"][0] == pytest.approx(243.0) and rows[1]["box"][2] == pytest.approx(112.0)
    assert rows[2]["kind"] == "cylinder" and rows[2]["size"][1] == pytest.approx(149.0)   # 깊이 축 원통: 깊이=지름
    assert sorted(w["code"] for w in warns) == ["bad_part", "depth_ratio_default", "empty_bbox", "hole_skipped"]
    mid = [(r["box"][1] + r["box"][4]) / 2 for r in rows]
    assert max(mid) - min(mid) < 1e-6                                  # 깊이 가운데 맞춤


def test_photo_missing_overall_uses_parts_and_height():
    from eqtwin.twin.photo import to_parts
    ans = {"parts": [{"name": "A", "kind": "box", "bbox": [0, 0, 100, 50], "depth_ratio": 1},
                     {"name": "B", "kind": "box", "bbox": [0, 50, 100, 100], "depth_ratio": 1}]}
    rows, warns = to_parts(ans, {"height_mm": 200.0})
    assert [w["code"] for w in warns] == ["overall_from_parts"]
    assert rows[0]["size"] == pytest.approx([200.0, 200.0, 100.0]) and rows[0]["box"][2] == pytest.approx(100.0)
    with pytest.raises(ValueError):
        to_parts({"parts": [{"name": "X", "kind": "hole", "bbox": [0, 0, 1, 1]}]}, {"width_mm": 1.0})


def test_photo_run_with_script_llm_writes_glb_nodes(tmp_path):
    from eqtwin.llm.clients import ScriptClient
    from eqtwin.twin.mock import make_photo_trial
    from eqtwin.twin.photo import evaluate, run_photo
    tr = make_photo_trial(tmp_path / "t", px=450)
    seen = []

    def fn(req):
        seen.append(req)
        return "```json\n" + json.dumps(PHOTO_ANS) + "\n```"
    rep = run_photo(Path(tr["image"]), tmp_path / "o", {"width_mm": tr["width_mm"]}, ScriptClient(fn=fn))
    assert seen and seen[0].messages[1].images and seen[0].meta["site_id"] == "photo"
    assert (tmp_path / "o" / "photo_answer.txt").exists() and rep["source"] == "llm"
    sc = TS.load_scene(tmp_path / "o" / "photo.glb")
    parts = [n for n in sc["nodes"] if n["has_mesh"]]
    assert [n["id"] for n in parts] == ["U1.P1", "U1.P2", "U1.P3"]
    assert parts[2]["extras"]["source"] == "photo_cylinder" and "OUT_MISSING_INFO" in parts[0]["extras"]["reasons"]
    ev = evaluate(rep["parts"], tr["truth"])
    assert ev["truth"] == len(tr["truth"]) and 0.0 <= ev["front_iou_mean"] <= 1.0


def test_photo_cli_parts_and_missing_llm(tmp_path, capsys):
    from eqtwin.cli import main
    from eqtwin.twin.mock import make_photo_trial
    tr = make_photo_trial(tmp_path / "t", px=450)
    pj = tmp_path / "parts.json"
    pj.write_text(json.dumps(PHOTO_ANS), encoding="utf-8")
    assert main(["photo", str(tr["image"]), "--out", str(tmp_path / "o"), "--width-mm", "208", "--parts", str(pj)]) == 0
    assert (tmp_path / "o" / "photo.glb").exists()
    assert main(["photo", str(tr["image"]), "--out", str(tmp_path / "o2")]) == 1     # 치수 없음
    assert main(["photo", str(tr["image"]), "--out", str(tmp_path / "o3"), "--width-mm", "208", "--llm", "none"]) == 1
    out = capsys.readouterr().out
    assert "hole_skipped" in out and "[FAIL]" in out


def test_find_glb_in_mock_root(mock):
    root = Path(mock["glb"]).parent.parent
    assert TS.find_glb(root) == Path(mock["glb"])
    with pytest.raises(FileNotFoundError):
        TS.find_glb(root / "drawings")
