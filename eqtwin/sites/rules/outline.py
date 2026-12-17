"""유닛 뷰 윤곽 추출과 형상 후보 (outline-1.0, R15).

코드가 하는 일(계획서 docs/plan/05 4장):
1. 유닛의 뷰별 엔티티(S07) → 보이는 선으로 면을 만들고 합쳐 실루엣 다각형(도면 좌표).
2. 실루엣 안쪽 원 → 구멍 판정: 다른 뷰에 그 원과 같은 자리·폭의 숨은선 쌍이 시선 방향으로 있으면 관통 구멍.
3. 뷰 좌표 → 유닛 국소 mm(실루엣 최소 모서리 = 0, × 축척).
4. 형상 후보(C1 box, cylinder, 뷰별 prism, lathe, hull)를 만들고 각 후보 mesh를 뷰에 투영해 윤곽과 IoU.

규칙(S13)과 LLM은 후보 id만 고른다. 좌표는 여기서 만든 값을 그대로 쓴다.
좌표 규칙: 뷰 (가로, 세로, 시선) = front (X, Z, Y), top (X, Y, Z), side_right (Y, Z, X), 3각법·뒤집기 없음.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import polygonize, unary_union

OUTLINE_VERSION = "outline-1.0"
VIEW_AXES = {"front": ("X", "Z", "Y"), "top": ("X", "Y", "Z"), "side_right": ("Y", "Z", "X")}
LOS_VIEW = {"Z": "top", "Y": "front", "X": "side_right"}
IDX = {"X": 0, "Y": 1, "Z": 2}
CIRCLE_SEG = 128
TOL = 0.5                 # 도면 좌표 일치 허용
RECT_FILL = 0.999         # 실루엣 면적 / 경계 상자 면적 ≥ 이 값이면 사각형
CIRCLE_FILL = 0.995
PICK_MIN = 0.98           # 후보 채택 최소 투영 IoU
PICK_MARGIN = 0.002       # 가장 좋은 후보와 이 차이 안이면 더 단순한 후보
DROP_ROLES = {"center", "dimension", "text", "border", "other", "phantom"}


# 엔티티 → 선 --------------------------------------------------------------------
def _circle_ring(c, r, n=CIRCLE_SEG) -> List[Tuple[float, float]]:
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    pts = list(zip(c[0] + r * np.cos(t), c[1] + r * np.sin(t)))
    return pts + [pts[0]]                 # 끝점을 첫 점과 정확히 같게(면 만들기에서 닫힘 판정)


def _lines(e) -> List[LineString]:
    g = e.geom
    if e.kind == "LINE":
        return [LineString([g["start"][:2], g["end"][:2]])]
    if e.kind == "CIRCLE":
        return [LineString(_circle_ring(g["center"], g["radius"]))]
    if e.kind == "ARC":
        c, r = g["center"], g["radius"]
        a0, a1 = math.radians(g["start_angle"]), math.radians(g["end_angle"])
        if a1 <= a0:
            a1 += 2 * math.pi
        t = np.linspace(a0, a1, max(8, int(CIRCLE_SEG * (a1 - a0) / (2 * math.pi))))
        return [LineString(np.column_stack([c[0] + r * np.cos(t), c[1] + r * np.sin(t)]))]
    pts = g.get("points")
    if pts and len(pts) >= 2:
        p = [tuple(q[:2]) for q in pts]
        if g.get("closed") and p[0] != p[-1]:
            p.append(p[0])
        return [LineString(p)]
    return []


def _role(e, roles: Dict[str, str]) -> str:
    r = roles.get(e.id)
    lt = (e.linetype or "").upper()
    if r in (None, "visible") and ("HIDDEN" in lt or "DASHED" in lt):
        return "hidden"
    return r or "visible"


class ViewLines:
    """한 뷰에서 유닛 엔티티를 역할별로 나눈 것."""

    def __init__(self, ents, roles: Dict[str, str]):
        self.visible: List[LineString] = []
        self.circles: List[Tuple[Tuple[float, float], float]] = []
        self.hidden: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
        for e in ents:
            r = _role(e, roles)
            if r in DROP_ROLES:
                continue
            if r == "hidden":
                if e.kind == "LINE":
                    self.hidden.append((tuple(e.geom["start"][:2]), tuple(e.geom["end"][:2])))
                continue
            self.visible += _lines(e)
            if e.kind == "CIRCLE":
                self.circles.append((tuple(e.geom["center"][:2]), float(e.geom["radius"])))

    def silhouette(self) -> Polygon:
        if not self.visible:
            return Polygon()
        faces = list(polygonize(unary_union(self.visible)))
        if not faces:
            return Polygon()
        s = unary_union(faces).buffer(0)
        if isinstance(s, MultiPolygon):
            s = max(s.geoms, key=lambda p: p.area)
        return Polygon(s.exterior)


# 구멍 판정 ------------------------------------------------------------------------
def _hidden_at(lines, axis_idx: int, coord: float, tol: float) -> bool:
    """axis_idx(0=가로, 1=세로) 방향으로 놓인 숨은선이 다른 좌표 coord에 있는가."""
    o = 1 - axis_idx
    for a, b in lines:
        if abs(a[o] - b[o]) <= 1e-6 and abs(a[axis_idx] - b[axis_idx]) > 1e-6 and abs(a[o] - coord) <= tol:
            return True
    return False


def judge_holes(view: str, sil: Polygon, vl: ViewLines, others: Dict[str, Tuple[ViewLines, Polygon]],
                tol: float = TOL) -> Tuple[List[dict], List[dict]]:
    """(구멍, 특징 원). 구멍 = {c:[u,v], r, evidence}. 도면 좌표."""
    holes, feats = [], []
    if sil.is_empty:
        return holes, feats
    los = VIEW_AXES[view][2]
    ua, va, _ = VIEW_AXES[view]
    bx = sil.bounds
    for (c, r) in vl.circles:
        ring = Point(c).buffer(r, 64)
        if not sil.buffer(-tol).contains(ring.buffer(-2 * tol)) or ring.area >= 0.98 * sil.area:
            continue
        ev = None
        for w, (wl, wsil) in others.items():
            wa = VIEW_AXES[w]
            if los not in wa[:2]:
                continue
            los_i = wa.index(los)               # 숨은선 방향(w 뷰 안)
            other_i = 1 - los_i
            shared = wa[other_i]                 # 두 뷰가 함께 가진 축
            if shared not in (ua, va):
                continue
            # 공유 축 좌표: view에서의 원 중심 → w 뷰 좌표(실루엣 최소 모서리 기준으로 옮김)
            cv = c[0] - bx[0] if shared == ua else c[1] - bx[1]
            wb = wsil.bounds if not wsil.is_empty else None
            if wb is None:
                continue
            base = wb[0] if other_i == 0 else wb[1]
            if _hidden_at(wl.hidden, los_i, base + cv - r, tol) and _hidden_at(wl.hidden, los_i, base + cv + r, tol):
                ev = w
                break
        if ev:
            holes.append({"c": [c[0], c[1]], "r": r, "evidence": f"{ev} 숨은선 쌍"})
        elif not any(w for w in others if los in VIEW_AXES[w][:2]):
            holes.append({"c": [c[0], c[1]], "r": r, "evidence": "확인할 뷰 없음"})
        else:
            feats.append({"c": [c[0], c[1]], "r": r})
    return holes, feats


# 국소 좌표 -------------------------------------------------------------------------
def _local(poly_pts, b, k) -> List[List[float]]:
    return [[round((x - b[0]) * k, 3), round((y - b[1]) * k, 3)] for x, y in poly_pts]


def extract(ir, roles: Dict[str, str], view_entities: Dict[str, List[str]], scales: Dict[str, float]) -> Dict[str, dict]:
    """유닛 뷰별 윤곽(국소 mm). {view: {outer, holes, features, circle, fill, size_uv, bbox_draw}}."""
    idx = ir.entity_index()
    vls: Dict[str, Tuple[ViewLines, Polygon]] = {}
    for v, ids in view_entities.items():
        if v not in VIEW_AXES:
            continue
        ents = [idx[i] for i in ids if i in idx]
        vl = ViewLines(ents, roles)
        vls[v] = (vl, vl.silhouette())
    out = {}
    for v, (vl, sil) in vls.items():
        if sil.is_empty:
            continue
        k = float(scales.get(v, 1.0) or 1.0)
        b = sil.bounds
        holes, feats = judge_holes(v, sil, vl, {w: x for w, x in vls.items() if w != v})
        bb_area = (b[2] - b[0]) * (b[3] - b[1])
        circ = None
        for (c, r) in vl.circles:
            if abs(2 * r - (b[2] - b[0])) <= TOL and abs(2 * r - (b[3] - b[1])) <= TOL \
                    and sil.area >= CIRCLE_FILL * math.pi * r * r * (1 - 2 / CIRCLE_SEG):
                circ = {"c": _local([c], b, k)[0], "r": round(r * k, 3)}
        ext = list(sil.exterior.coords)[:-1]
        out[v] = {"outer": _local(ext, b, k),
                  "holes": [{"c": _local([h["c"]], b, k)[0], "r": round(h["r"] * k, 3), "evidence": h["evidence"]}
                            for h in holes],
                  "features": [{"c": _local([f["c"]], b, k)[0], "r": round(f["r"] * k, 3)} for f in feats],
                  "circle": circ,
                  "fill": round(sil.area / bb_area, 5) if bb_area > 0 else 0.0,
                  "size_uv": [round((b[2] - b[0]) * k, 3), round((b[3] - b[1]) * k, 3)],
                  "bbox_draw": [b[0], b[1], b[2], b[3]]}
    return out


def view_kind(o: dict) -> str:
    if o.get("circle") and not o["holes"]:
        return "circle"
    if o["fill"] >= RECT_FILL and not o["holes"]:
        return "rect"
    return "profile"


# 후보 ---------------------------------------------------------------------------
def _sizes(outl: Dict[str, dict]) -> Dict[str, float]:
    ext: Dict[str, float] = {}
    for v, o in outl.items():
        ua, va, _ = VIEW_AXES[v]
        ext.setdefault(ua, o["size_uv"][0])
        ext.setdefault(va, o["size_uv"][1])
    return ext


def _poly_param(o: dict) -> dict:
    d = {"outer": o["outer"]}
    hs = [_hole_ring(h) for h in o["holes"]]
    if hs:
        d["holes"] = hs
    return d


def _hole_ring(h: dict, n: int = 64) -> List[List[float]]:
    (cx, cy), r = h["c"], h["r"]
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return [[round(cx + r * math.cos(a), 3), round(cy + r * math.sin(a), 3)] for a in t]


def _lathe_profile(o: dict, along_u: bool, center: float) -> Optional[List[List[float]]]:
    """축에 나란한 뷰 윤곽 → 계단 단면 [[t, r], ...] (t = 축 방향 국소 mm)."""
    poly = Polygon(o["outer"])
    xs = sorted({round(p[0 if along_u else 1], 3) for p in o["outer"]})
    if len(xs) < 2:
        return None
    prof: List[List[float]] = []
    lo_c, hi_c = -1e6, 1e6
    for a, b in zip(xs[:-1], xs[1:]):
        if b - a <= 1e-6:
            continue
        m = (a + b) / 2
        ln = LineString([(m, lo_c), (m, hi_c)]) if along_u else LineString([(lo_c, m), (hi_c, m)])
        seg = poly.intersection(ln)
        if seg.is_empty:
            return None
        bx = seg.bounds
        lo, hi = (bx[1], bx[3]) if along_u else (bx[0], bx[2])
        r = round(max(abs(hi - center), abs(center - lo)), 3)
        if r <= 0:
            return None
        if prof and abs(prof[-1][1] - r) <= 1e-6:
            prof[-1][0] = b
            continue
        prof += [[a, r], [b, r]]
    return prof or None


def candidates(outl: Dict[str, dict]) -> List[dict]:
    """간단한 것부터: box, cylinder, prism(뷰별), lathe, hull. {id, kind, shape, note}."""
    ext = _sizes(outl)
    if not all(a in ext for a in "XYZ"):
        return []
    size = [ext["X"], ext["Y"], ext["Z"]]
    kinds = {v: view_kind(o) for v, o in outl.items()}
    out: List[dict] = [{"kind": "box", "shape": {"kind": "box", "params": {"size": size}}, "note": "경계 상자"}]
    for v, o in outl.items():
        if not o.get("circle"):
            continue
        axis = VIEW_AXES[v][2]
        r, h = o["circle"]["r"], ext[axis]
        out.append({"kind": "cylinder", "shape": {"kind": "cylinder", "params": {"radius": r, "height": h,
                                                                                  "axis": axis}},
                    "note": f"{v} 원 → {axis}축 원통"})
        for w, ow in outl.items():
            if w == v or axis not in VIEW_AXES[w][:2] or kinds[w] != "profile":
                continue
            along_u = VIEW_AXES[w][0] == axis
            other = VIEW_AXES[w][1] if along_u else VIEW_AXES[w][0]
            oc = o["circle"]["c"][VIEW_AXES[v].index(other)]
            prof = _lathe_profile(ow, along_u, oc)
            if prof:
                out.append({"kind": "lathe", "shape": {"kind": "lathe", "params": {"axis": axis, "length": h,
                                                                                    "profile": prof}},
                            "note": f"{w} 윤곽을 {axis}축으로 회전"})
                break
    prof_views = [v for v in outl if kinds[v] == "profile" and not outl[v].get("circle")]
    for v in prof_views:
        axis = VIEW_AXES[v][2]
        p = dict(_poly_param(outl[v]), axis=axis, length=ext[axis])
        out.append({"kind": "prism", "shape": {"kind": "prism", "params": p}, "note": f"{v} 윤곽을 {axis}축으로 돌출"})
    if len(prof_views) >= 2 or (prof_views and any(kinds[v] != "rect" for v in outl if v not in prof_views)):
        views = {v: _poly_param(outl[v]) for v in outl if kinds[v] != "rect"}
        out.append({"kind": "hull", "shape": {"kind": "hull", "params": {"size": size, "views": views}},
                    "note": "뷰 " + "·".join(sorted(views)) + " 윤곽 교차"})
    for i, c in enumerate(out, 1):
        c["id"] = f"C{i}"
    return out


def _target(o: dict) -> Polygon:
    p = Polygon(o["outer"])
    for h in o["holes"]:
        p = p.difference(Point(h["c"]).buffer(h["r"], 64))
    return p


def _iou(a, b) -> float:
    if a.is_empty or b.is_empty:
        return 0.0
    u = a.union(b).area
    return float(a.intersection(b).area / u) if u > 0 else 0.0


def score_candidates(outl: Dict[str, dict], cands: List[dict]) -> None:
    """후보마다 뷰별 투영 IoU(mesh 투영 vs 윤곽)를 iou, iou_min에 기록."""
    from ...geom import parts as P
    from ...geom.build import shape_mesh_local
    for c in cands:
        try:
            mesh = shape_mesh_local(c["shape"])
        except Exception as e:      # 만들 수 없는 후보
            c["iou"], c["iou_min"], c["error"] = {}, 0.0, str(e)[:80]
            continue
        lo = mesh.bounds[0]
        ious = {}
        for v, o in outl.items():
            ui, vi, _ = P.VIEWS[v]
            uv = mesh.vertices[:, [ui, vi]] - lo[[ui, vi]]
            tri = uv[mesh.faces]
            area = 0.5 * np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1])
                                - (tri[:, 2, 0] - tri[:, 0, 0]) * (tri[:, 1, 1] - tri[:, 0, 1]))
            proj = shapely.union_all(shapely.polygons(tri[area > 1e-9])).buffer(0)
            ious[v] = round(_iou(proj, _target(o)), 5)
        c["iou"] = ious
        c["iou_min"] = min(ious.values()) if ious else 0.0
        c["holes"] = P.hole_count(c["shape"])
        c["need_holes"] = any(o["holes"] for o in outl.values())


def pick(cands: List[dict]) -> Tuple[Optional[dict], float, str]:
    """가장 단순하면서 IoU가 가장 좋은 후보와 비슷한 것. (후보, 신뢰도, 근거)"""
    ok = [c for c in cands if c.get("iou_min", 0.0) > 0]
    if not ok:
        return None, 0.0, "만들 수 있는 후보 없음"
    holed = [c for c in ok if c.get("holes", 0) > 0]
    if holed and any(c.get("need_holes") for c in ok):
        ok = holed                       # 도면에 관통 구멍이 있으면 구멍을 가진 후보만
    best = max(c["iou_min"] for c in ok)
    near = [c for c in ok if c["iou_min"] >= best - PICK_MARGIN]
    c = near[0]
    if c["iou_min"] >= 0.995:
        conf = 0.95
    elif c["iou_min"] >= PICK_MIN:
        conf = 0.85
    else:
        conf = 0.5
    rivals = [x for x in near[1:] if x["kind"] != c["kind"]]
    if rivals and conf > 0.85 and c["kind"] != "box":
        conf = 0.9
    return c, conf, f"{c['id']} {c['kind']} 투영 IoU 최소 {c['iou_min']} ({c['note']})"


def summary(cands: Sequence[dict]) -> List[dict]:
    """LLM에 보여 줄 후보 요약(좌표 없이)."""
    out = []
    for c in cands:
        p = c["shape"]["params"]
        d = {"id": c["id"], "kind": c["kind"], "note": c["note"], "iou_min": c.get("iou_min"),
             "iou": c.get("iou")}
        if "axis" in p:
            d["axis"] = p["axis"]
        out.append(d)
    return out


def outline_summary(outl: Dict[str, dict]) -> Dict[str, dict]:
    """LLM에 보여 줄 뷰 윤곽 요약(좌표 없이)."""
    return {v: {"kind": view_kind(o), "size_mm": o["size_uv"], "fill": o["fill"], "vertices": len(o["outer"]),
                "through_holes": [{"c": h["c"], "r": h["r"]} for h in o["holes"]],
                "feature_circles": len(o["features"]), "circle": o.get("circle")}
            for v, o in outl.items()}
