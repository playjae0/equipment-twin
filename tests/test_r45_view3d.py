"""R45: 공용 3D 도구 줄(그림 받기·불투명·단면)과 화면 LLM 토큰 표시(실측·추정 구분)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "eqtwin" / "ui" / "static"
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node 없음")
def test_tools3d_drive_viewer():
    p = subprocess.run([NODE, str(HERE / "js" / "smoke_tools3d.js"), str(STATIC)], capture_output=True, text=True,
                       timeout=120)
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout.strip().splitlines()[-1])
    assert r["buttons"] == 3 and r["opPopOpen"]
    assert r["alpha"] == 0.4 and r["blend"]
    assert r["section"] == {"axis": 2, "f": 0.25, "s": 1} and r["clipOn"] == 1
    assert r["clip"] == [0, 0, 1, 7.5] and r["flipClip"] == [0, 0, -1, -7.5]   # z 범위 0~30의 25%
    assert r["off"] is None
    assert r["png"].startswith("data:image/png") and r["name"]


def test_tools3d_on_every_3d_screen():
    for html, js in (("index.html", "app.js"), ("twin.html", "twin.js"), ("editor.html", "editor_view.js")):
        h = (STATIC / html).read_text(encoding="utf-8")
        assert "/static/view3d_tools.js" in h, html
        assert "attach3dTools(" in (STATIC / js).read_text(encoding="utf-8"), js
    ev = (STATIC / "editor_view.js").read_text(encoding="utf-8")
    assert "localClippingEnabled = true" in ev and "THREE.BackSide" in ev   # 단면 채움


def _row(n, pin, pout, est_in=100, est_out=20):
    return {"n": n, "stage": "S2", "client": "openai", "prompt_tokens": pin, "completion_tokens": pout,
            "est_in_tokens": est_in, "est_out_tokens": est_out, "n_images": 0, "ok": True, "seconds": 1.0}


def test_llm_usage_parts_and_total(tmp_path):
    from eqtwin.config import load_config
    from eqtwin.ui.app import Session
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "work")})
    s = Session(cfg)
    s.src = tmp_path / "eq"
    d = s.stem_dir("m01")
    a, b = d / "parts" / "S001.P1", d / "parts" / "S001.P2"
    a.mkdir(parents=True), b.mkdir(parents=True)
    (a / "calls.jsonl").write_text(json.dumps(_row(1, 2000, 300)) + "\n" + json.dumps(_row(2, 1500, 200)) + "\n",
                                   encoding="utf-8")
    (b / "calls.jsonl").write_text(json.dumps(_row(1, None, None)) + "\n{\"n\": 2, \"sta", encoding="utf-8")  # 쓰는 중
    u = s.llm_usage("m01")
    assert u["parts"]["S001.P1"] == {"calls": 2, "in_tokens": 3500, "out_tokens": 500, "tokens": "measured"}
    assert u["parts"]["S001.P2"] == {"calls": 1, "in_tokens": 100, "out_tokens": 20, "tokens": "estimated"}
    assert u["total"] == {"calls": 3, "in_tokens": 3600, "out_tokens": 520, "tokens": "mixed"}
    assert s.job("m01")["llm"] == u
    assert s.llm_usage("none")["total"]["calls"] == 0


def test_llm_line_text_in_app():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "API가 토큰 수를 주지 않음" in js and "renderLlm(j)" in js
    h = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'id="llmSum"' in h and 'id="llmParts"' in h
