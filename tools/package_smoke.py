"""배포 zip의 무결성, 제한 실행기, 화면과 보관함 API를 점검한다."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import venv
import zipfile
from pathlib import Path


def sh(cmd, cwd, log):
    t0 = time.time()
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONWARNINGS="ignore")
    env.pop("EQTWIN_CONFIG", None)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    log.append({"cmd": " ".join(str(c) for c in cmd[1:]), "rc": r.returncode, "seconds": round(time.time() - t0, 1),
                "out": r.stdout[-3000:], "err": r.stderr[-2000:]})
    print(f"$ {' '.join(str(c) for c in cmd[1:])}  → rc {r.returncode} ({time.time() - t0:.1f} s)")
    print(r.stdout[-1500:])
    if r.returncode != 0:
        print(r.stderr[-1500:])
    return r


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        st.reconfigure(encoding="utf-8", errors="replace")   # Windows 콘솔 기본 인코딩에서 한글 출력 오류 방지
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", help="zip 파일 또는 zip이 든 폴더(가장 최근 eqtwin-*.zip 사용)")
    ap.add_argument("--venv", action="store_true", help="새 가상환경에 requirements-lock.txt 설치")
    ap.add_argument("--work", help="풀 폴더 (기본 임시 폴더)")
    ap.add_argument("--report")
    a = ap.parse_args()
    if Path(a.zip).is_dir():
        a.zip = str(max(Path(a.zip).glob("eqtwin-*.zip"), key=lambda p: p.stat().st_mtime))
    work = Path(a.work or tempfile.mkdtemp(prefix="eqtwin_pkg_")).resolve()   # 하위 명령은 cwd=풀린 폴더에서 돌므로 절대 경로로
    work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(a.zip) as z:
        z.extractall(work)
    top = next(p for p in work.iterdir() if p.is_dir() and p.name.startswith("eqtwin-"))
    log: list = []
    py = sys.executable
    if a.venv:
        vd = work / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(vd)
        py = str(vd / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        r = sh([py, "-m", "pip", "install", "-q", "-r", "requirements-lock.txt"], top, log)
        if r.returncode:
            return 1
    res = {"zip": Path(a.zip).name, "venv": a.venv, "python": sys.version.split()[0], "steps": log}
    ok = True
    r = sh([py, "run.py", "selftest", "--report", "runs/selftest.json"], top, log)
    res["selftest"] = r.returncode == 0
    ok &= res["selftest"]
    check = """
from fastapi.testclient import TestClient
from eqtwin.config import load_config
from eqtwin.ui.app import create_app
with TestClient(create_app(load_config())) as client:
    page = client.get('/')
    assert page.status_code == 200 and page.url.path == '/app'
    assert client.get('/api/units').json() == []
    assert client.get('/static/vendor/three-r159/three.min.js').is_success
    assert client.get('/static/app/aging.js').is_success
    assert client.get('/editor').status_code == client.get('/twin').status_code == 404
"""
    res["app"] = sh([py, "-c", check], top, log).returncode == 0
    ok &= res["app"]
    res["ok"] = bool(ok)
    print(json.dumps({k: v for k, v in res.items() if k != "steps"}, ensure_ascii=False, indent=1))
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
