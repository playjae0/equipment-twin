"""작업대 폴더·업로드 경로. 업로드 폴더 밖이나 도면이 아닌 확장자는 거절한다."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from ..config import ROOT
from ..io.dwg import scan_input

UPLOAD_EXT = (".dwg", ".dxf")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class UiError(ValueError):
    pass


def run_root(cfg: dict) -> Path:
    r = Path(cfg.get("run_dir", "runs"))
    return r if r.is_absolute() else ROOT / r


def upload_root(cfg: dict) -> Path:
    """끌어다 놓은 도면을 두는 폴더(설비 1대 = 하위 폴더 1개). 설정 ui.upload_dir, 비우면 run_dir/uploads."""
    r = (cfg.get("ui") or {}).get("upload_dir") or ""
    return Path(r) if r else run_root(cfg) / "uploads"


def work_root(cfg: dict) -> Path:
    r = (cfg.get("ui") or {}).get("work_dir") or ""
    return Path(r) if r else run_root(cfg) / "ui"


def default_drawings_root(cfg: dict) -> Path:
    r = (cfg.get("ui") or {}).get("drawings_root") or ""
    return Path(r) if r else run_root(cfg) / "testset"


def safe_name(name: str, fallback: str = "upload") -> str:
    """경로 구분자·예약 문자를 뺀 이름 1단계. 상위 폴더 이동(..)이나 절대 경로가 되지 않는다."""
    n = Path(str(name).replace("\\", "/")).name
    n = _BAD_NAME.sub("_", n).strip().strip(".")
    return n[:120] or fallback


def new_upload_folder(cfg: dict, name: str) -> Path:
    """업로드용 새 설비 폴더. 같은 이름이 있으면 _2, _3 …을 붙인다(기존 폴더에 섞지 않음)."""
    root = upload_root(cfg)
    root.mkdir(parents=True, exist_ok=True)
    base = safe_name(name, "equipment")
    p, i = root / base, 2
    while p.exists():
        p, i = root / f"{base}_{i}", i + 1
    p.mkdir()
    return p


def upload_target(cfg: dict, folder: str, name: str) -> Path:
    root = upload_root(cfg).resolve()
    d = (root / safe_name(folder, "")).resolve() if safe_name(folder, "") else None
    if d is None or d.parent != root or not d.is_dir():
        raise UiError(f"업로드 폴더 없음: {folder}")
    n = safe_name(name, "")
    if not n or Path(n).suffix.lower() not in UPLOAD_EXT:
        raise UiError(f"도면 파일이 아님(.dwg·.dxf만 받음): {name}")
    return d / n


def _folder_row(p: Path, source: str) -> Optional[dict]:
    try:
        files = [f for f in p.iterdir() if f.is_file()]
    except OSError:
        return None
    n = sum(1 for f in files if f.suffix.lower() == ".dxf")
    m = sum(1 for f in files if f.suffix.lower() == ".dwg")
    if not (n or m):
        return None
    return {"name": p.name, "path": str(p), "dxf": n, "dwg": m, "source": source,
            "mtime": round(max((f.stat().st_mtime for f in files), default=0.0), 1)}


def list_folders(root: Path, limit: int = 500, source: str = "drawings") -> List[dict]:
    """DXF 또는 DWG가 든 폴더 목록. root 자체에 도면이 있으면 root도 한 줄."""
    root = Path(root)
    if not root.is_dir():
        return []
    out = []
    me = _folder_row(root, source)
    if me:
        out.append(me)
    for p in sorted(root.iterdir()):
        if p.is_dir() and not p.name.startswith((".", "_")):
            r = _folder_row(p, source)
            if r:
                out.append(r)
        if len(out) >= limit:
            break
    return out


def folders_note(root: Path, rows: List[dict]) -> str:
    """기준 폴더 목록이 비었을 때 이유(화면 안내용). 목록이 있으면 빈 문자열."""
    if rows:
        return ""
    root = Path(root)
    if not root.exists():
        return "아직 등록된 도면 폴더가 없습니다. 도면 파일을 끌어다 놓거나 [도면 파일 올리기]를 누르세요"
    scan = scan_input(root)
    if scan["reason"] == "DRAWINGS_IN_SUBFOLDERS":
        return f"도면 폴더 {root}: 도면이 한 단계 아래 폴더에 있습니다 ({', '.join(scan['subfolders'][:3])}). 그 폴더 경로를 넣고 [폴더 열기]를 누르세요"
    return f"도면 폴더 {root}에 도면이 든 폴더가 없습니다. 도면 파일을 끌어다 놓거나 [도면 파일 올리기]를 누르세요"
