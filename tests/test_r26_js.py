"""화면 로직(app.js·viewer.js) 시험: node로 dom_stub 위에서 app.js를 실제 서버에 붙여 돌린다."""
import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from eqtwin.config import load_config
from eqtwin.testset.gen import generate

HERE = Path(__file__).resolve().parent
JS = HERE / "js"
HTML = HERE.parent / "eqtwin" / "ui" / "static" / "index.html"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node 없음")


def _node(script, *args, timeout=240):
    p = subprocess.run([NODE, str(JS / script), *map(str, args)], capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8")
    line = [x for x in p.stdout.splitlines() if x.startswith("{")]
    assert line, p.stdout + p.stderr
    out = json.loads(line[-1])
    assert "fatal" not in out, out["fatal"]
    return out


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    import uvicorn
    from eqtwin.ui.app import create_app
    root = tmp_path_factory.mktemp("js")
    ts = root / "testset"
    generate(ts, only=["m01_l_bracket", "m02_z_frame", "m07_flange"])
    dir_a, dir_b = root / "A", root / "B"
    dir_a.mkdir(), dir_b.mkdir()
    for n in ("m01_l_bracket", "m02_z_frame"):
        shutil.copy(ts / f"{n}.dxf", dir_a)
    shutil.copy(ts / "m07_flange.dxf", dir_b)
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
    yield f"http://127.0.0.1:{port}", ts, dir_a, dir_b
    srv.should_exit = True
    th.join(timeout=10)


def test_viewer_smoke():
    out = _node("smoke_viewer.js", HERE.parent / "eqtwin" / "ui" / "static" / "viewer.js")
    assert out["draws"] > 0 and out["total"] > out["draws"] and out["units"] == 2 and out["pick"] == "U02"


def test_convert_messages():
    out = _node("smoke_convert.js", HTML)
    assert out["partial_ret"] is False and out["partial_err"] and "DWG_NO_OUTPUT" in out["partial_status"]
    assert out["partial_list"] == 1
    assert out["all_ret"] is False and out["all_err"] and "DWG 2개 중 2개" in out["all_status"]
    assert out["empty_ret"] is False and "DXF" in out["empty_status"]
    assert out["none_ret"] is True and not out["none_err"] and out["none_stem"] == "a"


def test_upload_flow(server):
    base, _, dir_a, dir_b = server
    out = _node("smoke_upload.js", base, dir_a, dir_b, HTML)
    for k in ("init_ok", "files_ok", "files_stem", "files_opened_upload", "dir_ok", "dir_opened_first", "status_rest",
              "rename_ok", "reject_nodraw", "picker_ok", "files_only_ok"):
        assert out[k] is True, (k, out)
    assert out["files_up"] == out["files_expected"] == 2 and out["files_skipped"] == 1 and out["files_drawings"] == 2
    assert out["dir_groups"] == 2 and out["dir_paths"] == ["eqA", "eqB"] and out["list_upload_rows"] >= 3


def test_work_flow(server):
    base, ts, _, _ = server
    out = _node("smoke_work.js", base, ts, HTML)
    assert out["open"] is True and out["drawings"] == 3 and out["stem"] == "m07_flange"
    assert out["drag_added"] == 1 and out["drag_box_ok"] is True
    assert out["dirty"] is True and out["saved"] is True and out["saved_n"] == 2 and out["saved_label"] == "P1"
    assert out["badge"] is True and out["run"] is True
    assert out["status"] == "ok" and set(out["stages"].split(",")) <= {"ok", "warn", "info"} and out["stage_rows"] >= 2
    assert out["next"].startswith("다음 할 일:") and out["run_head"].startswith("끝남")
    assert out["instances"] == 1 and out["viewer_got_model"] is True and out["downloads"] >= 3
    assert out["after_remove"] == 1
