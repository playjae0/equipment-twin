"""반입 zip 점검: python tools/package_smoke.py <zip> [--venv] [--work 폴더] [--report 결과.json]

회사 PC에서 할 일을 그대로 따라 한다: zip 풀기 → (--venv면 새 가상환경 + requirements-lock.txt 설치) →
selftest → mock 설비 10대 + 깨진 폴더 2개 일괄 실행 → 반출 요약 → 요약에 도면 문자열이 없는지 확인.
CI package 작업(ubuntu·windows × Python 3.10~3.12)이 이 스크립트를 돌린다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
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


def forbidden_strings(bundles: list) -> set:
    """mock 도면에 들어 있는 글자: 설비·도면 번호, 유닛 이름, 파일 이름, BOM 칸, 표제란 값."""
    out = set()
    for b in bundles:
        lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
        out.add(b.name)
        for sh_ in lab.get("sheets", []):
            out.add(Path(sh_["file"]).stem)
            out.add(sh_["file"])
        for site, scopes in lab.get("sites", {}).items():
            for v in scopes.values():
                stack = [v]
                while stack:
                    x = stack.pop()
                    if isinstance(x, dict):
                        stack += list(x.values())
                    elif isinstance(x, list):
                        stack += x
                    elif isinstance(x, str) and len(x) >= 4 and not re.fullmatch(r"[a-z_]+|\d{4}-\d{2}-\d{2}", x):
                        out.add(x)          # 소문자 단어(관절 종류 등 명세 enum 값)와 날짜는 도면 고유 글자가 아니므로 제외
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
    r = sh([py, "run.py", "mock", "gen", "--kind", "all", "--difficulty", "d0", "--seeds", "0-4", "--out",
            "runs/smoke_in"], top, log)
    ok &= r.returncode == 0
    inp = top / "runs" / "smoke_in"
    bundles = sorted(p for p in inp.iterdir() if (p / "labels.json").exists())
    (inp / "zz_empty").mkdir(exist_ok=True)
    (inp / "zz_broken").mkdir(exist_ok=True)
    (inp / "zz_broken" / "bad.dxf").write_text("not a dxf", encoding="utf-8")
    r = sh([py, "run.py", "batch", "runs/smoke_in", "--out", "runs/smoke_batch", "--llm", "mock", "--fixture", "auto",
            "--export", "runs/smoke_export"], top, log)
    ok &= r.returncode == 0
    batch = json.loads((top / "runs" / "smoke_batch" / "batch.json").read_text(encoding="utf-8"))
    by_name = {it["name"]: it for it in batch["items"]}
    mock_ok = sum(1 for b in bundles if "OK" in by_name.get(b.name, {}).get("codes", []))
    res["batch"] = {"equipment": batch["counts"]["equipment"], "mock": len(bundles), "mock_ok": mock_ok,
                    "empty": by_name.get("zz_empty", {}).get("codes"), "broken": by_name.get("zz_broken", {}).get("codes")}
    ok &= len(bundles) == 10 and mock_ok == 10 and batch["counts"]["equipment"] == 12
    ex_json = (top / "runs" / "smoke_export" / "export_summary.json").read_text(encoding="utf-8")
    ex_md = (top / "runs" / "smoke_export" / "export_summary.md").read_text(encoding="utf-8")
    forb = forbidden_strings(bundles)
    leaks = sorted(s for s in forb if s in ex_json or s in ex_md)
    res["export"] = {"forbidden_checked": len(forb), "leaks": leaks[:20], "bytes": len(ex_json)}
    ok &= not leaks
    res["ok"] = bool(ok)
    print(json.dumps({k: v for k, v in res.items() if k != "steps"}, ensure_ascii=False, indent=1))
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
