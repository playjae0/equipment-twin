"""반입 zip 점검: python tools/package_smoke.py <zip> [--venv] [--work 폴더] [--report 결과.json]

회사 PC에서 할 일을 그대로 따라 한다: zip 풀기 → (--venv면 새 가상환경 + requirements-lock.txt 설치) →
selftest → 시험 세트 생성(27장) + 깨진 DXF 1개 → inhouse(--llm script) → 반출 검사 → 반출 묶음에 도면 글자가 없는지 확인.
CI package 작업(ubuntu·windows × Python 3.11~3.12)이 이 스크립트를 돌린다.
"""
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


def forbidden_strings(ts: Path) -> set:
    """시험 도면에 들어 있는 글자: 파일 이름, 레이어 이름, 문자(TEXT·MTEXT) 값."""
    import ezdxf
    out = set()
    for p in ts.glob("[mv]*.dxf"):
        out |= {p.name, p.stem}
        doc = ezdxf.readfile(p)
        out |= {ly.dxf.name for ly in doc.layers if len(ly.dxf.name) >= 3 and ly.dxf.name != "0"}
        for e in doc.modelspace().query("TEXT MTEXT"):
            t = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
            if len(t) >= 4:
                out.add(t)
    return out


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
    r = sh([py, "run.py", "testset", "--out", "runs/smoke_ts"], top, log)
    res["testset"] = r.returncode == 0
    ok &= res["testset"]
    ts = top / "runs" / "smoke_ts"
    n_ts = len(list(ts.glob("*.dxf")))
    (ts / "zz_broken.dxf").write_text("not a dxf", encoding="utf-8")
    r = sh([py, "run.py", "inhouse", "runs/smoke_ts", "--llm", "script", "--out", "runs/smoke_ih"], top, log)
    res["inhouse"] = r.returncode == 0
    ok &= res["inhouse"]
    exp = top / "runs" / "smoke_ih" / "export"
    files = sorted(exp.glob("*.json"))
    r = sh([py, "run.py", "export-check", *[str(f) for f in files]], top, log)
    ok &= r.returncode == 0 and len(files) >= 2
    data = json.loads((exp / "inhouse.json").read_text(encoding="utf-8"))
    codes = [x.get("code") for x in data.get("sheets", [])]
    res["read"] = {"sheets": len(codes), "ok": codes.count("READ_OK"), "fail": codes.count("READ_FAIL")}
    ok &= n_ts > 0 and res["read"]["ok"] == n_ts and res["read"]["fail"] == 1
    text = "".join(f.read_text(encoding="utf-8") for f in files)
    forb = forbidden_strings(ts)
    leaks = sorted(s_ for s_ in forb if s_ in text)
    res["export"] = {"forbidden_checked": len(forb), "leaks": leaks[:20], "bytes": len(text)}
    ok &= not leaks
    res["ok"] = bool(ok)
    print(json.dumps({k: v for k, v in res.items() if k != "steps"}, ensure_ascii=False, indent=1))
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
