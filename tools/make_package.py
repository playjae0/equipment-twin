"""반입 zip 만들기: python tools/make_package.py [--out dist]

zip 안 최상위 폴더 eqtwin-<버전>/에 실행에 필요한 파일과 MANIFEST.json(파일별 sha256)을 넣는다.
회사 PC에서는 zip을 풀고 `python -m pip install -r requirements-lock.txt` → `python run.py selftest`.
selftest가 MANIFEST.json으로 파일이 바뀌지 않았는지 확인한다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

INCLUDE_DIRS = ["eqtwin", "mock", "prompts", "docs", "tests", "tools"]
INCLUDE_FILES = ["run.py", "README.md", "STATUS.md", "requirements.txt", "requirements-lock.txt",
                 "requirements-dev.txt", "pyproject.toml", "config/default.yaml", "config/inhouse.example.yaml"]
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", "out"}       # mock/out 등 생성물
EXCLUDE_SUFFIX = {".pyc", ".pyo"}
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def collect(root: Path = ROOT):
    files = [root / f for f in INCLUDE_FILES if (root / f).exists()]
    for d in INCLUDE_DIRS:
        for p in sorted((root / d).rglob("*")):
            rel = p.relative_to(root)
            if p.is_file() and not (set(rel.parts) & EXCLUDE_PARTS) and p.suffix not in EXCLUDE_SUFFIX:
                files.append(p)
    return sorted(set(files), key=lambda p: p.relative_to(root).as_posix())


def commit(root: Path = ROOT) -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def build(out_dir: Path, root: Path = ROOT) -> Path:
    from eqtwin import __version__
    files = collect(root)
    man = {"name": "eqtwin", "version": __version__, "commit": commit(root),
           "python": "3.10-3.12 (3.11 권장)", "install": "python -m pip install -r requirements-lock.txt",
           "files": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    sha = man["commit"][:7] or "nogit"
    top = f"eqtwin-{__version__}"
    out_dir.mkdir(parents=True, exist_ok=True)
    zp = out_dir / f"{top}-{sha}.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            zi = zipfile.ZipInfo(f"{top}/{p.relative_to(root).as_posix()}", FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, p.read_bytes())
        zi = zipfile.ZipInfo(f"{top}/MANIFEST.json", FIXED_TIME)
        zi.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(zi, json.dumps(man, ensure_ascii=False, indent=1))
    return zp


def main() -> int:
    for st in (sys.stdout, sys.stderr):
        st.reconfigure(encoding="utf-8", errors="replace")   # Windows 콘솔 기본 인코딩에서 한글 출력 오류 방지
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    a = ap.parse_args()
    zp = build(Path(a.out))
    with zipfile.ZipFile(zp) as z:
        n = len(z.namelist())
    print(f"{zp} ({zp.stat().st_size / 1024:.0f} KB, 파일 {n}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
