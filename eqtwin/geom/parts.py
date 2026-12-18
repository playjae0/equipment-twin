"""윤곽 기반 형상(prism·lathe·hull): mesh, 포함 판정, 뷰 실루엣.

형상 원점 = 유닛 경계 상자의 최소 모서리(box와 같음). 좌표 mm.

뷰 좌표(3각법, mock/draw.py와 같음)
- front: (x, z), 시선 Y
- top: (x, y), 시선 Z
- side_right: (y, z), 시선 X

prism  {axis, length, outer, holes}: 단면을 axis 방향으로 length만큼 돌출. 구멍은 관통.
       단면 좌표 (a, b) = axis가 시선인 뷰의 좌표(Z→top (x,y), Y→front (x,z), X→side_right (y,z)).
lathe  {axis, length, profile, inner?}: profile [[t, r], ...] (t = 축 방향 0..length, r = 반지름 ≥ 0)을 축 둘레로 회전.
       축은 단면 좌표 (R, R)을 지난다(R = 최대 반지름). 계단은 같은 t를 두 번 쓴다. 끝 r = 0(원뿔 꼭짓점) 허용.
       inner [[t, r], ...]: 속빔(구멍) 반지름. 없으면 속이 찬 회전체.
hull   {size, views}: views {front|top|side_right: {outer, holes}} 윤곽의 교집합(뷰 교차).
       없는 뷰는 경계 사각형. 한 축을 따라 층으로 잘라 층마다 단면을 돌출해 쌓는다.

불리언 연산 패키지 없이 shapely(다각형 연산·제약 삼각분할)와 trimesh만 쓴다.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import shapely
import trimesh
from shapely.geometry import LineString, MultiPolygon, Polygon, box as sbox
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

VIEWS = {"front": (0, 2, 1), "top": (0, 1, 2), "side_right": (1, 2, 0)}     # 가로, 세로, 시선 (x=0,y=1,z=2)
AXES = "XYZ"
LOS_VIEW = {"Z": "top", "Y": "front", "X": "side_right"}
PLANE = {a: VIEWS[v] for a, v in LOS_VIEW.items()}                         # 단면 a, b, 돌출 t 인덱스
CIRCLE_SEGS = 64
LATHE_SECTIONS = 128
SLOPE_SLABS = 16                                                           # 기운 변이 있는 층의 세분 수
NEW_KINDS = ("prism", "lathe", "hull")


class PartError(ValueError):
    pass


# 다각형 도구 ---------------------------------------------------------------------
def circle_poly(cx: float, cy: float, r: float, n: int = CIRCLE_SEGS) -> List[List[float]]:
    """반시계 원 다각형. 도면의 원(구멍)과 mesh가 같은 근사를 쓰도록 한 곳에서 만든다."""
    return [[cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)] for k in range(n)]


def make_poly(outer: Sequence, holes: Sequence = ()) -> Polygon:
    p = Polygon([tuple(map(float, q)) for q in outer], [[tuple(map(float, q)) for q in h] for h in holes or []])
    if not p.is_valid or p.area <= 0:
        p = p.buffer(0)
    if p.is_empty or p.area <= 0:
        raise PartError("윤곽이 올바른 다각형이 아님")
    if isinstance(p, MultiPolygon):
        p = max(p.geoms, key=lambda g: g.area)
    return orient(p, 1.0)


def poly_json(p) -> List[dict]:
    """shapely 다각형(들) → [{outer, holes}] (좌표 소수 3자리)."""
    geoms = list(p.geoms) if hasattr(p, "geoms") else [p]
    out = []
    for g in geoms:
        if g.is_empty or g.geom_type != "Polygon":
            continue
        g = orient(g, 1.0)
        out.append({"outer": [[round(x, 3), round(y, 3)] for x, y in list(g.exterior.coords)[:-1]],
                    "holes": [[[round(x, 3), round(y, 3)] for x, y in list(h.coords)[:-1]] for h in g.interiors]})
    return out


def _polys(geom) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if g.geom_type == "Polygon" and g.area > 1e-9]


# 돌출 mesh --------------------------------------------------------------------------
def _extrude_arrays(poly, t0: float, t1: float, perm: Tuple[int, int, int]) -> Tuple[np.ndarray, np.ndarray]:
    """다각형(구멍 포함)을 t0..t1로 돌출. perm = (a, b, t) 의 xyz 인덱스."""
    verts: List[np.ndarray] = []
    faces: List[np.ndarray] = []
    base = 0
    for p in _polys(poly):
        p = orient(p, 1.0)
        key: Dict[Tuple[float, float], int] = {}
        pts: List[Tuple[float, float]] = []

        def vid(q):
            k = (round(q[0], 9), round(q[1], 9))
            if k not in key:
                key[k] = len(pts)
                pts.append((float(q[0]), float(q[1])))
            return key[k]

        rings = [list(p.exterior.coords)[:-1]] + [list(h.coords)[:-1] for h in p.interiors]
        ring_ids = [[vid(q) for q in r] for r in rings]
        tri = []
        for t in shapely.constrained_delaunay_triangles(p).geoms:
            c = list(t.exterior.coords)[:3]
            i, j, k = vid(c[0]), vid(c[1]), vid(c[2])
            a, b, cc = pts[i], pts[j], pts[k]
            if (b[0] - a[0]) * (cc[1] - a[1]) - (b[1] - a[1]) * (cc[0] - a[0]) < 0:
                j, k = k, j
            tri.append((i, j, k))
        n = len(pts)
        P = np.asarray(pts)
        v = np.zeros((2 * n, 3))
        for half, tv in ((0, t0), (1, t1)):
            v[half * n:(half + 1) * n, perm[0]] = P[:, 0]
            v[half * n:(half + 1) * n, perm[1]] = P[:, 1]
            v[half * n:(half + 1) * n, perm[2]] = tv
        f = [(k, j, i) for i, j, k in tri] + [(i + n, j + n, k + n) for i, j, k in tri]
        for r in ring_ids:
            m = len(r)
            for q in range(m):
                i, j = r[q], r[(q + 1) % m]
                f += [(i, j, j + n), (i, j + n, i + n)]
        verts.append(v)
        faces.append(np.asarray(f) + base)
        base += 2 * n
    if not verts:
        raise PartError("돌출할 단면이 비어 있음")
    V, F = np.vstack(verts), np.vstack(faces)
    # 좌표 순열이 좌수계면 면 방향을 뒤집는다
    M = np.zeros((3, 3))
    for row, col in enumerate(perm):
        M[col, row] = 1
    if np.linalg.det(M) < 0:
        F = F[:, ::-1]
    return V, F


def _mesh(V, F) -> trimesh.Trimesh:
    m = trimesh.Trimesh(V, F, process=True)
    if m.volume < 0:
        m.invert()
    return m


# 형상별 ---------------------------------------------------------------------------
def _axis(p) -> str:
    a = p.get("axis", "Z")
    if a not in PLANE:
        raise PartError(f"axis는 X·Y·Z 중 하나 ({a})")
    return a


def prism_poly(p) -> Polygon:
    return make_poly(p["outer"], p.get("holes") or [])


def prism_mesh(p) -> trimesh.Trimesh:
    L = float(p["length"])
    if L <= 0:
        raise PartError("prism length는 양수")
    V, F = _extrude_arrays(prism_poly(p), 0.0, L, PLANE[_axis(p)])
    return _mesh(V, F)


def _profile(raw, what: str) -> np.ndarray:
    prof = np.asarray(raw, dtype=float)
    if prof.ndim != 2 or prof.shape[1] != 2 or len(prof) < 2:
        raise PartError(f"lathe {what}은 [[t, r], ...] 2점 이상")
    if (np.diff(prof[:, 0]) < -1e-9).any() or (prof[:, 1] < 0).any() or prof[:, 1].max() <= 0:
        raise PartError(f"lathe {what}은 t 오름차순, r ≥ 0, 최대 r > 0")
    return prof


def lathe_profile(p) -> np.ndarray:
    return _profile(p["profile"], "profile")


def lathe_inner(p) -> Optional[np.ndarray]:
    return _profile(p["inner"], "inner") if p.get("inner") else None


def lathe_radius(p) -> float:
    return float(lathe_profile(p)[:, 1].max())


def lathe_mesh(p) -> trimesh.Trimesh:
    prof = lathe_profile(p)
    ax = _axis(p)
    R = float(prof[:, 1].max())
    half = lathe_half(p)
    ring = np.asarray(orient(half, 1.0).exterior.coords)             # (t, r), 닫힌 고리
    m = trimesh.creation.revolve(ring[:, ::-1], sections=LATHE_SECTIONS)
    if ax == "X":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 1, 0)))
        m.apply_translation((0, R, R))
    elif ax == "Y":
        m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, (1, 0, 0)))
        m.apply_translation((R, 0, R))
    else:
        m.apply_translation((R, R, 0))
    if m.volume < 0:
        m.invert()
    return m


def hull_views(p) -> Dict[str, Polygon]:
    size = [float(v) for v in p["size"]]
    if len(size) != 3 or min(size) <= 0:
        raise PartError("hull size는 양수 3개")
    out = {}
    for v, (ui, vi, _) in VIEWS.items():
        d = (p.get("views") or {}).get(v)
        rect = sbox(0, 0, size[ui], size[vi])
        out[v] = make_poly(d["outer"], d.get("holes") or []).intersection(rect) if d else rect
    return out


def _cross_intervals(poly, s_idx_in_view: int, s: float, lo: float, hi: float) -> List[Tuple[float, float]]:
    """뷰 다각형을 '그 뷰의 s 좌표 = s' 선으로 자른 다른 좌표 구간들."""
    if s_idx_in_view == 0:
        line = LineString([(s, lo - 1), (s, hi + 1)])
        k = 1
    else:
        line = LineString([(lo - 1, s), (hi + 1, s)])
        k = 0
    g = poly.intersection(line)
    out = []
    for part in getattr(g, "geoms", [g]):
        if part.is_empty or part.geom_type != "LineString":
            continue
        c = np.asarray(part.coords)[:, k]
        if c.max() - c.min() > 1e-9:
            out.append((float(c.min()), float(c.max())))
    return sorted(out)


def _hull_plan(views: Dict[str, Polygon], size: List[float], s: int):
    """자르는 축 s(0..2)로 층 목록 [(s0, s1, 단면)]을 만든다."""
    c_view = next(v for v, t in VIEWS.items() if t[2] == s)
    others = [v for v in VIEWS if v != c_view]
    perm = VIEWS[c_view]
    bps = {0.0, size[s]}
    sloped: List[Tuple[float, float]] = []
    for v in others:
        ui, vi, _ = VIEWS[v]
        si = 0 if ui == s else 1
        poly = views[v]
        for ring in [poly.exterior] + list(poly.interiors):
            c = np.asarray(ring.coords)
            for q in range(len(c) - 1):
                a, b = c[q], c[q + 1]
                bps.add(float(a[si]))
                if abs(a[si] - b[si]) > 1e-9 and abs(a[1 - si] - b[1 - si]) > 1e-9:
                    sloped.append((min(a[si], b[si]), max(a[si], b[si])))
    bps = sorted(x for x in bps if -1e-9 <= x <= size[s] + 1e-9)
    slabs = []
    for s0, s1 in zip(bps[:-1], bps[1:]):
        if s1 - s0 < 1e-6:
            continue
        n = SLOPE_SLABS if any(a < s1 - 1e-9 and b > s0 + 1e-9 for a, b in sloped) else 1
        for k in range(n):
            a, b = s0 + (s1 - s0) * k / n, s0 + (s1 - s0) * (k + 1) / n
            m = (a + b) / 2
            boxes = None
            # 다른 두 뷰가 각각 단면의 한 좌표 구간을 준다
            iv = {}
            for v in others:
                ui, vi, _ = VIEWS[v]
                si = 0 if ui == s else 1
                cross_ax = vi if si == 0 else ui
                iv[cross_ax] = _cross_intervals(views[v], si, m, 0.0, size[cross_ax])
            ca, cb = perm[0], perm[1]
            rects = [sbox(a0, b0, a1, b1) for a0, a1 in iv.get(ca, []) for b0, b1 in iv.get(cb, [])]
            if rects:
                boxes = unary_union(rects)
            sec = views[c_view].intersection(boxes) if boxes is not None else None
            sec = unary_union(_polys(sec)) if sec is not None else None
            if sec is None or sec.is_empty or sec.area <= 1e-9:
                continue
            if slabs and abs(slabs[-1][1] - a) < 1e-9 and slabs[-1][2].symmetric_difference(sec).area < 1e-6:
                slabs[-1] = (slabs[-1][0], b, slabs[-1][2])
            else:
                slabs.append((a, b, sec))
    return slabs, perm


def hull_mesh(p) -> trimesh.Trimesh:
    size = [float(v) for v in p["size"]]
    views = hull_views(p)
    best = None
    for s in range(3):
        slabs, perm = _hull_plan(views, size, s)
        cost = len(slabs) + sum(len(pp.exterior.coords) for _, _, g in slabs for pp in _polys(g)) * 1e-3
        if slabs and (best is None or cost < best[0]):
            best = (cost, slabs, perm)
    if best is None:
        raise PartError("뷰 윤곽의 교집합이 비어 있음")
    parts = [_extrude_arrays(g, a, b, best[2]) for a, b, g in best[1]]
    V, F, base = [], [], 0
    for v, f in parts:
        V.append(v)
        F.append(f + base)
        base += len(v)
    return _mesh(np.vstack(V), np.vstack(F))


def part_mesh(kind: str, p: dict) -> trimesh.Trimesh:
    if kind == "prism":
        return prism_mesh(p)
    if kind == "lathe":
        return lathe_mesh(p)
    if kind == "hull":
        return hull_mesh(p)
    raise PartError(f"알 수 없는 형상 {kind}")


# 경계·포함·실루엣 ---------------------------------------------------------------------
def shape_bounds(shape: dict) -> Tuple[np.ndarray, np.ndarray]:
    """유닛 좌표계(형상 원점 기준) 경계 상자."""
    k, p = shape["kind"], shape["params"]
    if k == "box":
        return np.zeros(3), np.asarray(p["size"], float)
    if k == "cylinder":
        r, h, ax = float(p["radius"]), float(p["height"]), AXES.index(p.get("axis", "Z"))
        lo, hi = np.full(3, -r), np.full(3, r)
        lo[ax], hi[ax] = 0.0, h
        return lo, hi
    if k == "prism":
        a, b, t = PLANE[_axis(p)]
        x0, y0, x1, y1 = prism_poly(p).bounds
        lo, hi = np.zeros(3), np.zeros(3)
        lo[a], hi[a], lo[b], hi[b], lo[t], hi[t] = x0, x1, y0, y1, 0.0, float(p["length"])
        return lo, hi
    if k == "lathe":
        a, b, t = PLANE[_axis(p)]
        R = lathe_radius(p)
        prof = lathe_profile(p)
        lo, hi = np.zeros(3), np.zeros(3)
        hi[a] = hi[b] = 2 * R
        lo[t], hi[t] = float(prof[0, 0]), float(prof[-1, 0])
        return lo, hi
    if k == "hull":
        return np.zeros(3), np.asarray(p["size"], float)
    raise PartError(f"경계 계산 미지원 형상 {k}")


def contains(shape: dict, pts: np.ndarray) -> np.ndarray:
    """점들(유닛 좌표계, N×3)이 형상 안에 있는지."""
    pts = np.asarray(pts, float)
    k, p = shape["kind"], shape["params"]
    lo, hi = shape_bounds(shape)
    inb = np.all((pts >= lo - 1e-9) & (pts <= hi + 1e-9), axis=1)
    if k == "box":
        return inb
    if k == "cylinder":
        ax = AXES.index(p.get("axis", "Z"))
        rad = [i for i in range(3) if i != ax]
        d2 = pts[:, rad[0]] ** 2 + pts[:, rad[1]] ** 2
        return inb & (d2 <= float(p["radius"]) ** 2)
    if k == "prism":
        a, b, _ = PLANE[_axis(p)]
        return inb & shapely.intersects_xy(prism_poly(p), pts[:, a], pts[:, b])
    if k == "lathe":
        a, b, t = PLANE[_axis(p)]
        R = lathe_radius(p)
        rho = np.hypot(pts[:, a] - R, pts[:, b] - R)
        return inb & shapely.intersects_xy(lathe_half(p), pts[:, t], rho)
    if k == "hull":
        ok = inb.copy()
        for v, poly in hull_views(p).items():
            ui, vi, _ = VIEWS[v]
            ok &= shapely.intersects_xy(poly, pts[:, ui], pts[:, vi])
        return ok
    raise PartError(f"포함 판정 미지원 형상 {k}")


def lathe_half(p) -> Polygon:
    """(t, r) 반단면. inner가 있으면 그 아래(속빔)를 뺀다."""
    prof = lathe_profile(p)
    ring = [(prof[0, 0], 0.0)] + [tuple(q) for q in prof] + [(prof[-1, 0], 0.0)]
    half = make_poly(ring)
    inn = lathe_inner(p)
    if inn is not None:
        hole = make_poly([(inn[0, 0], 0.0)] + [tuple(q) for q in inn] + [(inn[-1, 0], 0.0)])
        half = half.difference(hole)
        if half.is_empty or half.area <= 0:
            raise PartError("lathe inner가 profile보다 크다")
        if isinstance(half, MultiPolygon):
            raise PartError("lathe inner가 회전체를 두 조각으로 나눈다")
        half = orient(half, 1.0)
    return half


def view_silhouettes(shape: dict) -> Dict[str, Polygon]:
    """뷰별 실루엣(형상 원점 기준 뷰 좌표). 도면 외곽선·구멍과 같다."""
    k, p = shape["kind"], shape["params"]
    lo, hi = shape_bounds(shape)
    out: Dict[str, Polygon] = {}
    for v, (ui, vi, wi) in VIEWS.items():
        rect = sbox(lo[ui], lo[vi], hi[ui], hi[vi])
        if k == "cylinder" and AXES.index(p.get("axis", "Z")) == wi:
            out[v] = make_poly(circle_poly(0.0, 0.0, float(p["radius"]), 128))
        elif k == "prism" and PLANE[_axis(p)][2] == wi:
            out[v] = prism_poly(p)
        elif k == "lathe":
            a, b, t = PLANE[_axis(p)]
            R = lathe_radius(p)
            if t == wi:
                inn = lathe_inner(p)
                prof = lathe_profile(p)
                holes = []
                if inn is not None and inn[0, 0] <= prof[0, 0] + 1e-6 and inn[-1, 0] >= prof[-1, 0] - 1e-6 \
                        and inn[:, 1].min() > 0:
                    holes = [circle_poly(R, R, float(inn[:, 1].min()), 128)]
                out[v] = make_poly(circle_poly(R, R, R, 128), holes)
            else:
                prof = lathe_profile(p)
                top = [(q[0], R + q[1]) for q in prof]
                bot = [(q[0], R - q[1]) for q in prof[::-1]]
                ring = top + bot                                  # (t, 단면 좌표)
                if ui == t:
                    out[v] = make_poly(ring)
                else:
                    out[v] = make_poly([(c, tt) for tt, c in ring])
        elif k == "hull":
            out[v] = hull_views(p)[v]
        else:
            out[v] = rect
    return out


def volume_iou(a: dict, b: dict, n: int = 64, offset_b: Optional[np.ndarray] = None) -> float:
    """두 형상의 부피 IoU(경계 상자 최소 모서리를 맞춘 뒤 격자 표본). offset_b: b를 더 옮길 양."""
    la, ha = shape_bounds(a)
    lb, hb = shape_bounds(b)
    sa, sb = ha - la, hb - lb
    off = np.zeros(3) if offset_b is None else np.asarray(offset_b, float)
    lo = np.minimum(0, off)
    hi = np.maximum(sa, sb + off)
    step = (hi - lo) / n
    g = [lo[i] + step[i] * (np.arange(n) + 0.5) for i in range(3)]
    P = np.stack(np.meshgrid(*g, indexing="ij"), -1).reshape(-1, 3)
    ia = contains(a, P + la)
    ib = contains(b, P - off + lb)
    u = np.count_nonzero(ia | ib)
    return float(np.count_nonzero(ia & ib) / u) if u else 0.0


def hole_count(shape: dict) -> int:
    k, p = shape["kind"], shape["params"]
    if k == "prism":
        return len(p.get("holes") or [])
    if k == "hull":
        return sum(len(d.get("holes") or []) for d in (p.get("views") or {}).values())
    return 0
