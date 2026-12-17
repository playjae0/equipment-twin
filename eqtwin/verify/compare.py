"""3D 조립 → 도면 뷰 투영 → 도면과 유닛별 대조.

입력
- Assembly (eqtwin.geom.build): 명세에서 만든 인스턴스 트리
- DrawingIR: 파서 출력
- SheetInput: 그 도면의 판단 자리 결과 묶음 (S02 뷰, S04 축척, S05 선 역할, S07 유닛 경계, S17 원점·축)

지표 (뷰마다, 유닛 키마다)
- iou: 도면 실루엣과 투영 실루엣의 면적 IoU
- dc_mm: 두 실루엣 중심 거리 (설비 mm)
- dsize_mm: 경계 상자 가로·세로 차이 중 큰 값 (설비 mm)
- 상태: ok / mismatch / missing(도면에만 있음) / extra(명세에만 있음)
뷰 전체: 유닛 실루엣 합집합끼리의 IoU (view_iou)

정렬
- S17 원점이 있으면 그 값으로 도면 좌표 = 원점 + 설비 좌표 / 축척
- 없으면(조립도) 유닛 경계 상자 모서리 차이의 최빈값(0.5 mm 묶음)으로 평행 이동을 정한다.
  틀린 유닛이 소수이면 맞는 유닛들이 기준이 된다.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from eqtwin.geom.build import Assembly
from eqtwin.ir.drawing_ir import DrawingIR
from eqtwin.sites.io_models import S05Out, S07Out, S17Out, ViewItem

VERIFY_VERSION = "verify-1.1"
IOU_MIN = 0.95
TOL_MM = 2.0
ALIGN_BIN = 0.5
CIRCLE_SEG = 512
# 뷰 종류 → (가로 설비 축, 부호), (세로 설비 축, 부호)
VIEW_AXES = {
    "front": ("X", "Z"), "rear": ("-X", "Z"), "top": ("X", "Y"), "bottom": ("X", "-Y"),
    "side_right": ("Y", "Z"), "side_left": ("-Y", "Z"),
}
SKIP_ROLES = {"center", "dimension", "text", "border", "other", "phantom"}


def _axis(s: str) -> Tuple[int, float]:
    return "XYZ".index(s[-1]), (-1.0 if s.startswith("-") else 1.0)


@dataclass
class SheetInput:
    sheet_no: str
    root_unit: Optional[str]
    views: List[ViewItem]
    view_scales: Dict[str, float]               # S04: 도면 길이 1 당 설비 mm
    units: S07Out
    layer_roles: Optional[S05Out] = None
    origin: Optional[S17Out] = None             # GA 도면만


@dataclass
class UnitResult:
    key: str
    view: str
    status: str
    iou: float = 0.0
    dc_mm: float = 0.0
    dsize_mm: float = 0.0


@dataclass
class ViewResult:
    view: str
    view_iou: float
    offset: Tuple[float, float]
    aligned_by: str
    units: List[UnitResult] = field(default_factory=list)


@dataclass
class SheetResult:
    sheet_no: str
    root_unit: Optional[str]
    views: List[ViewResult] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def flagged(self) -> List[UnitResult]:
        return [u for v in self.views for u in v.units if u.status != "ok"]

    @property
    def min_view_iou(self) -> float:
        return min((v.view_iou for v in self.views), default=0.0)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.flagged and self.min_view_iou >= IOU_MIN

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ok"] = self.ok
        d["min_view_iou"] = self.min_view_iou
        return d


# 투영 ---------------------------------------------------------------------------
def project_mesh(mesh, u_ax: str, v_ax: str) -> Polygon:
    (ui, us), (vi, vs) = _axis(u_ax), _axis(v_ax)
    v = mesh.vertices
    uv = np.column_stack([v[:, ui] * us, v[:, vi] * vs])
    if mesh.is_convex:
        return shapely.MultiPoint(uv).convex_hull
    tri = uv[mesh.faces]
    area = 0.5 * np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1])
                        - (tri[:, 2, 0] - tri[:, 0, 0]) * (tri[:, 1, 1] - tri[:, 0, 1]))
    polys = shapely.polygons(tri[area > 1e-9])
    return shapely.union_all(polys).buffer(0)


# 도면 실루엣 -----------------------------------------------------------------------
def _entity_lines(e) -> List[LineString]:
    g = e.geom
    if e.kind == "LINE":
        return [LineString([g["start"][:2], g["end"][:2]])]
    if e.kind == "CIRCLE":
        c, r = g["center"], g["radius"]
        t = np.linspace(0, 2 * np.pi, CIRCLE_SEG, endpoint=False)
        ring = np.column_stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t)])
        return [LineString(np.vstack([ring, ring[:1]]))]     # 끝점 = 시작점(정확히 닫혀야 polygonize가 면을 만든다)
    if e.kind == "ARC":
        c, r = g["center"], g["radius"]
        a0, a1 = np.radians(g["start_angle"]), np.radians(g["end_angle"])
        if a1 <= a0:
            a1 += 2 * np.pi
        t = np.linspace(a0, a1, max(8, int(CIRCLE_SEG * (a1 - a0) / (2 * np.pi))))
        return [LineString(np.column_stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t)]))]
    pts = g.get("points")
    if pts and len(pts) >= 2:
        p = [tuple(q[:2]) for q in pts]
        if g.get("closed") and p[0] != p[-1]:
            p.append(p[0])
        return [LineString(p)]
    return []


def drawing_silhouette(ir: DrawingIR, ids: List[str], layer_roles: Optional[S05Out]) -> Polygon:
    by_id = ir.entity_index()
    lines: List[LineString] = []
    for eid in ids:
        e = by_id.get(eid)
        if e is None:
            continue
        if layer_roles and layer_roles.layer_roles.get(e.layer) in SKIP_ROLES:
            continue
        lines += _entity_lines(e)
    if not lines:
        return Polygon()
    faces = list(polygonize(unary_union(lines)))
    return unary_union(faces).buffer(0) if faces else Polygon()


def _filled(g):
    """안쪽 고리(구멍)를 채운 외곽. 도면 실루엣은 구멍 원도 면이 되어 채워지므로 비교도 외곽끼리 한다(R15)."""
    if g.is_empty:
        return g
    parts = getattr(g, "geoms", [g])
    return unary_union([Polygon(q.exterior) for q in parts if isinstance(q, Polygon)])


# 대조 ---------------------------------------------------------------------------
def _iou(a: Polygon, b: Polygon) -> float:
    if a.is_empty or b.is_empty:
        return 0.0
    u = a.union(b).area
    return float(a.intersection(b).area / u) if u > 0 else 0.0


def _mode_offset(vals: List[float]) -> float:
    vals = sorted(vals)
    best, best_n = vals[0], 0
    for v in vals:
        n = sum(1 for w in vals if abs(w - v) <= ALIGN_BIN)
        if n > best_n:
            best, best_n = v, n
    grp = [w for w in vals if abs(w - best) <= ALIGN_BIN]
    return float(np.median(grp))


def compare_sheet(asm: Assembly, ir: DrawingIR, si: SheetInput, iou_min: float = IOU_MIN,
                  tol_mm: float = TOL_MM, keep_geom: bool = False) -> SheetResult:
    """keep_geom=True이면 ViewResult.geom = {키: (도면 실루엣, 투영 실루엣)} (도면 좌표). to_dict에는 들어가지 않음."""
    res = SheetResult(si.sheet_no, si.root_unit)
    regions = {u.unit_key: u for u in si.units.units}
    for view in si.views:
        scale = float(si.view_scales.get(view.view_id, 1.0)) or 1.0
        if si.origin and view.view_id in si.origin.axis_map:
            am = si.origin.axis_map[view.view_id]
            u_ax, v_ax = am.u, am.v
        else:
            u_ax, v_ax = VIEW_AXES[view.kind]
        # 투영(설비 mm → 도면 길이)
        proj: Dict[str, Polygon] = {}
        for key in asm.order:
            p = project_mesh(asm.world_mesh(key), u_ax, v_ax)
            proj[key] = _filled(shapely.affinity.scale(p, 1 / scale, 1 / scale, origin=(0, 0)))
        draw: Dict[str, Polygon] = {}
        for key, reg in regions.items():
            ids = reg.view_entities.get(view.view_id)
            if ids:
                draw[key] = drawing_silhouette(ir, ids, si.layer_roles)
        common = [k for k in draw if k in proj and not draw[k].is_empty]
        # 정렬
        if si.origin and view.view_id in si.origin.origin_view:
            off = tuple(float(x) for x in si.origin.origin_view[view.view_id])
            how = "S17"
        elif common:
            du, dv = [], []
            for k in common:
                a, b = draw[k].bounds, proj[k].bounds
                du += [a[0] - b[0], a[2] - b[2]]
                dv += [a[1] - b[1], a[3] - b[3]]
            off, how = (_mode_offset(du), _mode_offset(dv)), "mode"
        else:
            off, how = (0.0, 0.0), "none"
        proj = {k: shapely.affinity.translate(p, off[0], off[1]) for k, p in proj.items()}
        vr = ViewResult(view.view_id, 0.0, off, how)
        for key in sorted(set(draw) | set(proj)):
            d, p = draw.get(key), proj.get(key)
            if d is None or d.is_empty:
                vr.units.append(UnitResult(key, view.view_id, "extra"))
                continue
            if p is None:
                vr.units.append(UnitResult(key, view.view_id, "missing"))
                continue
            iou = _iou(d, p)
            dc = d.centroid.distance(p.centroid) * scale
            a, b = d.bounds, p.bounds
            ds = max(abs((a[2] - a[0]) - (b[2] - b[0])), abs((a[3] - a[1]) - (b[3] - b[1]))) * scale
            st = "ok" if (iou >= iou_min and dc <= tol_mm and ds <= tol_mm) else "mismatch"
            vr.units.append(UnitResult(key, view.view_id, st, round(iou, 6), round(dc, 4), round(ds, 4)))
        dall = unary_union([g for g in draw.values() if not g.is_empty]) if draw else Polygon()
        pall = unary_union(list(proj.values())) if proj else Polygon()
        vr.view_iou = round(_iou(dall, pall), 6)
        if keep_geom:
            vr.geom = {k: (draw.get(k), proj.get(k)) for k in set(draw) | set(proj)}
        res.views.append(vr)
    return res
