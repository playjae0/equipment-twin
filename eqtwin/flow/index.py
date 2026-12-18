"""S0 입력 정리: DrawingIR → 번호 체계(영역 R, 닫힌 윤곽 L, 원 C, 치수 D)와 뷰 좌표.

뷰 좌표(mm) = (도면 좌표 − 영역 원점) × 축척. 영역 원점 = 그 영역 외곽선·숨은선의 경계 상자 최소 모서리.
3각법에서 뷰 실루엣의 최소 모서리 = 모델 경계 상자의 최소 모서리를 그 뷰에 투영한 점이므로,
모델 원점을 경계 상자 최소 모서리로 두면 뷰 좌표가 곧 모델 좌표의 두 축이 된다(geom/parts.py VIEWS와 같음).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from shapely.geometry import LineString, MultiPolygon, Polygon, box as sbox
from shapely.ops import polygonize, unary_union

from ..ir.drawing_ir import DrawingIR, Entity
from ..verify.compare import _entity_lines

HIDDEN_LT = re.compile(r"HIDDEN|DASHED|DASH(?!DOT)|DOT(?!.*DASH)|隠|숨은", re.I)
CENTER_LT = re.compile(r"CENTER|CENTRE|DASHDOT|CHAIN|PHANTOM|DIVIDE|중심", re.I)
NOTE_LAYER = re.compile(r"TEXT|TITLE|FRAME|BORDER|NOTE|DIM|도곽|표제", re.I)


def entity_role(e: Entity, layer_lt: Dict[str, str]) -> str:
    """outline | hidden | center"""
    lt = (e.linetype or "")
    if not lt or lt.upper() in ("BYLAYER", "BYBLOCK"):
        lt = layer_lt.get(e.layer, "") or ""
    name = f"{lt} {e.layer}"
    if CENTER_LT.search(name):
        return "center"
    if HIDDEN_LT.search(name):
        return "hidden"
    return "outline"


@dataclass
class Region:
    id: str
    box: Tuple[float, float, float, float]          # 도면 좌표 경계 상자(외곽선·숨은선)
    entity_ids: List[str]
    kind: str = "view"                               # view | frame | other
    view: Optional[str] = None                       # front | top | side_right | None
    source: str = "rule"
    origin: Tuple[float, float] = (0.0, 0.0)

    def json(self):
        return {"id": self.id, "box": [round(v, 3) for v in self.box], "kind": self.kind, "view": self.view,
                "source": self.source, "n_entities": len(self.entity_ids)}


@dataclass
class Loop:
    id: str
    region: str
    poly: Polygon                                    # 뷰 좌표(mm)
    is_circle: bool = False

    def json(self):
        x0, y0, x1, y1 = self.poly.bounds
        return {"id": self.id, "region": self.region, "size": [round(x1 - x0, 3), round(y1 - y0, 3)],
                "area": round(self.poly.area, 2), "n_vertices": len(self.poly.exterior.coords) - 1,
                "circle": self.is_circle}


@dataclass
class Circle:
    id: str
    region: str
    center: Tuple[float, float]                      # 뷰 좌표(mm)
    r: float
    role: str
    eid: str

    def json(self):
        return {"id": self.id, "region": self.region, "d": round(2 * self.r, 3), "role": self.role,
                "center": [round(self.center[0], 3), round(self.center[1], 3)]}


@dataclass
class Dim:
    id: str
    region: Optional[str]
    kind: str                                        # horizontal | vertical | aligned | diameter | radius | angular | other
    value: Optional[float]
    p1: Optional[Tuple[float, float]] = None         # 뷰 좌표(mm), 측정 대상 점
    p2: Optional[Tuple[float, float]] = None
    circle: Optional[str] = None                     # 지름·반지름 치수의 대상 원 C
    text: Optional[str] = None
    geom: Optional[float] = None                     # 도면 기하에서 잰 값(mm, 축척 반영)

    def json(self):
        d = {"id": self.id, "region": self.region, "kind": self.kind,
             "value": None if self.value is None else round(self.value, 3)}
        if self.circle:
            d["circle"] = self.circle
        return d


@dataclass
class Index:
    sheet: str
    scale: float
    regions: List[Region] = field(default_factory=list)
    loops: List[Loop] = field(default_factory=list)
    circles: List[Circle] = field(default_factory=list)
    dims: List[Dim] = field(default_factory=list)
    lines: Dict[str, Dict[str, List[LineString]]] = field(default_factory=dict)   # region → role → 뷰 좌표 선
    warnings: List[str] = field(default_factory=list)

    # 찾기 ---------------------------------------------------------------
    def region(self, rid: str) -> Region:
        for r in self.regions:
            if r.id == rid:
                return r
        raise KeyError(rid)

    def view_region(self, view: str) -> Optional[Region]:
        for r in self.regions:
            if r.kind == "view" and r.view == view:
                return r
        return None

    def views(self) -> Dict[str, Region]:
        return {r.view: r for r in self.regions if r.kind == "view" and r.view}

    def get(self, ref: str):
        for coll in (self.loops, self.circles, self.dims, self.regions):
            for o in coll:
                if o.id == ref:
                    return o
        raise KeyError(ref)

    def view_of(self, ref: str) -> Optional[str]:
        o = self.get(ref)
        rid = o.id if isinstance(o, Region) else o.region
        return self.region(rid).view if rid else None

    def view_size(self, view: str) -> Tuple[float, float]:
        r = self.view_region(view)
        x0, y0, x1, y1 = r.box
        return ((x1 - x0) * self.scale, (y1 - y0) * self.scale)

    def json(self):
        return {"sheet": self.sheet, "scale": self.scale,
                "regions": [r.json() for r in self.regions],
                "loops": [l.json() for l in self.loops],
                "circles": [c.json() for c in self.circles],
                "dims": [d.json() for d in self.dims],
                "warnings": self.warnings}


# 만들기 -----------------------------------------------------------------
def _scale(ir: DrawingIR) -> float:
    r = [d.measurement / d.geom_measurement for d in ir.dimensions
         if d.measurement and d.geom_measurement and d.geom_measurement > 1e-9 and d.dimtype in ("linear", "aligned")]
    if not r:
        return 1.0
    s = float(np.median(r))
    return 1.0 if abs(s - 1.0) < 1e-3 else s


def _components(geoms: Dict[str, object], eps: float) -> List[List[str]]:
    ids = list(geoms)
    if not ids:
        return []
    blobs = unary_union([geoms[i].buffer(eps) for i in ids])
    parts = list(blobs.geoms) if hasattr(blobs, "geoms") else [blobs]
    comp: Dict[int, List[str]] = {}
    for i in ids:
        g = geoms[i]
        for k, p in enumerate(parts):
            if p.intersects(g):
                comp.setdefault(k, []).append(i)
                break
    return list(comp.values())


def _bbox_of(geoms) -> Tuple[float, float, float, float]:
    b = unary_union(geoms).bounds
    return tuple(float(v) for v in b)


def _inside(a, b, tol) -> bool:
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def _overlap(a0, a1, b0, b1) -> float:
    w = min(a1, b1) - max(a0, b0)
    return max(0.0, w) / max(1e-9, min(a1 - a0, b1 - b0))


def label_views(regions: List[Region]) -> None:
    """3각법 배치 규칙: 정면도 위 = 평면도, 오른쪽 = 우측면도."""
    views = [r for r in regions if r.kind == "view"]
    for r in views:
        r.view = None
    if not views:
        return
    if len(views) == 1:
        views[0].view = "front"
        return

    def above(a, b):   # a가 b 위
        return a.box[1] >= b.box[3] - 1e-6 and _overlap(a.box[0], a.box[2], b.box[0], b.box[2]) >= 0.6

    def right(a, b):   # a가 b 오른쪽
        return a.box[0] >= b.box[2] - 1e-6 and _overlap(a.box[1], a.box[3], b.box[1], b.box[3]) >= 0.6

    best, score = None, -1
    for f in views:
        s = sum(1 for o in views if o is not f and (above(o, f) or right(o, f)))
        s -= sum(1 for o in views if o is not f and (above(f, o) or right(f, o))) * 0.5
        if s > score:
            best, score = f, s
    best.view = "front"
    ups = sorted([o for o in views if above(o, best)], key=lambda o: o.box[1])
    rts = sorted([o for o in views if right(o, best)], key=lambda o: o.box[0])
    if ups:
        ups[0].view = "top"
    if rts:
        rts[0].view = "side_right"


def build_index(ir: DrawingIR, sheet: str = "", regions: Optional[List[dict]] = None) -> Index:
    """regions(도면 좌표 상자 목록: box·kind·view, 사람·LLM 확정 영역)가 있으면 묶음 대신 그 상자로 나눈다."""
    layer_lt = {l.name: (l.linetype or "") for l in ir.layers}
    scale = _scale(ir)
    idx = Index(sheet=sheet or (ir.sheet.file or ""), scale=scale)
    geoms: Dict[str, object] = {}
    roles: Dict[str, str] = {}
    ents: Dict[str, Entity] = {}
    for e in ir.entities:
        if e.kind not in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE"):
            continue
        ls = _entity_lines(e)
        if not ls:
            continue
        geoms[e.id] = unary_union(ls)
        roles[e.id] = entity_role(e, layer_lt)
        ents[e.id] = e
    if not geoms:
        idx.warnings.append("NO_GEOMETRY")
        return idx
    allb = _bbox_of(list(geoms.values()))
    diag = math.hypot(allb[2] - allb[0], allb[3] - allb[1])
    eps = max(0.5, 0.004 * diag)
    if regions:
        _given_regions(idx, regions, geoms, roles, eps)
        _fill_region_items(idx, ents, geoms, roles)
        _fill_dims(idx, ir)
        return idx
    comps = _components(geoms, eps)
    boxes = [_bbox_of([geoms[i] for i in c]) for c in comps]
    area_all = (allb[2] - allb[0]) * (allb[3] - allb[1])
    # 도곽: 다른 묶음을 둘 이상 감싸고 전체 면적의 절반 이상
    frame_k = set()
    for k, b in enumerate(boxes):
        n_in = sum(1 for j, o in enumerate(boxes) if j != k and _inside(o, b, eps))
        if n_in >= 2 and (b[2] - b[0]) * (b[3] - b[1]) >= 0.5 * area_all:
            frame_k.add(k)
    # 안에 든 묶음 합치기(도곽 제외)
    alive = [k for k in range(len(comps)) if k not in frame_k]
    alive.sort(key=lambda k: -((boxes[k][2] - boxes[k][0]) * (boxes[k][3] - boxes[k][1])))
    merged: List[Tuple[List[str], Tuple]] = []
    for k in alive:
        for m in merged:
            if _inside(boxes[k], m[1], eps):
                m[0].extend(comps[k])
                break
        else:
            merged.append((list(comps[k]), boxes[k]))
    rid = 0
    for k in sorted(frame_k):
        rid += 1
        idx.regions.append(Region(id=f"R{rid}", box=boxes[k], entity_ids=comps[k], kind="frame"))
    view_regions: List[Region] = []
    for ids, _ in merged:
        shape_ids = [i for i in ids if roles[i] != "center"]
        if not shape_ids:
            continue
        b = _bbox_of([geoms[i] for i in shape_ids])
        view_regions.append(Region(id="", box=b, entity_ids=ids))
    view_regions.sort(key=lambda r: (round(-r.box[1], 3), r.box[0]))
    for r in view_regions:
        rid += 1
        r.id = f"R{rid}"
        r.origin = (r.box[0], r.box[1])
        idx.regions.append(r)
    label_views(idx.regions)
    _fill_region_items(idx, ents, geoms, roles)
    _fill_dims(idx, ir)
    return idx


def _given_regions(idx: Index, regions: List[dict], geoms, roles, eps: float) -> None:
    """주어진 상자에 엔티티를 배정(경계 상자 중심이 든 첫 상자, 작은 상자 먼저). 뷰 영역 상자·원점은 안에 든 형상으로 다시 잰다."""
    order = sorted(range(len(regions)), key=lambda k: _area(regions[k]["box"]))
    owned: Dict[int, List[str]] = {k: [] for k in order}
    outside = 0
    for i, g in geoms.items():
        x0, y0, x1, y1 = g.bounds
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        for k in order:
            b = regions[k]["box"]
            if b[0] - eps <= cx <= b[2] + eps and b[1] - eps <= cy <= b[3] + eps:
                owned[k].append(i)
                break
        else:
            outside += 1
    for n, rg in enumerate(regions, 1):
        ids = owned[n - 1]
        kind = rg.get("kind") or "view"
        kind = kind if kind in ("view", "frame") else "other"
        shape_ids = [i for i in ids if roles[i] != "center"]
        if kind == "view" and not shape_ids:
            idx.warnings.append(f"EMPTY_VIEW_REGION:R{n}")
            kind = "other"
        box = _bbox_of([geoms[i] for i in shape_ids]) if kind == "view" else tuple(float(v) for v in rg["box"])
        r = Region(id=f"R{n}", box=box, entity_ids=ids, kind=kind, view=rg.get("view") if kind == "view" else None,
                   source=rg.get("source", "human"))
        r.origin = (box[0], box[1])
        idx.regions.append(r)
    if outside:
        idx.warnings.append(f"OUTSIDE_REGIONS:{outside}")


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _to_local(r: Region, scale: float, g):
    from shapely import affinity
    g = affinity.translate(g, -r.origin[0], -r.origin[1])
    return affinity.scale(g, scale, scale, origin=(0, 0)) if scale != 1.0 else g


def _fill_region_items(idx: Index, ents, geoms, roles) -> None:
    nl = nc = 0
    for r in idx.regions:
        if r.kind != "view":
            continue
        by_role: Dict[str, List[LineString]] = {"outline": [], "hidden": [], "center": []}
        outline_lines = []
        for i in r.entity_ids:
            g = _to_local(r, idx.scale, geoms[i])
            parts = list(g.geoms) if hasattr(g, "geoms") else [g]
            by_role[roles[i]].extend(parts)
            if roles[i] == "outline":
                outline_lines.extend(parts)
        idx.lines[r.id] = by_role
        for i in r.entity_ids:
            e = ents[i]
            if e.kind == "CIRCLE" and roles[i] != "center":
                cx, cy = e.geom["center"][:2]
                nc += 1
                idx.circles.append(Circle(id=f"C{nc}", region=r.id, role=roles[i], eid=i,
                                          center=((cx - r.origin[0]) * idx.scale, (cy - r.origin[1]) * idx.scale),
                                          r=float(e.geom["radius"]) * idx.scale))
        if outline_lines:
            faces = list(polygonize(unary_union(outline_lines)))
            if faces:
                u = unary_union(faces)
                parts = list(u.geoms) if isinstance(u, MultiPolygon) else [u]
                for p in sorted(parts, key=lambda q: -q.area):
                    if p.area <= 1e-6:
                        continue
                    ext = Polygon(p.exterior)
                    x0, y0, x1, y1 = ext.bounds
                    rr = (x1 - x0 + y1 - y0) / 4
                    circ = abs((x1 - x0) - (y1 - y0)) < 0.02 * max(x1 - x0, 1e-9) and \
                        abs(ext.area / (math.pi * rr * rr) - 1) < 0.02
                    nl += 1
                    idx.loops.append(Loop(id=f"L{nl}", region=r.id, poly=ext, is_circle=circ))


def _near_region(idx: Index, pts) -> Optional[Region]:
    best, bd = None, None
    for r in idx.regions:
        if r.kind != "view":
            continue
        b = sbox(*r.box)
        d = sum(b.distance(_pt(p)) for p in pts)
        if bd is None or d < bd:
            best, bd = r, d
    return best


def _pt(p):
    from shapely.geometry import Point
    return Point(p[0], p[1])


def _fill_dims(idx: Index, ir: DrawingIR) -> None:
    n = 0
    for d in ir.dimensions:
        dp = [tuple(map(float, q[:2])) for q in d.defpoints]
        n += 1
        kind, p1, p2, circ = "other", None, None, None
        if d.dimtype in ("linear", "aligned") and len(dp) >= 3:
            p1, p2 = dp[1], dp[2]
            dx, dy = abs(p2[0] - p1[0]), abs(p2[1] - p1[1])
            g = d.geom_measurement or 0.0
            if abs(dx - g) <= max(1e-3, 1e-3 * g) and dy > 1e-6 and abs(dy - g) > 1e-3:
                kind = "horizontal"
            elif abs(dy - g) <= max(1e-3, 1e-3 * g) and abs(dx - g) > 1e-3:
                kind = "vertical"
            elif dy <= 1e-6:
                kind = "horizontal"
            elif dx <= 1e-6:
                kind = "vertical"
            else:
                kind = "aligned"
            reg = _near_region(idx, [p1, p2])
        elif d.dimtype in ("diameter", "radius") and dp:
            kind = d.dimtype
            reg = _near_region(idx, dp)
            p1 = dp[0]
            p2 = dp[1] if len(dp) > 1 else None
        else:
            kind = d.dimtype if d.dimtype in ("angular",) else "other"
            reg = _near_region(idx, dp) if dp else None
        loc = None
        if reg is not None:
            def L(p):
                return None if p is None else ((p[0] - reg.origin[0]) * idx.scale, (p[1] - reg.origin[1]) * idx.scale)
            p1, p2 = L(p1), L(p2)
            loc = reg.id
        gm = d.geom_measurement * idx.scale if d.geom_measurement else None
        dim = Dim(id=f"D{n}", region=loc, kind=kind, value=d.measurement, p1=p1, p2=p2, text=d.text, geom=gm)
        if kind in ("diameter", "radius") and loc and d.measurement:
            want = d.measurement / (2 if kind == "diameter" else 1)
            cands = [c for c in idx.circles if c.region == loc and abs(c.r - want) <= max(0.05, 0.01 * want)]
            if cands and p1:
                mid = p1 if p2 is None else ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
                cands.sort(key=lambda c: math.hypot(c.center[0] - mid[0], c.center[1] - mid[1]))
            if cands:
                dim.circle = cands[0].id
        idx.dims.append(dim)
