"""DWG → DXF 변환 래퍼. 외부 도구를 파일마다 한 번씩 부르고, 결과를 오류 코드로 돌려준다.

변환기(dwg.converter):
- accoreconsole: AutoCAD 명령줄 엔진. 파일마다 스크립트(.scr)를 만들어 `/i 입력 /s 스크립트`로 실행
- oda: ODA File Converter. `입력폴더 출력폴더 버전 DXF 0 1 파일이름`
- command: 임의 명령. dwg.command 목록의 {in}·{out}·{out_dir}을 바꿔 실행 (사내 다른 도구, 시험용)
- none: 변환하지 않음 (DWG가 있으면 DWG_TOOL_MISSING)

DXF는 변환 없이 그대로 쓴다. 도구 출력 문자열은 내부 기록(convert.json)에만 남고 반출 요약에는 코드만 간다.

경로: 변환기에는 영문(ASCII)·공백 없는 임시 폴더의 drawing.dwg → drawing.dxf만 넘기고, 결과를 원래 이름으로 옮긴다.
AutoCAD 스크립트(.scr)는 시스템 코드페이지로 읽히므로 한글이 든 경로가 깨져 DXF가 나오지 않는 경우를 피한다(R17).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# accoreconsole 기본 스크립트. AutoCAD 버전·언어에 따라 명령 응답 순서가 다르면 config dwg.accore_script로 바꾼다.
ACCORE_SCRIPT = '(command "_.DXFOUT" "{out}" "_V" "{version}" "16")\n'

CODES = ("DWG_OK", "DWG_TOOL_MISSING", "DWG_TIMEOUT", "DWG_FAILED", "DWG_NO_OUTPUT")
_ODA_VER = {"ACAD2018": "ACAD2018", "ACAD2013": "ACAD2013", "ACAD2010": "ACAD2010", "ACAD2007": "ACAD2007"}
_ACCORE_VER = {"ACAD2018": "2018", "ACAD2013": "2013", "ACAD2010": "2010", "ACAD2007": "2007"}


@dataclass
class ConvertItem:
    src: str
    dst: str
    code: str
    seconds: float = 0.0
    detail: str = ""          # 도구 출력 끝부분 (내부 기록용)
    cached: bool = False      # 앞서 만든 DXF가 DWG보다 새것이라 다시 변환하지 않음


@dataclass
class ConvertReport:
    converter: str
    items: List[ConvertItem] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for i in self.items if i.code == "DWG_OK")

    @property
    def failed(self) -> List[ConvertItem]:
        return [i for i in self.items if i.code != "DWG_OK"]

    def message(self, limit: int = 3) -> str:
        """실패 안내 한 줄(화면용). 실패가 없으면 빈 문자열."""
        bad = self.failed
        if not bad:
            return ""
        parts = []
        for i in bad[:limit]:
            d = " ".join((i.detail or "").split())[-160:]
            parts.append(f"{i.src} {i.code}" + (f" ({d})" if d else ""))
        more = f" 외 {len(bad) - limit}개" if len(bad) > limit else ""
        return f"DWG {len(self.items)}개 중 {len(bad)}개를 DXF로 바꾸지 못함: " + "; ".join(parts) + more

    def codes(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for i in self.items:
            out[i.code] = out.get(i.code, 0) + 1
        return out

    def to_dict(self) -> dict:
        return {"converter": self.converter, "ok": self.ok, "codes": self.codes(),
                "items": [asdict(i) for i in self.items]}


def _posix(p: Path) -> str:
    return str(Path(p).resolve()).replace("\\", "/")


def build_command(dcfg: dict, src: Path, dst: Path, script: Optional[Path] = None) -> List[str]:
    """변환 명령 목록. 실행하지 않는다(시험·문서용으로도 쓴다)."""
    kind = dcfg.get("converter", "none")
    if kind == "accoreconsole":
        return [str(dcfg.get("accoreconsole_path") or "accoreconsole.exe"), "/i", str(src), "/s", str(script),
                "/l", str(dcfg.get("accore_lang", "en-US"))]
    if kind == "oda":
        ver = _ODA_VER.get(str(dcfg.get("out_version", "ACAD2018")), "ACAD2018")
        return [str(dcfg.get("oda_path") or "ODAFileConverter"), str(src.parent), str(dst.parent), ver, "DXF",
                "0", "1", src.name]
    if kind == "command":
        rep = {"{in}": str(src), "{out}": str(dst), "{out_dir}": str(dst.parent)}
        out = []
        for a in dcfg.get("command") or []:
            a = str(a)
            for k, v in rep.items():
                a = a.replace(k, v)
            out.append(a)
        return out
    return []


def tool_status(dcfg: dict) -> Tuple[str, str]:
    """(OK|WARN, 설명). 변환 도구가 설정되어 있고 파일이 있는지. 실행은 하지 않는다."""
    kind = dcfg.get("converter", "none")
    if kind == "none":
        return "WARN", "dwg.converter = none (DXF만 받음)"
    if kind == "command":
        cmd = dcfg.get("command") or []
        return ("OK", f"command {cmd[0] if cmd else '(비어 있음)'}") if cmd else ("WARN", "dwg.command가 비어 있음")
    key = "accoreconsole_path" if kind == "accoreconsole" else "oda_path"
    path = dcfg.get(key) or ""
    if not path:
        found = shutil.which("accoreconsole" if kind == "accoreconsole" else "ODAFileConverter")
        return ("OK", f"{kind} {found}") if found else ("WARN", f"{kind}: dwg.{key}가 비어 있고 PATH에도 없음")
    return ("OK", f"{kind} {path}") if Path(path).exists() else ("WARN", f"{kind}: 파일 없음 {path}")


def _tool_exists(cmd: List[str]) -> bool:
    if not cmd:
        return False
    exe = cmd[0]
    return Path(exe).exists() or shutil.which(exe) is not None


def _plain(s: str) -> bool:
    """영문(ASCII)이고 공백이 없는 경로인가."""
    try:
        s.encode("ascii")
    except UnicodeEncodeError:
        return False
    return " " not in s


def temp_root(dcfg: dict) -> Path:
    """변환용 임시 폴더의 상위. 영문·공백 없는 첫 후보(설정 dwg.temp_dir → 시스템 임시 → 공용 폴더 → 프로그램 폴더 runs)."""
    here = Path(__file__).resolve().parents[2]
    cands = [dcfg.get("temp_dir") or "", tempfile.gettempdir(),
             os.path.join(os.environ.get("PUBLIC", ""), "eqtwin_tmp") if os.environ.get("PUBLIC") else "",
             os.path.join(os.environ.get("ProgramData", ""), "eqtwin_tmp") if os.environ.get("ProgramData") else "",
             str(here / "runs" / "_dwgtmp")]
    for c in cands:
        if not c or not _plain(str(c)):
            continue
        try:
            Path(c).mkdir(parents=True, exist_ok=True)
            return Path(c)
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def convert_file(src: Path, dst: Path, dcfg: dict) -> ConvertItem:
    """DWG 1개 → DXF 1개. 변환기에는 임시 폴더의 drawing.dwg·drawing.dxf만 넘긴다(한글·공백 경로 회피)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    item = ConvertItem(src.name, dst.name, "DWG_FAILED")
    t0 = time.time()
    root = temp_root(dcfg)
    with tempfile.TemporaryDirectory(prefix="eqt", dir=str(root), ignore_cleanup_errors=True) as td:
        tin, tout = Path(td) / "in" / "drawing.dwg", Path(td) / "out" / "drawing.dxf"
        tin.parent.mkdir()
        tout.parent.mkdir()
        script = None
        if dcfg.get("converter") == "accoreconsole":
            script = Path(td) / "to_dxf.scr"
            ver = _ACCORE_VER.get(str(dcfg.get("out_version", "ACAD2018")), "2018")
            text = (dcfg.get("accore_script") or ACCORE_SCRIPT).replace("{out}", _posix(tout)).replace(
                "{version}", ver)
            script.write_text(text, encoding="utf-8")
        cmd = build_command(dcfg, tin, tout, script)
        if not _tool_exists(cmd):
            item.code, item.detail = "DWG_TOOL_MISSING", f"도구 없음: {cmd[0] if cmd else dcfg.get('converter')}"
            return item
        try:
            shutil.copyfile(src, tin)
        except OSError as e:
            item.detail = f"DWG를 임시 폴더로 복사 못함 {type(e).__name__}: {e}"
            return item
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=float(dcfg.get("timeout_s", 180)))
            tail = (p.stdout or b"")[-400:] + (p.stderr or b"")[-400:]
            item.detail = tail.decode("utf-8", "replace").replace("\x00", "")
            if tout.exists() and tout.stat().st_size > 0:
                shutil.move(str(tout), str(dst))
                item.code = "DWG_OK"
            else:
                item.code = "DWG_NO_OUTPUT" if p.returncode == 0 else "DWG_FAILED"
        except subprocess.TimeoutExpired:
            item.code, item.detail = "DWG_TIMEOUT", f"{dcfg.get('timeout_s', 180)} s 초과"
        except OSError as e:
            item.code, item.detail = "DWG_FAILED", f"{type(e).__name__}: {e}"
    item.seconds = round(time.time() - t0, 2)
    return item


def drawing_files(src: Path) -> Tuple[List[Path], List[Path]]:
    """폴더 안 (DXF, DWG) 목록. 하위 폴더는 보지 않는다(설비 1대 = 폴더 1개)."""
    src = Path(src)
    if src.is_file():
        files = [src]
    elif src.is_dir():
        files = sorted(p for p in src.iterdir() if p.is_file())
    else:
        files = []
    return ([p for p in files if p.suffix.lower() == ".dxf"], [p for p in files if p.suffix.lower() == ".dwg"])


DRAWING_EXT = (".dxf", ".dwg")


def scan_input(src: Path, depth: int = 3) -> dict:
    """입력 경로 점검. 도면을 못 찾으면 reason에 이유 코드를 넣는다(조용히 0건으로 끝내지 않기 위해).

    reason: None(도면 있음) | PATH_MISSING | NOT_DRAWING_FILE | NO_DRAWINGS | DRAWINGS_IN_SUBFOLDERS
    subfolders: 도면이 바로 든 하위 폴더(src 기준 상대 경로, depth 단계까지, 최대 20개)
    """
    src = Path(src)
    out = {"path": str(src), "exists": src.exists(), "is_file": src.is_file(), "dxf": 0, "dwg": 0,
           "other": 0, "subfolders": [], "reason": None}
    if not src.exists():
        out["reason"] = "PATH_MISSING"
        return out
    if src.is_file():
        ext = src.suffix.lower()
        if ext in DRAWING_EXT:
            out[ext[1:]] = 1
        else:
            out["reason"] = "NOT_DRAWING_FILE"
        return out
    dxfs, dwgs = drawing_files(src)
    out["dxf"], out["dwg"] = len(dxfs), len(dwgs)
    out["other"] = sum(1 for p in src.iterdir() if p.is_file()) - len(dxfs) - len(dwgs)
    if dxfs or dwgs:
        return out
    subs: List[str] = []

    def walk(d: Path, level: int) -> None:
        if level > depth or len(subs) >= 20:
            return
        try:
            kids = sorted(p for p in d.iterdir() if p.is_dir() and not p.name.startswith("."))
        except OSError:
            return
        for k in kids:
            try:
                if any(f.is_file() and f.suffix.lower() in DRAWING_EXT for f in k.iterdir()):
                    subs.append(k.relative_to(src).as_posix())
            except OSError:
                continue
            walk(k, level + 1)

    walk(src, 1)
    out["subfolders"] = subs
    out["reason"] = "DRAWINGS_IN_SUBFOLDERS" if subs else "NO_DRAWINGS"
    return out


def explain(scan: dict) -> str:
    """scan_input 결과 → 사람이 읽을 한 줄 안내. 도면이 있으면 빈 문자열."""
    r, p = scan.get("reason"), scan.get("path")
    if r is None:
        return ""
    if r == "PATH_MISSING":
        return (f"경로 없음: {p} (오타 확인. 공백·한글이 든 경로는 따옴표로 감쌀 것. "
                f"예: \"D:\\도면\\설비1\")")
    if r == "NOT_DRAWING_FILE":
        return f"도면 파일이 아님(확장자 .dwg·.dxf만 읽음): {p}"
    if r == "DRAWINGS_IN_SUBFOLDERS":
        subs = scan.get("subfolders") or []
        more = " 외" if len(subs) >= 20 else ""
        return (f"이 폴더 바로 아래에는 도면이 없고 하위 폴더에 있음: {', '.join(subs[:5])}"
                f"{' 등 ' + str(len(subs)) + '개' if len(subs) > 5 else ''}{more}. "
                f"설비 1대 = 도면이 바로 든 폴더 1개이므로 그 폴더를 지정하거나, 여러 대면 batch로 상위 폴더를 지정")
    extra = f" (다른 파일 {scan.get('other', 0)}개)" if scan.get("other") else ""
    return f"도면 없음: {p} 에 .dwg·.dxf 파일이 없음{extra}"


def prepare_drawings(src: Path, work: Path, dcfg: dict) -> Tuple[Path, Optional[ConvertReport]]:
    """DWG가 있으면 work/dxf에 DXF로 변환하고(같은 이름 DXF가 이미 있으면 그것을 씀) 그 폴더를 돌려준다.

    DWG가 없으면 원래 폴더를 그대로 돌려준다(복사하지 않음). 변환 결과는 work/dxf/convert.json에 남긴다.
    """
    dxfs, dwgs = drawing_files(src)
    if not dwgs:
        return Path(src), None
    have = {p.stem.lower() for p in dxfs}
    out = Path(work) / "dxf"
    out.mkdir(parents=True, exist_ok=True)
    for p in dxfs:
        shutil.copy2(p, out / p.name)
    rep = ConvertReport(str(dcfg.get("converter", "none")))
    for p in dwgs:
        if p.stem.lower() in have:
            continue
        dst = out / f"{p.stem}.dxf"
        if dst.exists() and dst.stat().st_size > 0 and dst.stat().st_mtime >= p.stat().st_mtime:
            rep.items.append(ConvertItem(p.name, dst.name, "DWG_OK", cached=True))   # 화면이 여러 번 불러도 다시 변환하지 않음
            continue
        rep.items.append(convert_file(p, dst, dcfg))
    (out / "convert.json").write_text(json.dumps(rep.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    return out, rep


def convert_folder(src: Path, out: Path, dcfg: dict) -> ConvertReport:
    """CLI `dwg`: 폴더(또는 파일)의 DWG를 out에 DXF로. DXF는 건드리지 않는다."""
    _, dwgs = drawing_files(src)
    rep = ConvertReport(str(dcfg.get("converter", "none")))
    for p in dwgs:
        rep.items.append(convert_file(p, Path(out) / f"{p.stem}.dxf", dcfg))
    return rep
