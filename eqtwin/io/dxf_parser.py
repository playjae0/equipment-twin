"""DXF → DrawingIR 파서 (R3).

- 모형 공간 엔티티를 읽고, 블록 삽입은 재귀 전개하여 WCS 좌표로 변환한다.
- 엔티티 id: 모형 공간 = handle, 블록 안 = "<INSERT handle>/<정의 안 handle>" (중첩이면 경로가 길어짐).
- 치수: 종류, 정의점, 측정값(표시값 = 도면 길이 × dimlfac), 문자 재정의.
- 표: 수평·수직 선분이 서로 만나는 격자를 찾고 칸 안의 글자를 행·열로 배치.
- 풍선: 원 + 원 안 짧은 글자 + 원 둘레에서 시작하는 선(또는 LEADER·MULTILEADER).
엔티티 1개 해석이 실패해도 파싱은 계속하고 실패는 `warnings`에 남긴다.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import ezdxf
from ezdxf.math import Matrix44

from eqtwin.ir.drawing_ir import (BlockInsert, Dimension, DrawingIR, Entity, Layer, Leader,
                                  SheetInfo, Table, Text)

PARSER_VERSION = "parser-1.0"
GEOM_KINDS = {"LINE", "ARC", "CIRCLE", "ELLIPSE", "LWPOLYLINE", "POLYLINE", "SPLINE", "HATCH", "POINT", "SOLID"}
SKIP_KINDS = {"ATTDEF", "VIEWPORT", "SEQEND", "VERTEX"}
DIMTYPES = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter", 4: "radius", 5: "angular", 6: "ordinate"}
MAX_BLOCK_DEPTH = 8
ARC_SEG_DEG = 10.0


class ParseResult:
    def __init__(self, ir: DrawingIR, warnings: List[str]):
        self.ir = ir
        self.warnings = warnings


# 기하 도우미 -------------------------------------------------------------------
def _p2(v) -> Tuple[float, float]:
    return (float(v[0]), float(v[1]))


def _bbox(points: Iterable[Tuple[float, float]]) -> Optional[Tuple[float, float, float, float]]:
    pts = list(points)
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _arc_points(c, r, a0, a1) -> List[Tuple[float, float]]:
    if a1 < a0:
        a1 += 360.0
    n = max(2, int(math.ceil((a1 - a0) / ARC_SEG_DEG)) + 1)
    return [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * i / (n - 1))),
             c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * i / (n - 1)))) for i in range(n)]


def _geom_of(e) -> Tuple[Dict, List[Tuple[float, float]]]:
    """엔티티 → (geom dict, bbox 계산용 점)."""
    t = e.dxftype()
    if t == "LINE":
        s, en = _p2(e.dxf.start), _p2(e.dxf.end)
        return {"start": s, "end": en}, [s, en]
    if t == "CIRCLE":
        c, r = _p2(e.dxf.center), float(e.dxf.radius)
        return {"center": c, "radius": r}, [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
    if t == "ARC":
        c, r = _p2(e.dxf.center), float(e.dxf.radius)
        a0, a1 = float(e.dxf.start_angle), float(e.dxf.end_angle)
        return {"center": c, "radius": r, "start_angle": a0, "end_angle": a1}, _arc_points(c, r, a0, a1)
    if t == "LWPOLYLINE":
        pts = [_p2(p) for p in e.vertices_in_wcs()]
        return {"points": pts, "closed": bool(e.closed)}, pts
    if t == "POLYLINE":
        pts = [_p2(v.dxf.location) for v in e.vertices]
        return {"points": pts, "closed": bool(e.is_closed)}, pts
    if t in ("SPLINE", "ELLIPSE"):
        pts = [_p2(p) for p in e.flattening(0.5)]
        return {"points": pts, "closed": False}, pts
    if t == "POINT":
        p = _p2(e.dxf.location)
        return {"location": p}, [p]
    if t == "SOLID":
        pts = [_p2(e.dxf.get(f"vtx{i}")) for i in range(4) if e.dxf.hasattr(f"vtx{i}")]
        return {"points": pts, "closed": True}, pts
    if t == "HATCH":
        pts: List[Tuple[float, float]] = []
        for path in e.paths:
            if hasattr(path, "vertices"):
                pts += [_p2(v) for v in path.vertices]
            else:
                for edge in getattr(path, "edges", []):
                    for attr in ("start", "end", "center"):
                        if hasattr(edge, attr):
                            pts.append(_p2(getattr(edge, attr)))
        return {"points": pts, "closed": True}, pts
    return {}, []


def _segments(ent: Entity) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    g = ent.geom
    if ent.kind == "LINE":
        return [(tuple(g["start"]), tuple(g["end"]))]
    if ent.kind in ("LWPOLYLINE", "POLYLINE") and g.get("points"):
        pts = [tuple(p) for p in g["points"]]
        segs = list(zip(pts, pts[1:]))
        if g.get("closed") and len(pts) > 2:
            segs.append((pts[-1], pts[0]))
        return segs
    return []


# 파서 -------------------------------------------------------------------------
class _Parser:
    def __init__(self, doc, path: Path):
        self.doc = doc
        self.path = path
        self.warnings: List[str] = []
        self.entities: List[Entity] = []
        self.inserts: List[BlockInsert] = []
        self.dims: List[Dimension] = []
        self.texts: List[Text] = []
        self.leaders_raw: List[Leader] = []

    def warn(self, eid: str, msg: str):
        self.warnings.append(f"{eid}: {msg}")

    def dimlfac(self, d) -> float:
        try:
            ov = d.override()
            v = ov.get("dimlfac", None)
            if v is None:
                v = self.doc.dimstyles.get(d.dxf.dimstyle).dxf.get("dimlfac", 1.0)
            return float(v or 1.0)
        except Exception:  # noqa: BLE001
            return 1.0

    def add_entity(self, e, eid: str, path: List[str]):
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        if t in GEOM_KINDS:
            geom, pts = _geom_of(e)
            lt = e.dxf.get("linetype", None)
            self.entities.append(Entity(id=eid, kind=t, layer=layer, linetype=lt, color=e.dxf.get("color", None),
                                        geom=geom, bbox=_bbox(pts), block_path=list(path)))
        elif t in ("TEXT", "ATTRIB"):
            p = e.get_placement()[1]
            s = e.dxf.get("text", "")
            self.texts.append(Text(id=eid, text=s, insert=_p2(p), height=float(e.dxf.get("height", 0.0)),
                                   rotation=float(e.dxf.get("rotation", 0.0)), layer=layer, block_path=list(path)))
        elif t == "MTEXT":
            self.texts.append(Text(id=eid, text=e.plain_text(), insert=_p2(e.dxf.insert),
                                   height=float(e.dxf.get("char_height", 0.0)),
                                   rotation=float(e.get_rotation()), layer=layer, block_path=list(path)))
        elif t == "DIMENSION":
            self.add_dim(e, eid, path, layer)
        elif t == "INSERT":
            self.add_insert(e, eid, path)
        elif t == "LEADER":
            v = [_p2(p) for p in e.vertices]
            if v:
                self.leaders_raw.append(Leader(id=eid, tip=v[0], balloon_center=v[-1], layer=layer))
        elif t == "MULTILEADER":
            self.add_mleader(e, eid, layer)
        elif t == "ACAD_TABLE":
            self.add_acad_table(e, eid, path, layer)
        elif t in SKIP_KINDS:
            return
        else:
            self.entities.append(Entity(id=eid, kind="OTHER", layer=layer, geom={"dxftype": t},
                                        block_path=list(path)))

    def add_dim(self, d, eid, path, layer):
        dt = DIMTYPES.get(int(d.dxf.get("dimtype", 0)) & 7, "other")
        pts = []
        for a in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "defpoint5"):
            if d.dxf.hasattr(a):
                pts.append(_p2(d.dxf.get(a)))
        raw = None
        try:
            raw = float(d.get_measurement()) if dt != "angular" else float(d.get_measurement())
        except Exception as ex:  # noqa: BLE001
            self.warn(eid, f"치수 측정 실패 {ex}")
        txt = d.dxf.get("text", "") or None
        meas = raw * self.dimlfac(d) if (raw is not None and dt not in ("angular",)) else raw
        if txt and txt not in ("<>", " "):
            try:
                meas = float(txt.replace("<>", "").strip().lstrip("%%c").lstrip("Ø").strip())
            except ValueError:
                pass
        self.dims.append(Dimension(id=eid, dimtype=dt, defpoints=pts, measurement=meas, geom_measurement=raw,
                                   text=txt, layer=layer, block_path=list(path)))

    def add_insert(self, ins, eid: str, path: List[str]):
        name = ins.dxf.name
        attribs = {}
        for a in ins.attribs:
            attribs[a.dxf.tag] = a.dxf.text
        sx, sy = float(ins.dxf.get("xscale", 1.0)), float(ins.dxf.get("yscale", 1.0))
        self.inserts.append(BlockInsert(id=eid, name=name, insert=_p2(ins.dxf.insert),
                                        rotation=float(ins.dxf.get("rotation", 0.0)), scale=(sx, sy),
                                        layer=ins.dxf.get("layer", "0"), parent=path[-1] if path else None,
                                        attribs=attribs))
        for a in ins.attribs:
            self.add_entity(a, f"{eid}/{a.dxf.handle}", path + [eid])
        self.expand_block(name, ins.matrix44(), eid, path)

    def expand_block(self, name: str, mat: Matrix44, eid: str, path: List[str]):
        if len(path) >= MAX_BLOCK_DEPTH:
            self.warn(eid, "블록 중첩 깊이 초과, 전개 중단")
            return
        block = self.doc.blocks.get(name)
        if block is None:
            self.warn(eid, f"블록 정의 없음 {name}")
            return
        for be in block:
            if be.dxftype() in SKIP_KINDS:
                continue
            sub = f"{eid}/{be.dxf.handle}"
            try:
                ce = be.copy()
                ce.transform(mat)
                if be.dxftype() == "INSERT":
                    self.add_insert(ce, sub, path + [eid])
                else:
                    self.add_entity(ce, sub, path + [eid])
            except Exception as ex:  # noqa: BLE001
                self.warn(sub, f"블록 엔티티 변환 실패 {be.dxftype()} {ex}")

    def add_acad_table(self, e, eid, path, layer):
        """ACAD_TABLE은 익명 블록(*T)에 선·글자로 그려져 있다. 삽입 위치로 옮겨 전개하면 표 찾기가 처리한다."""
        name = e.get_block_name()
        loc = e.get_insert_location()
        self.inserts.append(BlockInsert(id=eid, name=name, insert=_p2(loc), layer=layer,
                                        parent=path[-1] if path else None))
        self.expand_block(name, Matrix44.translate(loc[0], loc[1], 0), eid, path)

    def add_mleader(self, e, eid, layer):
        try:
            ctx = e.context
            label = None
            if ctx.mtext is not None:
                label = ctx.mtext.default_content
            elif e.block_attribs:
                label = e.block_attribs[0].text
            tip = None
            center = _p2(ctx.mtext.insert) if ctx.mtext is not None else None
            if ctx.block is not None:
                center = _p2(ctx.block.insert)
            for ld in ctx.leaders:
                for ln in ld.lines:
                    if ln.vertices:
                        tip = _p2(ln.vertices[0])
                        break
            self.leaders_raw.append(Leader(id=eid, label=(label or "").strip() or None, tip=tip,
                                           balloon_center=center, layer=layer))
        except Exception as ex:  # noqa: BLE001
            self.warn(eid, f"MULTILEADER 해석 실패 {ex}")

    def run(self) -> DrawingIR:
        for e in self.doc.modelspace():
            try:
                self.add_entity(e, e.dxf.handle, [])
            except Exception as ex:  # noqa: BLE001
                self.warn(e.dxf.handle, f"{e.dxftype()} 해석 실패 {ex}")
        layers = self.layers()
        tables = find_tables(self.entities, self.texts)
        leaders = self.leaders_raw + find_balloons(self.entities, self.texts)
        ext = _bbox([(b[0], b[1]) for b in (x.bbox for x in self.entities) if b] +
                    [(b[2], b[3]) for b in (x.bbox for x in self.entities) if b])
        info = SheetInfo(file=self.path.name, insunits=int(self.doc.header.get("$INSUNITS", 0)),
                         extents=ext, dxf_version=self.doc.dxfversion)
        return DrawingIR(sheet=info, layers=layers, entities=self.entities, blocks=self.inserts,
                         dimensions=self.dims, texts=self.texts, tables=tables, leaders=leaders)

    def layers(self) -> List[Layer]:
        cnt: Dict[str, int] = defaultdict(int)
        for coll in (self.entities, self.texts, self.dims):
            for x in coll:
                cnt[x.layer] += 1
        out = []
        for lay in self.doc.layers:
            n = lay.dxf.name
            out.append(Layer(name=n, color=lay.dxf.get("color", None), linetype=lay.dxf.get("linetype", None),
                             entity_count=cnt.get(n, 0)))
        known = {x.name for x in out}
        out += [Layer(name=n, entity_count=c) for n, c in sorted(cnt.items()) if n not in known]
        return out


# 표 찾기 ----------------------------------------------------------------------
def find_tables(entities: List[Entity], texts: List[Text], tol: float = 1.0,
                min_fill: float = 0.4) -> List[Table]:
    """수평·수직 선분이 만나는 격자 덩어리마다 행·열을 만들고 칸에 글자를 넣는다."""
    hs, vs = [], []
    for ent in entities:
        for a, b in _segments(ent):
            if abs(a[1] - b[1]) <= tol and abs(a[0] - b[0]) > tol:
                hs.append((min(a[0], b[0]), max(a[0], b[0]), (a[1] + b[1]) / 2))
            elif abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) > tol:
                vs.append((min(a[1], b[1]), max(a[1], b[1]), (a[0] + b[0]) / 2))
    if not hs or not vs:
        return []
    parent = list(range(len(hs) + len(vs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    vs_sorted = sorted(range(len(vs)), key=lambda j: vs[j][2])
    vx = [vs[j][2] for j in vs_sorted]
    import bisect
    for i, (x0, x1, y) in enumerate(hs):
        lo = bisect.bisect_left(vx, x0 - tol)
        hi = bisect.bisect_right(vx, x1 + tol)
        for k in range(lo, hi):
            j = vs_sorted[k]
            y0, y1, _ = vs[j]
            if y0 - tol <= y <= y1 + tol:
                a, b = find(i), find(len(hs) + j)
                if a != b:
                    parent[a] = b
    groups: Dict[int, Tuple[list, list]] = defaultdict(lambda: ([], []))
    for i in range(len(hs)):
        groups[find(i)][0].append(hs[i])
    for j in range(len(vs)):
        groups[find(len(hs) + j)][1].append(vs[j])
    tables: List[Table] = []

    def uniq(vals):
        out = []
        for v in sorted(vals):
            if not out or v - out[-1] > tol:
                out.append(v)
        return out

    for g, (gh, gv) in groups.items():
        ys = uniq([h[2] for h in gh])
        xs = uniq([v[2] for v in gv])
        if len(ys) < 3 or len(xs) < 3:
            continue
        bbox = (xs[0], ys[0], xs[-1], ys[-1])
        nrow, ncol = len(ys) - 1, len(xs) - 1
        cells = [["" for _ in range(ncol)] for _ in range(nrow)]
        for t in texts:
            x, y = t.insert
            if not (bbox[0] < x < bbox[2] and bbox[1] < y < bbox[3]):
                continue
            c = bisect.bisect_right(xs, x) - 1
            r = nrow - 1 - (bisect.bisect_right(ys, y) - 1)  # 위에서부터
            if 0 <= r < nrow and 0 <= c < ncol:
                cells[r][c] = (cells[r][c] + " " + t.text).strip()
        filled = sum(1 for row in cells for c in row if c)
        if filled < min_fill * nrow * ncol:
            continue
        tables.append(Table(id=f"T{len(tables) + 1:02d}", bbox=bbox, rows=cells, source="lines_texts"))
    tables.sort(key=lambda t: (-t.bbox[3], t.bbox[0]))
    for k, t in enumerate(tables):
        t.id = f"T{k + 1:02d}"
    return tables


# 풍선 찾기 --------------------------------------------------------------------
def find_balloons(entities: List[Entity], texts: List[Text], max_chars: int = 4) -> List[Leader]:
    """원 안에 짧은 글자가 있고, 원 둘레에서 시작하는 선이 있으면 풍선."""
    circles = [e for e in entities if e.kind == "CIRCLE"]
    lines = [e for e in entities if e.kind == "LINE"]
    out: List[Leader] = []
    for c in circles:
        cx, cy = c.geom["center"]
        r = c.geom["radius"]
        inside = [t for t in texts if len(t.text.strip()) <= max_chars and t.text.strip()
                  and math.hypot(t.insert[0] - cx, t.insert[1] - cy) <= r * 0.8]
        if len(inside) != 1:
            continue
        label = inside[0].text.strip()
        tip, best = None, None
        for ln in lines:
            for a, b in ((ln.geom["start"], ln.geom["end"]), (ln.geom["end"], ln.geom["start"])):
                d = math.hypot(a[0] - cx, a[1] - cy)
                if abs(d - r) <= max(1.0, r * 0.15) and math.hypot(b[0] - cx, b[1] - cy) > r * 1.5:
                    if best is None or abs(d - r) < best:
                        best, tip = abs(d - r), tuple(b)
        if tip is None:
            continue
        out.append(Leader(id=c.id, label=label, balloon_center=(cx, cy), tip=tip, layer=c.layer))
    return out


# 진입점 ----------------------------------------------------------------------
def parse_dxf(path) -> ParseResult:
    path = Path(path)
    try:
        doc = ezdxf.readfile(path)
    except Exception:  # noqa: BLE001  손상 파일은 복구 모드로 다시 읽음
        from ezdxf import recover
        doc, _ = recover.readfile(path)
    p = _Parser(doc, path)
    ir = p.run()
    return ParseResult(ir, p.warnings)
