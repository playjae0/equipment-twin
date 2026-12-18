"""DWG → DXF 변환(R9·R17에서 옮김): 영문 임시 경로 경유, 다시 변환 안 함, 변환기 명령 형태·결과 코드·시간 제한, dwg 명령."""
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


FAKE9 = '''import shutil, sys, time
src, dst = sys.argv[1], sys.argv[2]
mode = open(src, "rb").read()[:5]
if mode == b"FAIL!":
    sys.exit(3)
if mode == b"NOOUT":
    sys.exit(0)
if mode == b"SLEEP":
    time.sleep(30)
shutil.copyfile(src, dst)
'''


@pytest.fixture()
def fake_cfg(tmp_path):
    f = tmp_path / "fake_conv9.py"
    f.write_text(FAKE9, encoding="utf-8")
    return {"converter": "command", "command": [sys.executable, str(f), "{in}", "{out}"], "timeout_s": 20}


def test_build_command_forms(tmp_path):
    src, dst, scr = tmp_path / "a.dwg", tmp_path / "o" / "a.dxf", tmp_path / "s.scr"
    acc = D.build_command({"converter": "accoreconsole", "accoreconsole_path": "C:/AC/accoreconsole.exe"}, src, dst, scr)
    assert acc[0].endswith("accoreconsole.exe") and acc[1:5] == ["/i", str(src), "/s", str(scr)] and "/l" in acc
    oda = D.build_command({"converter": "oda", "oda_path": "ODA", "out_version": "ACAD2013"}, src, dst)
    assert oda == ["ODA", str(src.parent), str(dst.parent), "ACAD2013", "DXF", "0", "1", "a.dwg"]
    cmd = D.build_command({"converter": "command", "command": ["x", "{in}", "{out}", "{out_dir}"]}, src, dst)
    assert cmd == ["x", str(src), str(dst), str(dst.parent)]
    assert D.build_command({"converter": "none"}, src, dst) == []
    assert "DXFOUT" in D.ACCORE_SCRIPT and "{out}" in D.ACCORE_SCRIPT


def test_tool_status_and_missing(tmp_path):
    assert D.tool_status({"converter": "none"})[0] == "WARN"
    assert D.tool_status({"converter": "oda", "oda_path": str(tmp_path / "nope.exe")})[0] == "WARN"
    it = D.convert_file(tmp_path / "a.dwg", tmp_path / "o" / "a.dxf",
                        {"converter": "accoreconsole", "accoreconsole_path": str(tmp_path / "nope.exe")})
    assert it.code == "DWG_TOOL_MISSING"


@pytest.mark.parametrize("content,code", [(b"0\nSECTION", "DWG_OK"), (b"FAIL!", "DWG_FAILED"),
                                          (b"NOOUT", "DWG_NO_OUTPUT")])
def test_convert_codes(tmp_path, fake_cfg, content, code):
    src = tmp_path / "x.dwg"
    src.write_bytes(content)
    assert D.convert_file(src, tmp_path / "o" / "x.dxf", fake_cfg).code == code


def test_convert_timeout(tmp_path, fake_cfg):
    src = tmp_path / "x.dwg"
    src.write_bytes(b"SLEEP")
    it = D.convert_file(src, tmp_path / "o" / "x.dxf", dict(fake_cfg, timeout_s=1))
    assert it.code == "DWG_TIMEOUT"


def test_cli_dwg(tmp_path, fake_cfg, capsys):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.dwg").write_bytes(b"0\nSECTION")
    (tmp_path / "in" / "b.dwg").write_bytes(b"FAIL!")
    cfgp = tmp_path / "c.yaml"
    import yaml
    cfgp.write_text(yaml.safe_dump({"dwg": fake_cfg}), encoding="utf-8")
    from eqtwin.cli import main
    rc = main(["--config", str(cfgp), "dwg", str(tmp_path / "in"), "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "a.dxf").exists() and not (tmp_path / "out" / "b.dxf").exists()
    assert rc == 1   # 실패 1건 → 종료 코드 1
