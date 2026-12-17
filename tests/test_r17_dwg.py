"""R17 DWG 변환: 영문 임시 경로 경유(한글·공백 경로 회피), 다시 변환 안 함, 도면 고르기의 변환 실패 표시."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from eqtwin.config import load_config
from eqtwin.io import dwg as D

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"
warnings.filterwarnings("ignore", category=DeprecationWarning)

# 받은 경로를 기록하고, 입력 앞 5바이트로 결과를 정하는 가짜 변환기
FAKE = '''import shutil, sys
src, dst, log = sys.argv[1], sys.argv[2], sys.argv[3]
with open(log, "a", encoding="utf-8") as f:
    f.write(src + "|" + dst + "\\n")
mode = open(src, "rb").read()[:5]
if mode == b"FAIL!":
    sys.exit(3)
if mode == b"NOOUT":
    sys.exit(0)
shutil.copyfile(src, dst)
'''


@pytest.fixture()
def conv(tmp_path):
    f = tmp_path / "fake_conv.py"
    f.write_text(FAKE, encoding="utf-8")
    log = tmp_path / "calls.txt"
    cfg = {"converter": "command", "command": [sys.executable, str(f), "{in}", "{out}", str(log)], "timeout_s": 30}
    return cfg, log


def _calls(log: Path):
    return [ln.split("|") for ln in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def _plain(s: str) -> bool:
    return s.isascii() and " " not in s


def test_korean_space_paths_reach_tool_as_ascii(tmp_path, conv):
    cfg, log = conv
    src_dir = tmp_path / "설비 도면 1"
    src_dir.mkdir()
    src = src_dir / "로봇 이송.dwg"
    src.write_bytes(b"0\nSECTION")
    dst = tmp_path / "작업 폴더" / "dxf" / "로봇 이송.dxf"
    it = D.convert_file(src, dst, cfg)
    assert it.code == "DWG_OK" and dst.exists() and dst.read_bytes() == b"0\nSECTION"
    (a, b), = _calls(log)
    assert _plain(a) and _plain(b) and a.endswith("drawing.dwg") and b.endswith("drawing.dxf")
    assert not Path(a).exists()        # 임시 폴더는 지워진다


def test_accoreconsole_script_has_ascii_out(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["scr"] = Path(cmd[cmd.index("/s") + 1]).read_text(encoding="utf-8")
        out = seen["scr"].split('"_.DXFOUT" "')[1].split('"')[0]
        Path(out).write_bytes(b"0\nSECTION")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    exe = tmp_path / "accoreconsole.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(D.subprocess, "run", fake_run)
    src = tmp_path / "한글 폴더" / "도면.dwg"
    src.parent.mkdir()
    src.write_bytes(b"x")
    dst = tmp_path / "출력" / "도면.dxf"
    it = D.convert_file(src, dst, {"converter": "accoreconsole", "accoreconsole_path": str(exe)})
    assert it.code == "DWG_OK" and dst.exists()
    assert seen["scr"].isascii() and _plain(seen["cmd"][seen["cmd"].index("/i") + 1])


def test_temp_root_skips_non_ascii(tmp_path, monkeypatch):
    monkeypatch.setattr(D.tempfile, "gettempdir", lambda: str(tmp_path / "사용자" / "Temp"))
    monkeypatch.delenv("PUBLIC", raising=False)
    monkeypatch.delenv("ProgramData", raising=False)
    r = D.temp_root({"temp_dir": str(tmp_path / "한글")})
    assert _plain(str(r)) and r.exists()
    assert D.temp_root({"temp_dir": str(tmp_path / "ascii_tmp")}) == tmp_path / "ascii_tmp"


def test_prepare_reuses_fresh_dxf(tmp_path, conv):
    cfg, log = conv
    src = tmp_path / "eq"
    src.mkdir()
    (src / "a.dwg").write_bytes(b"0\nSECTION")
    (src / "b.dwg").write_bytes(b"NOOUT")
    out, rep = D.prepare_drawings(src, tmp_path / "w", cfg)
    assert rep.ok == 1 and rep.codes() == {"DWG_OK": 1, "DWG_NO_OUTPUT": 1} and len(_calls(log)) == 2
    assert "b.dwg DWG_NO_OUTPUT" in rep.message() and "2개 중 1개" in rep.message()
    out, rep2 = D.prepare_drawings(src, tmp_path / "w", cfg)
    assert [i.cached for i in rep2.items] == [True, False] and len(_calls(log)) == 3   # 실패한 것만 다시 시도
    import os
    os.utime(src / "a.dwg", (2e9, 2e9))      # DWG가 더 새것이면 다시 변환
    _, rep3 = D.prepare_drawings(src, tmp_path / "w", cfg)
    assert rep3.items[0].cached is False and len(_calls(log)) == 5
    assert json.loads((out / "convert.json").read_text(encoding="utf-8"))["items"][0]["cached"] is False


def _client(cfg, work):
    from fastapi.testclient import TestClient

    from eqtwin.ui.app import create_app
    return TestClient(create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, work))


def _cfg(conv_cfg):
    cfg = load_config()
    cfg["dwg"] = conv_cfg
    return cfg


def test_survey_reports_partial_and_total_failure(tmp_path, conv):
    from mock.build import write_bundle
    b = write_bundle(tmp_path / "b", "m1", "d0", 0)
    good = sorted(b.glob("*.dxf"))
    eq = tmp_path / "올림" / "설비 A"
    eq.mkdir(parents=True)
    for p in good:
        shutil.copyfile(p, eq / f"{p.stem}.dwg")
    (eq / "망가진 도면.dwg").write_bytes(b"FAIL!")
    c = _client(_cfg(conv[0]), tmp_path / "work")
    r = c.post("/api/survey", json={"path": str(eq), "llm": "none"})
    assert r.status_code == 200, r.text
    sv = r.json()
    cv = sv["convert"]
    assert cv["total"] == len(good) + 1 and cv["ok"] == len(good)
    assert cv["failed"] == [{"file": "망가진 도면.dwg", "code": "DWG_FAILED"}]
    assert "망가진 도면.dwg DWG_FAILED" in cv["message"] and len(sv["files"]) == len(good)
    # 바뀌지 못한 도면 미리보기 → 이유가 붙은 오류
    r = c.get("/api/survey/sheet", params={"path": str(eq), "file": "망가진 도면.dwg"})
    assert r.status_code >= 400 and "DXF 변환 실패 DWG_FAILED" in r.text
    # 전부 실패 → 조용히 0장이 아니라 오류
    eq2 = tmp_path / "올림" / "설비 B"
    eq2.mkdir()
    (eq2 / "x.dwg").write_bytes(b"NOOUT")
    r = c.post("/api/survey", json={"path": str(eq2), "llm": "none"})
    assert r.status_code >= 400 and "DWG_NO_OUTPUT" in r.text and "convert.json" in r.text
    # DWG가 없는 폴더는 convert 없음
    r = c.post("/api/survey", json={"path": str(b), "llm": "none"})
    assert r.status_code == 200 and r.json()["convert"] is None


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_ui_shows_convert_failure():
    r = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "js" / "smoke_convert.js"), str(STATIC / "index.html")],
                       capture_output=True, text=True, timeout=120, encoding="utf-8")
    R = json.loads((r.stdout.strip().splitlines() or ["{}"])[-1])
    assert "fatal" not in R, R
    assert R["partial_err"] and "b.dwg DWG_NO_OUTPUT" in R["partial_status"] and "convert.json" in R["partial_status"]
    assert "DXF 변환 실패 1" in R["partial_head"] and "DWG_NO_OUTPUT" in R["partial_msg"]
    assert R["all_err"] and "DWG_NO_OUTPUT" in R["all_status"] and "실패" in R["all_status"]
    assert R["none_err"] is False
