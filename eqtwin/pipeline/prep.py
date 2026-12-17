"""도면 고르기·설비 범위(prep) — 작업대 흐름 ①②③의 계산부. pipeline-1.0 / prep-1

폴더에 다른 설비 도면, 한 장에 설비 여러 대, 메모·개정 표가 섞여 있어도 "이 설비에 쓸 도면과 범위"를 먼저 정하고
통로를 돌린다(계획서 docs/plan/04 P1~P3).

- survey(): 폴더 도면마다 숫자(도형 수·도곽·도번·도곽 밖 비율)를 세고, 처리 가능성(S26)을 판정하고,
  도번 앞부분으로 묶음을 제안한다. 숫자 = 파서, 문장 = 규칙/LLM, 최종 = 사람.
- prep.json: 사람이 확정한(또는 제안을 그대로 받은) 선택. CLI `pipeline --prep`과 작업대가 같은 파일을 쓴다.

prep.json 형식(버전 1)::

    {"version": 1, "group": "M1-0000",
     "sheets": [{"file": "M1-0000-001.dxf", "crop": [x0, y0, x1, y1] | null, "name": null}]}

- sheets에 없는 파일은 쓰지 않는다. crop이 있으면 그 상자 안 도형만 남긴다(도형 상자 중심 기준).
- 같은 파일에서 범위를 둘 이상 고르면 name으로 구별한다(없으면 "<파일 이름>_f<번호>").
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ..ir.drawing_ir import DrawingIR
from ..sites.rules.sheet_rules import TITLE_KEYS

PREP_FILE = "prep.json"
PREP_VERSION = 1
GEOM = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "SPLINE", "ELLIPSE"}
BBox = Tuple[float, float, float, float]


class PrepError(ValueError):
    pass


@dataclass
class SheetSource:
    """통로 입력 1장: 파일 + (선택) 범위 상자 + (선택) 이름."""
    path: Path
    crop: Optional[BBox] = None
    name: Optional[str] = None

    @property
    def stem(self) -> str:
        return self.name or Path(self.path).stem


# ---- 기하 도우미 --------------------------------------------------------------------------
def _center(b: Sequence[float]) -> Tuple[float, float]:
    return (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0


def _in(p: Sequence[float], b: Sequence[float], tol: float = 1e-6) -> bool:
    return b[0] - tol <= p[0] <= b[2] + tol and b[1] - tol <= p[1] <= b[3] + tol


def _area(b: Sequence[float]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _contains(outer: Sequence[float], inner: Sequence[float], tol: float = 1.0) -> bool:
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1]
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = _area(a) + _area(b) - inter
    return inter / u if u > 0 else 0.0


def ir_extents(ir: DrawingIR) -> Optional[BBox]:
    bbs = [e.bbox for e in ir.entities if e.bbox] + [(t.insert[0], t.insert[1], t.insert[0], t.insert[1])
                                                      for t in ir.texts]
    if not bbs:
        return None
    return (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))


def _rect_of_poly(e) -> Optional[BBox]:
    pts = e.geom.get("points") or []
    if e.kind not in ("LWPOLYLINE", "POLYLINE") or len(pts) < 4:
        return None
    if not (e.geom.get("closed") or (len(pts) >= 5 and tuple(pts[0][:2]) == tuple(pts[-1][:2]))):
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    b = (min(xs), min(ys), max(xs), max(ys))
    tol = 1e-3 * max(b[2] - b[0], b[3] - b[1], 1.0)
    if all((abs(p[0] - b[0]) < tol or abs(p[0] - b[2]) < tol) and (abs(p[1] - b[1]) < tol or abs(p[1] - b[3]) < tol)
           for p in pts):
        return b
    return None


def _rects_from_lines(ir: DrawingIR, min_len: float) -> List[BBox]:
    """긴 수평·수직선 4개(또는 이어진 조각)로 닫힌 사각형. 도곽을 선으로 그린 도면용."""
    hs: List[Tuple[float, float, float]] = []   # y, x0, x1
    vs: List[Tuple[float, float, float]] = []   # x, y0, y1
    for e in ir.entities:
        if e.kind != "LINE" or e.block_path:
            continue
        (x0, y0), (x1, y1) = e.geom.get("start", (0, 0))[:2], e.geom.get("end", (0, 0))[:2]
        if abs(y0 - y1) < 1e-6 and abs(x1 - x0) >= min_len:
            hs.append((y0, min(x0, x1), max(x0, x1)))
        elif abs(x0 - x1) < 1e-6 and abs(y1 - y0) >= min_len:
            vs.append((x0, min(y0, y1), max(y0, y1)))
    out: List[BBox] = []
    tol = 1e-3 * min_len
    for i, (yb, bx0, bx1) in enumerate(hs):
        for yt, tx0, tx1 in hs:
            if yt <= yb + min_len * 0.5 or abs(tx0 - bx0) > tol or abs(tx1 - bx1) > tol:
                continue
            left = any(abs(x - bx0) < tol and y0 <= yb + tol and y1 >= yt - tol for x, y0, y1 in vs)
            right = any(abs(x - bx1) < tol and y0 <= yb + tol and y1 >= yt - tol for x, y0, y1 in vs)
            if left and right:
                out.append((bx0, yb, bx1, yt))
    return out


def find_frames(ir: DrawingIR, min_frac: float = 0.03) -> List[BBox]:
    """도곽(바깥 큰 사각형) 목록. 다른 사각형 안에 든 것(표·부품 외형)은 뺀다. 왼쪽 → 오른쪽, 위 → 아래 순."""
    ext = ir_extents(ir)
    if ext is None:
        return []
    total = _area(ext)
    size = max(ext[2] - ext[0], ext[3] - ext[1], 1.0)
    cands = [b for b in (_rect_of_poly(e) for e in ir.entities if not e.block_path) if b]
    cands += _rects_from_lines(ir, min_len=0.15 * size)
    cands = [b for b in cands if total > 0 and _area(b) >= min_frac * total]
    # 같은 사각형 중복 제거
    uniq: List[BBox] = []
    for b in sorted(cands, key=_area, reverse=True):
        if not any(iou(b, u) > 0.98 for u in uniq):
            uniq.append(b)
    outer = [b for b in uniq if not any(o is not b and _contains(o, b) and _area(o) > _area(b) for o in uniq)]
    # 안에 도형이 거의 없는 사각형(빈 상자)은 도곽이 아니다
    cent = [_center(e.bbox) for e in ir.entities if e.bbox and e.kind in GEOM]
    outer = [b for b in outer if sum(1 for c in cent if _in(c, b)) >= 10]
    return sorted(outer, key=lambda b: (round(-b[3] / size, 1), b[0]))


# ---- 범위 적용 ------------------------------------------------------------------------------
def crop_ir(ir: DrawingIR, box: Sequence[float]) -> DrawingIR:
    """상자 안 도형만 남긴 DrawingIR(새 객체). 기준 = 도형 상자 중심(글자는 삽입점, 치수는 정의점 중심)."""
    b = tuple(float(v) for v in box)
    ents = [e for e in ir.entities if (e.bbox is None and not e.geom) or (e.bbox and _in(_center(e.bbox), b))]
    keep = {e.id for e in ents}

    def dim_ok(d) -> bool:
        if not d.defpoints:
            return False
        xs = [p[0] for p in d.defpoints]
        ys = [p[1] for p in d.defpoints]
        return _in(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), b)

    texts = [t for t in ir.texts if _in(t.insert, b)]
    dims = [d for d in ir.dimensions if dim_ok(d)]
    blocks = [k for k in ir.blocks if _in(k.insert, b)]
    tables = [t for t in ir.tables if _in(_center(t.bbox), b)]
    leaders = [l for l in ir.leaders if _in(l.tip or l.balloon_center or (b[2] + 1, 0), b)]
    counts: Dict[str, int] = {}
    for e in ents:
        counts[e.layer] = counts.get(e.layer, 0) + 1
    layers = [l.model_copy(update={"entity_count": counts.get(l.name, 0)}) for l in ir.layers]
    out = ir.model_copy(update={"entities": ents, "texts": texts, "dimensions": dims, "blocks": blocks,
                                "tables": tables, "leaders": leaders, "layers": layers}, deep=False)
    ext = ir_extents(out)
    out.sheet = ir.sheet.model_copy(update={"extents": ext})
    del keep
    return out


# ---- 표제란·도번 ---------------------------------------------------------------------------
_DWG_RX = dict(TITLE_KEYS)["drawing_no"]
_TITLE_RX = dict(TITLE_KEYS)["title"]


def frame_title(ir: DrawingIR, box: Optional[Sequence[float]] = None) -> Dict[str, Optional[str]]:
    """상자(없으면 전체) 안 표에서 도번·제목. 표가 없으면 'DWG NO' 글자 오른쪽 글자를 쓴다."""
    out: Dict[str, Optional[str]] = {"drawing_no": None, "title": None}
    for t in ir.tables:
        if box is not None and not _in(_center(t.bbox), box):
            continue
        for r in t.rows:
            if len(r) < 2:
                continue
            k = (r[0] or "").strip().upper()
            if out["drawing_no"] is None and _DWG_RX.search(k):
                out["drawing_no"] = (r[1] or "").strip() or None
            elif out["title"] is None and _TITLE_RX.search(k):
                out["title"] = (r[1] or "").strip() or None
    if out["drawing_no"] is None:
        texts = [t for t in ir.texts if box is None or _in(t.insert, box)]
        for t in texts:
            if _DWG_RX.search(t.text.strip().upper()):
                right = [u for u in texts if u is not t and abs(u.insert[1] - t.insert[1]) <= max(t.height, 1.0)
                         and u.insert[0] > t.insert[0]]
                if right:
                    out["drawing_no"] = min(right, key=lambda u: u.insert[0]).text.strip() or None
                    break
    return out


def group_key(drawing_no: Optional[str], pattern: Optional[str] = None) -> Optional[str]:
    """도번 → 묶음 키. 기본: 마지막 '-'/'_' 앞부분(M1-0000-001 → M1-0000). 설정 prep.group_regex(첫 괄호)로 바꿀 수 있다."""
    if not drawing_no:
        return None
    s = drawing_no.strip()
    if pattern:
        m = re.search(pattern, s)
        return (m.group(1) if m.groups() else m.group(0)) if m else None
    m = re.match(r"^(.*?)[-_][^-_]+$", s)
    return m.group(1) if m else s


# ---- 도면 숫자(S26 입력) ------------------------------------------------------------------
def sheet_stats(ir: DrawingIR, frames: Optional[List[BBox]] = None) -> dict:
    """처리 가능성 판정에 쓰는 숫자. 도면 내용(글자·좌표)은 도곽 상자 말고는 담지 않는다."""
    frames = find_frames(ir) if frames is None else frames
    geo = [e for e in ir.entities if e.kind in GEOM and e.bbox]
    cent = [_center(e.bbox) for e in geo]
    inside = [any(_in(c, f) for f in frames) for c in cent]
    per = []
    for f in frames:
        n = sum(1 for c in cent if _in(c, f))
        t = frame_title(ir, f)
        per.append({"bbox": [round(v, 3) for v in f], "geom_entities": n,
                    "texts": sum(1 for x in ir.texts if _in(x.insert, f)),
                    "dimensions": sum(1 for d in ir.dimensions if d.defpoints and _in(d.defpoints[0], f)),
                    "drawing_no": t["drawing_no"], "title": t["title"]})
    n_geo = len(geo)
    out_geo = sum(1 for x in inside if not x) if frames else 0
    out_txt = sum(1 for t in ir.texts if frames and not any(_in(t.insert, f) for f in frames))
    ext = ir_extents(ir)
    return {
        "entities": len(ir.entities), "geom_entities": n_geo, "texts": len(ir.texts),
        "dimensions": len(ir.dimensions), "tables": len(ir.tables), "leaders": len(ir.leaders),
        "frames": per, "n_frames": len(frames),
        "outside_geom": out_geo, "outside_texts": out_txt,
        "outside_ratio": round((out_geo + out_txt) / max(1, n_geo + len(ir.texts)), 4),
        "extents": [round(v, 3) for v in ext] if ext else None,
        "text_ratio": round(len(ir.texts) / max(1, n_geo + len(ir.texts)), 4),
    }


# ---- prep.json --------------------------------------------------------------------------
def load_prep(path: Path) -> dict:
    p = Path(path)
    if not p.exists():
        raise PrepError(f"prep 파일 없음: {p}")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise PrepError(f"prep 파일 JSON 오류: {p}: {e}") from e
    return check_prep(d)


def check_prep(d: dict) -> dict:
    if not isinstance(d, dict) or not isinstance(d.get("sheets"), list):
        raise PrepError("prep 형식: {\"version\": 1, \"sheets\": [{\"file\": …, \"crop\": … }]} 이어야 함")
    names = set()
    for i, s in enumerate(d["sheets"]):
        if not isinstance(s, dict) or not isinstance(s.get("file"), str) or not s["file"]:
            raise PrepError(f"prep sheets[{i}]: file(문자열) 필요")
        if Path(s["file"]).name != s["file"]:
            raise PrepError(f"prep sheets[{i}]: file은 폴더 안 파일 이름만(경로 금지): {s['file']}")
        c = s.get("crop")
        if c is not None:
            if not (isinstance(c, (list, tuple)) and len(c) == 4 and all(isinstance(v, (int, float)) for v in c)):
                raise PrepError(f"prep sheets[{i}]: crop은 [x0, y0, x1, y1] 숫자 4개")
            if not (c[2] > c[0] and c[3] > c[1]):
                raise PrepError(f"prep sheets[{i}]: crop 상자 크기가 0 이하")
    srcs = sources_from_prep(Path("."), d, check_files=False)
    for s in srcs:
        if s.stem in names:
            raise PrepError(f"prep: 같은 이름의 도면이 둘: {s.stem} (name으로 구별)")
        names.add(s.stem)
    return d


def sources_from_prep(folder: Path, prep: dict, check_files: bool = True) -> List[SheetSource]:
    """prep → 통로 입력. 파일은 folder(DXF 폴더) 안 이름으로 찾는다(DWG면 같은 이름의 .dxf)."""
    seen: Dict[str, int] = {}
    for s in prep["sheets"]:
        seen[s["file"]] = seen.get(s["file"], 0) + 1
    idx: Dict[str, int] = {}
    out: List[SheetSource] = []
    for s in prep["sheets"]:
        f = s["file"]
        p = Path(folder) / f
        if p.suffix.lower() == ".dwg":
            p = p.with_suffix(".dxf")
        if check_files and not p.exists():
            raise PrepError(f"prep에 적힌 도면이 폴더에 없음: {f}")
        idx[f] = idx.get(f, 0) + 1
        name = s.get("name") or (f"{Path(f).stem}_f{idx[f]}" if seen[f] > 1 else None)
        crop = tuple(float(v) for v in s["crop"]) if s.get("crop") else None
        out.append(SheetSource(p, crop, name))
    return out


def prep_from_survey(sv: dict) -> dict:
    """조사 결과의 제안(선택·범위)을 prep.json으로."""
    sheets = []
    for f in sv["files"]:
        if not f.get("selected"):
            continue
        crops = f.get("crops") or [None]
        for c in crops:
            sheets.append({"file": f["file"], "crop": c, "name": None})
    return {"version": PREP_VERSION, "group": sv.get("proposed_group"), "sheets": sheets}


def save_prep(path: Path, prep: dict) -> Path:
    check_prep(prep)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def iter_drawings(folder: Path) -> Iterable[Path]:
    return sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() == ".dxf")
