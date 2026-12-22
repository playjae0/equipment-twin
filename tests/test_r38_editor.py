"""R38 (계획서 11 P2): 장면 편집기 — 블록 쌓기(E1)·두 점 배율(E2)·트윈 연결(E5).

화면 조작만으로 mock 설비 1대(설비 1·유닛 2·부품 7)를 쌓아 저장 → 삼면도 DXF·STEP·glb·태그 표 → 트윈 화면 상태 색.
편집기의 장면 좌표(editor_core.js)·3D 형상(editor_geom.js, three.js)이 build.py와 같은지도 본다.
"""
import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from eqtwin.config import load_config

HERE = Path(__file__).resolve().parent
JS = HERE / "js"
STATIC = HERE.parent / "eqtwin" / "ui" / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node 없음")


def _node(*args, cwd=None, timeout=300):
    p = subprocess.run([NODE, *map(str, args)], capture_output=True, text=True, timeout=timeout, encoding="utf-8", cwd=cwd)
    line = [x for x in p.stdout.splitlines() if x.startswith("{")]
    assert line, p.stdout + p.stderr
    out = json.loads(line[-1])
    assert "fatal" not in out, out["fatal"]
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from eqtwin.ui.app import create_app
    root = tmp_path_factory.mktemp("ed")
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(root / "work"), "upload_dir": str(root / "up"), "drawings_root": str(root),
                      "sheet_px": 512})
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
    yield f"http://127.0.0.1:{port}", root
    srv.should_exit = True
    th.join(timeout=10)


def test_editor_flow_to_twin(server):
    base, _ = server
    out = _node(JS / "smoke_editor.js", base, STATIC / "editor.html", STATIC / "twin.html")
    assert out["http_errors"] == []
    assert out["next0"].startswith("다음 할 일: 왼쪽 [유닛 추가]")
    assert out["units"] == 2 and out["parts"] == 7 and out["on_top"] is True and out["array"] == 2 and out["dup"] == "P7"
    assert out["bad_size"] is False and "0보다 큰 숫자 3개" in out["bad_status"]
    assert out["tagged"] == 3                                   # 복제·배열은 태그를 복사하지 않음
    assert abs(out["scale_k"] - 1.25) < 1e-9 and abs(out["scale_after"] - 1500) / 1500 <= 0.005
    assert out["saved"] is True and all(ok for _, ok in out["save"]["files"]), out["save"]
    assert out["save"]["parts"] == 7 and out["save"]["tagged"] == 3
    assert "트윈 화면 열기" in out["next_after"] and out["listed"] == ["시험 설비"]
    assert out["loaded"] is True and out["loaded_parts"] == 7
    # 트윈 화면: 태그 연결 노드 = 태그 수, 상태 색도 그만큼
    assert out["twin_open"] is True and out["twin_parts"] == 7 and out["twin_tagged"] == 3 and out["twin_colored"] == 3
    # 저장된 삼면도 DXF를 우리 읽기로 다시 읽기: 뷰 3개·치수 연결
    from eqtwin.read import run as RR
    d = Path(out["save"]["dir"])
    res = RR.read_file(d / "scene.dxf")
    sm = res["parts"][0]["summary"]
    assert len(res["parts"]) == 1 and sorted(v["name"] for v in sm["views"]) == ["front", "right", "top"]
    assert sm["dimensions"] and all(x["link"].get("ok") for x in sm["dimensions"])
    from eqtwin.cad import export as E
    assert E.load(d / "scene.step").Volume() > 0
    tags = (d / "tags.csv").read_text(encoding="utf-8-sig").splitlines()
    assert tags[0].startswith("node_id,") and sum(1 for r in tags[1:] if r.split(",")[3]) == 3


def test_two_point_scale_10():
    rows = _node(JS / "editor_check.js", "scale")["rows"]
    assert len(rows) == 10 and {r["scope"] for r in rows} == {"scene", "node"}
    assert max(r["err"] for r in rows) <= 0.005


def test_editor_coords_match_build():
    """editor_core.js의 장면 좌표 외곽 = build.world_solids 외곽(합성 장면 10개, 회전·부모 포함)."""
    from eqtwin.scene import build as SB
    from eqtwin.scene import schema as SC
    worst = 0.0
    for it in _node(JS / "editor_check.js", "bbox")["scenes"]:
        s = it["scene"]
        assert SC.check(s)["errors"] == []
        ws = SB.world_solids(SC.normalize(s))
        for nid, b in it["boxes"].items():
            bb = ws[nid].BoundingBox()
            worst = max(worst, max(abs(x - y) for x, y in zip([bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax], b)))
    assert worst <= 0.01, worst


def test_editor_3d_geometry_matches_core(tmp_path):
    """three.js 형상(editor_geom.js)의 외곽이 국소 외곽과 같고, 회전 순서가 build.py와 같음(three 판 고정본으로)."""
    nm = tmp_path / "node_modules" / "three"
    nm.mkdir(parents=True)
    for f in ("three.module.js", "three.core.js"):
        shutil.copy(STATIC / "vendor" / "three" / f, nm / f)
    (nm / "package.json").write_text('{"name":"three","type":"module","exports":{".":"./three.module.js"}}')
    shutil.copy(STATIC / "editor_geom.js", tmp_path / "editor_geom.mjs")
    shutil.copy(JS / "editor_geom_check.mjs", tmp_path / "check.mjs")
    out = _node(tmp_path / "check.mjs", tmp_path / "editor_geom.mjs", STATIC / "editor_core.js", cwd=tmp_path)
    assert len(out["rows"]) == 11 and max(r["err"] for r in out["rows"]) <= 1e-6, out["rows"]
    assert out["rot_err"] <= 1e-9


def test_vendor_three_pinned():
    v = STATIC / "vendor" / "three"
    assert "Copyright" in (v / "LICENSE").read_text() and "0.188.0" in (v / "README.txt").read_text(encoding="utf-8")
    assert 'const REVISION = \'188\'' in (v / "three.core.js").read_text(encoding="utf-8")
    html = (STATIC / "editor.html").read_text(encoding="utf-8")
    assert "/static/vendor/three/three.module.js" in html and "http" not in html.split("importmap")[1].split("</script>")[0]


def test_scene_api_errors(server):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    _, root = server
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(root / "work2"), "upload_dir": str(root / "up2"), "drawings_root": str(root)})
    c = TestClient(create_app(cfg))
    assert c.get("/editor").status_code == 200
    bad = {"format": "scene-1.0", "units": "mm", "nodes": [{"id": "EQ", "parent": None, "kind": "equipment", "scale_source": "user_input",
                                                          "grade": "hand"}, {"id": "P1", "parent": "NOPE", "kind": "part",
                                                                             "shape": {"type": "box", "w": 1, "d": 1, "h": 1},
                                                                             "scale_source": "user_input", "grade": "hand"}]}
    r = c.post("/api/scene/save", json={"name": "x", "scene": bad})
    assert r.status_code == 400 and "장면 검사 실패" in r.json()["error"]
    assert c.get("/api/scene/load", params={"name": "없음"}).status_code == 400
    assert c.get("/api/scene/file", params={"name": "x", "file": "../etc"}).status_code == 400
    assert c.post("/api/scene/from-assembly").status_code == 400
    assert c.get("/api/scene/list").json() == {"scenes": [], "assembly": False}
