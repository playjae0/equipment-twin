"""R39 (계획서 11 P3): 장면 편집기 — 밑그림(E3)·설비 배치(E4).

밑그림: 그림 위 두 점(픽셀)과 실제 길이로 그림 크기를 맞춘다(오차 ≤ 0.5%). 설비 배치: 설비 여러 대의 겹침·간격을
CAD 좌표(build.world_solids)로 구한 값과 대조한다(겹침 판정 10/10, 간격 오차 ≤ 1 mm).
"""
import json
import math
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


def _node(*args, timeout=300):
    p = subprocess.run([NODE, *map(str, args)], capture_output=True, text=True, timeout=timeout, encoding="utf-8")
    line = [x for x in p.stdout.splitlines() if x.startswith("{")]
    assert line, p.stdout + p.stderr
    out = json.loads(line[-1])
    assert "fatal" not in out, out["fatal"]
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from eqtwin.ui.app import create_app
    root = tmp_path_factory.mktemp("lay")
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(root / "work"), "upload_dir": str(root / "up"), "drawings_root": str(root)})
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


def test_underlay_scale_10():
    rows = _node(JS / "editor_check.js", "underlay")["rows"]
    assert len(rows) == 10 and {r["face"] for r in rows} == {"floor", "front", "side"}
    assert max(r["err"] for r in rows) <= 0.005


def test_layout_overlap_gap_10():
    """편집기의 설비 간 겹침·간격 = CAD 좌표(world_solids 외곽)로 구한 값."""
    from eqtwin.scene import build as SB
    from eqtwin.scene import schema as SC
    agree, worst, kinds = 0, 0.0, set()
    for it in _node(JS / "editor_check.js", "layout")["layouts"]:
        s = SC.normalize(it["scene"])
        assert SC.check(s)["errors"] == []
        ws = SB.world_solids(s)
        by = {n["id"]: n for n in s["nodes"]}

        def root(nid):
            while by[nid]["parent"] is not None:
                nid = by[nid]["parent"]
            return nid
        boxes = {}
        for nid, sol in ws.items():
            bb = sol.BoundingBox()
            b = boxes.setdefault(root(nid), [math.inf] * 3 + [-math.inf] * 3)
            for i, v in enumerate((bb.xmin, bb.ymin, bb.zmin)):
                b[i] = min(b[i], v)
            for i, v in enumerate((bb.xmax, bb.ymax, bb.zmax)):
                b[i + 3] = max(b[i + 3], v)
        r = it["layout"][0]
        A, B = boxes[r["a"]], boxes[r["b"]]
        sep = [max(A[i] - B[i + 3], B[i] - A[i + 3], 0) for i in range(3)]
        over = all(min(A[i + 3], B[i + 3]) - max(A[i], B[i]) > 1e-6 for i in range(3))
        agree += r["overlap"] == over
        kinds.add(over)
        worst = max(worst, abs(r["gap"] - math.sqrt(sum(x * x for x in sep))))
    assert agree == 10 and kinds == {True, False} and worst <= 1.0, (agree, worst)


def test_layout_underlay_flow(server, tmp_path):
    from PIL import Image, ImageDraw
    base, _ = server
    png = tmp_path / "평면도.png"
    im = Image.new("RGB", (1200, 800), "white")
    ImageDraw.Draw(im).rectangle([100, 200, 1100, 600], outline="black", width=4)
    im.save(png)
    out = _node(JS / "smoke_layout.js", base, STATIC / "editor.html", png, "100,600", "1100,600", "5000")
    assert out["http_errors"] == [["/api/scene/underlay", 400]]          # 그림이 아닌 파일 한 번(일부러)
    assert "[설비 추가]" in out["layout0"] and out["eq2"] == "EQ2"
    assert "간격 1000 mm" in out["layout_gap"] and abs(out["gap_js"] - 1000) < 1e-6
    assert out["layout_overlap"].startswith("겹침:") and "겹친 길이 x 300 · y 600 · z 900 mm" in out["layout_overlap"]
    assert out["move_hint"] == {"axis": "x", "mm": 300}
    assert "겹칩니다" in out["next_overlap"] and "간격 500 mm" in out["layout_after"]
    assert out["ul_bad"] is None and "그림 파일이 아님" in out["ul_bad_status"]
    assert out["ul"] == 0 and "1200×800 px" in out["ul_note0"]
    assert abs(out["ul_k"] - 5) < 1e-9 and out["ul_size"] == [6000, 4000] and abs(out["ul_dist"] - 5000) / 5000 <= 0.005
    assert out["ul_bad_len"] is True
    assert out["saved"] is True and out["ul_path"].startswith("underlays/") and out["ul_get"] == 200
    d = Path(out["saved_dir"])
    sc = json.loads((d / "scene.json").read_text(encoding="utf-8"))
    assert (d / out["ul_path"]).exists() and sc["underlays"][0]["path"] == out["ul_path"]
    assert len([n for n in sc["nodes"] if n["parent"] is None]) == 2
    assert "설비 2대" in out["summary"] and "밑그림 1장" in out["summary"] and out["removed"] is True


def test_underlay_api_guards(server):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    _, root = server
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(root / "w2"), "upload_dir": str(root / "u2"), "drawings_root": str(root)})
    c = TestClient(create_app(cfg))
    assert c.post("/api/scene/underlay", params={"file": "a.txt"}, content=b"hello").status_code == 400
    for bad in ("../scene.json", "_uploads/../../x", "underlays/a/b.png", "other/x.png", "_uploads/.hidden"):
        assert c.get("/api/scene/underlay", params={"path": bad, "name": "x"}).status_code == 400, bad
