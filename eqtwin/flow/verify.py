"""S5 검증 V1~V5. 모델(형상 dict)을 뷰마다 투영해 도면의 외곽선·숨은선·원·치수와 대조한다.

모서리: lathe·prism은 형상 식에서 바로 만들고(꺾임 고리·윤곽 생성선), hull은 mesh 모서리를
포함 판정으로 걸러(평면 위 가짜 모서리 제거) 쓴다. 보임·숨음은 점에서 보는 쪽으로 가며
형상 안을 지나는지(contains)로 정한다.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

from ..geom import parts as P
from .index import Index

VIEWER = {"front": np.array([0.0, -1.0, 0.0]), "top": np.array([0.0, 0.0, 1.0]), "side_right": np.array([1.0, 0.0, 0.0])}
CREASE_DEG = 3.0
RING_SEGS = 256
PASS = {"V1": 0.98, "V2": 0.9, "V3": 0.9}


def view_tol(idx: Index, view: str) -> float:
    w, h = idx.view_size(view)
    return max(0.5, 0.005 * math.hypot(w, h))


# 모델 모서리(3D 꺾은선 목록) -------------------------------------------------------
def _turn_deg(a, b, c) -> float:
    u, v = np.asarray(b) - np.asarray(a), np.asarray(c) - np.asarray(b)
    nu, nv = np.linalg.norm(u), np.linalg.norm(v)
    if nu < 1e-12 or nv < 1e-12:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v) / (nu * nv))))))


def _lathe_edges(shape: dict, view: str) -> List[np.ndarray]:
    p = shape["params"]
    ai, bi, ti = P.PLANE[p["axis"]]
    prof = P.lathe_profile(p)
    R = float(prof[:, 1].max())
    out = []
    th = np.linspace(0, 2 * np.pi, RING_SEGS + 1)
    profs = [prof] + ([P.lathe_inner(p)] if p.get("inner") else [])
    for k, pr in enumerate(profs):
        n = len(pr)
        for i in range(n):
            t, r = pr[i]
            if r <= 1e-3:
                continue
            end = i == 0 or i == n - 1
            step = (i > 0 and abs(pr[i - 1][0] - t) < 1e-9) or (i < n - 1 and abs(pr[i + 1][0] - t) < 1e-9)
            if not (end or step or _turn_deg(pr[i - 1], pr[i], pr[i + 1]) > CREASE_DEG):
                continue
            ring = np.zeros((len(th), 3))
            ring[:, ti] = t
            ring[:, ai] = R + r * np.cos(th)
            ring[:, bi] = R + r * np.sin(th)
            out.append(ring)
        # 윤곽 생성선(축을 포함하는 뷰)
        ui, vi, wi = P.VIEWS[view]
        if wi != ti:
            cross = ui if ui != ti else vi
            depth = wi
            for sgn in (1, -1):
                line = np.zeros((n, 3))
                line[:, ti] = pr[:, 0]
                line[:, cross] = R + sgn * pr[:, 1]
                line[:, depth] = R
                out.append(line)
    return out


def _ring_normals(ring: np.ndarray) -> np.ndarray:
    d = np.roll(ring, -1, axis=0) - ring
    return np.column_stack([d[:, 1], -d[:, 0]])


def _prism_edges(shape: dict, view: str, flags: Optional[List[bool]] = None) -> List[np.ndarray]:
    p = shape["params"]
    ai, bi, ti = P.PLANE[p["axis"]]
    L = float(p["length"])
    poly = P.prism_poly(p)
    rings = [np.asarray(poly.exterior.coords)[:-1]] + [np.asarray(r.coords)[:-1] for r in poly.interiors]
    ui, vi, wi = P.VIEWS[view]
    w2 = np.zeros(2)
    if wi == ai:
        w2[0] = 1.0
    elif wi == bi:
        w2[1] = 1.0
    out = []
    for ring in rings:
        for t in (0.0, L):
            e = np.zeros((len(ring) + 1, 3))
            e[:, ai] = np.r_[ring[:, 0], ring[0, 0]]
            e[:, bi] = np.r_[ring[:, 1], ring[0, 1]]
            e[:, ti] = t
            out.append(e)
            if flags is not None:
                flags.append(False)
        nrm = _ring_normals(ring)
        n = len(ring)
        for i in range(n):
            sharp = _turn_deg(ring[i - 1], ring[i], ring[(i + 1) % n]) > CREASE_DEG
            contour = w2.any() and np.dot(nrm[i - 1], w2) * np.dot(nrm[i], w2) < -1e-12
            if sharp or contour:
                e = np.zeros((2, 3))
                e[:, ai], e[:, bi], e[:, ti] = ring[i, 0], ring[i, 1], (0.0, L)
                out.append(e)
                if flags is not None:
                    flags.append(contour and not sharp)
    return out


def _sample_dir(poly3: np.ndarray, step: float) -> Tuple[np.ndarray, np.ndarray]:
    pts, dirs = [], []
    for a, b in zip(poly3[:-1], poly3[1:]):
        L = float(np.linalg.norm(b - a))
        if L < 1e-12:
            continue
        k = max(1, int(math.ceil(L / step)))
        pts.append(a + (b - a) * ((np.arange(k) + 0.5) / k)[:, None])
        dirs.append(np.repeat(((b - a) / L)[None, :], k, axis=0))
    if not pts:
        return np.zeros((0, 3)), np.zeros((0, 3))
    return np.vstack(pts), np.vstack(dirs)


def _hull_points(shape: dict, view: str, diag: float, step: float) -> np.ndarray:
    """뷰 윤곽마다의 돌출체 모서리 중 교집합 경계에 있고 실제로 꺾인 점만."""
    p = shape["params"]
    size = [float(v) for v in p["size"]]
    vp = P.hull_views(p)
    X, D, C = [], [], []
    for v, poly in vp.items():
        ui, vi, wi = P.VIEWS[v]
        ext = {"kind": "prism", "params": {"axis": "XYZ"[wi], "length": size[wi],
                                           "outer": [list(q) for q in np.asarray(poly.exterior.coords)[:-1]],
                                           "holes": [[list(q) for q in np.asarray(r.coords)[:-1]] for r in poly.interiors]}}
        flags: List[bool] = []
        for e, fl in zip(_prism_edges(ext, view, flags), flags):
            x, d = _sample_dir(e, step)
            X.append(x)
            D.append(d)
            C.append(np.full(len(x), fl))
        # 돌출 옆면이 다른 뷰 돌출체 면을 만나는 교선: 옆면 생성선을 따라 안/밖이 바뀌는 점
        x, d = _transition_pts(shape, poly, ui, vi, wi, size[wi], step)
        X.append(x)
        D.append(d)
        C.append(np.zeros(len(x), bool))
    if not X:
        return np.zeros((0, 3)), np.zeros((0, 3))
    X, D, C = np.vstack(X), np.vstack(D), np.concatenate(C)
    keep = P.contains(shape, X)
    X, D, C = X[keep], D[keep], C[keep]
    keep = C | _real_crease_pts(shape, X, D, diag)
    return X[keep], D[keep]


def _transition_pts(shape: dict, poly: Polygon, ui: int, vi: int, wi: int, L: float, step: float,
                    iters: int = 6) -> Tuple[np.ndarray, np.ndarray]:
    bp, bd = [], []
    for ring in [poly.exterior] + list(poly.interiors):
        c = np.asarray(ring.coords)
        c3 = np.zeros((len(c), 3))
        c3[:, 0], c3[:, 1] = c[:, 0], c[:, 1]
        x, d = _sample_dir(c3, step)
        bp.append(x[:, :2])
        bd.append(d[:, :2])
    if not bp:
        return np.zeros((0, 3)), np.zeros((0, 3))
    bp, bd = np.vstack(bp), np.vstack(bd)
    # 경계 위 점은 안/밖 판정이 흔들리므로 재료 쪽으로 조금 들인 생성선으로 판정한다
    dl = max(1e-3, 0.05 * step)
    nrm = np.column_stack([-bd[:, 1], bd[:, 0]])
    q = bp + dl * nrm
    side = shapely.contains_xy(poly, q[:, 0], q[:, 1])
    tp = np.where(side[:, None], q, bp - dl * nrm)
    ns = max(2, int(math.ceil(L / step)) + 1)
    s = np.linspace(0.0, L, ns)
    nb = len(bp)
    pts = np.zeros((nb, ns, 3))
    pts[:, :, ui], pts[:, :, vi] = tp[:, None, 0], tp[:, None, 1]
    pts[:, :, wi] = s[None, :]
    ins = P.contains(shape, pts.reshape(-1, 3)).reshape(nb, ns)
    bi, k = np.nonzero(ins[:, :-1] != ins[:, 1:])
    if len(bi) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    lo, hi = s[k].copy(), s[k + 1].copy()
    lo_in = ins[bi, k]
    for _ in range(iters):
        mid = (lo + hi) / 2
        q = np.zeros((len(bi), 3))
        q[:, ui], q[:, vi], q[:, wi] = tp[bi, 0], tp[bi, 1], mid
        mi = P.contains(shape, q)
        same = mi == lo_in
        lo = np.where(same, mid, lo)
        hi = np.where(same, hi, mid)
    X = np.zeros((len(bi), 3))
    # 재료 안쪽 끝을 돌려준다(경계 위 점은 안/밖 판정에서 떨어질 수 있다)
    X[:, ui], X[:, vi], X[:, wi] = tp[bi, 0], tp[bi, 1], np.where(lo_in, lo, hi)
    Dd = np.zeros((len(bi), 3))
    Dd[:, ui], Dd[:, vi] = bd[bi, 0], bd[bi, 1]
    return X, Dd


def _real_crease_pts(shape: dict, mid: np.ndarray, d: np.ndarray, diag: float, n: int = 192) -> np.ndarray:
    if len(mid) == 0:
        return np.zeros(0, bool)
    ref = np.where(np.abs(d[:, :1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
    p = np.cross(d, ref)
    p /= np.linalg.norm(p, axis=1, keepdims=True)
    q = np.cross(d, p)
    rho = max(0.05, 1e-3 * diag)
    th = (np.arange(n) + 0.5) / n * 2 * np.pi
    out = np.zeros(len(mid), bool)
    for i in range(0, len(mid), 4000):
        m, pp, qq = mid[i:i + 4000], p[i:i + 4000], q[i:i + 4000]
        pts = m[:, None, :] + rho * (np.cos(th)[None, :, None] * pp[:, None, :] + np.sin(th)[None, :, None] * qq[:, None, :])
        frac = P.contains(shape, pts.reshape(-1, 3)).reshape(len(m), n).mean(axis=1)
        # 0.012 ≈ 4.3° 꺾임까지 모서리로 본다(얕은 칼날 경사 포함)
        out[i:i + 4000] = (np.abs(frac - 0.5) > 0.012) & (frac > 0.0)
    return out


def model_edges(shape: dict, view: str, diag: float) -> List[np.ndarray]:
    if shape["kind"] == "lathe":
        return _lathe_edges(shape, view)
    if shape["kind"] == "prism":
        return _prism_edges(shape, view)
    raise ValueError(shape["kind"])


def _sample(poly3: np.ndarray, step: float) -> np.ndarray:
    pts = [poly3[:1]]
    for a, b in zip(poly3[:-1], poly3[1:]):
        L = float(np.linalg.norm(b - a))
        k = max(1, int(math.ceil(L / step)))
        pts.append(a + (b - a) * (np.arange(1, k + 1) / k)[:, None])
    return np.vstack(pts)


def model_points(shape: dict, view: str, diag: float, step: float, with_vertices: bool = False):
    """(보이는 점, 숨은 점) 뷰 좌표. with_vertices면 시선과 나란한 모서리가 투영된 꼭짓점도 돌려준다."""
    ui, vi, _ = P.VIEWS[view]
    if shape["kind"] == "hull":
        X, D = _hull_points(shape, view, diag, step)
    else:
        sd = [_sample_dir(e, step) for e in model_edges(shape, view, diag)]
        X = np.vstack([a for a, _ in sd]) if sd else np.zeros((0, 3))
        D = np.vstack([b for _, b in sd]) if sd else np.zeros((0, 3))
    # 시선과 나란한 모서리는 점으로 투영되어 선을 만들지 않는다
    par = np.abs(D @ VIEWER[view]) > 0.99
    vert = np.unique(np.round(X[par][:, [ui, vi]], 4), axis=0) if par.any() else np.zeros((0, 2))
    X = X[~par]
    if len(X) == 0:
        e2 = np.zeros((0, 2))
        return (e2, e2, vert) if with_vertices else (e2, e2)
    e = VIEWER[view]
    eps = max(0.02, 2e-4 * diag)
    s = np.r_[eps * np.array([1, 2, 4, 8]), np.linspace(16 * eps, diag + eps, 60)]
    probe = X[:, None, :] + s[None, :, None] * e[None, None, :]
    hid = P.contains(shape, probe.reshape(-1, 3)).reshape(len(X), len(s)).any(axis=1)
    uv = X[:, [ui, vi]]
    return (uv[~hid], uv[hid], vert) if with_vertices else (uv[~hid], uv[hid])


def drawing_points(idx: Index, rid: str, role: str, step: float) -> np.ndarray:
    out = []
    for ls in idx.lines.get(rid, {}).get(role, []):
        c = np.asarray(ls.coords)
        if len(c) >= 2:
            out.append(_sample(np.column_stack([c, np.zeros(len(c))]), step)[:, :2])
    return np.vstack(out) if out else np.zeros((0, 2))


def _frac_near(a: np.ndarray, b: np.ndarray, tol: float) -> float:
    if len(a) == 0:
        return 1.0
    if len(b) == 0:
        return 0.0
    d, _ = cKDTree(b).query(a, distance_upper_bound=tol)
    return float(np.mean(np.isfinite(d)))


def _near_mask(a: np.ndarray, b: np.ndarray, tol: float) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros(len(a), bool)
    d, _ = cKDTree(b).query(a, distance_upper_bound=tol)
    return np.isfinite(d)


def _exterior(g) -> Polygon:
    parts = list(g.geoms) if isinstance(g, MultiPolygon) else [g]
    return unary_union([Polygon(p.exterior) for p in parts if not p.is_empty])


def _iou(a, b) -> float:
    u = a.union(b).area
    return float(a.intersection(b).area / u) if u > 0 else 0.0


def verify(shape: dict, idx: Index) -> dict:
    items: List[dict] = []
    views = {v: r for v, r in idx.views().items() if v in P.VIEWS}
    lo, hi = P.shape_bounds(shape)
    diag = float(np.linalg.norm(hi - lo))
    sils = P.view_silhouettes(shape)
    model_pts: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    model_vert: Dict[str, np.ndarray] = {}
    circ_ok: Dict[str, bool] = {}
    for v, r in views.items():
        tol = view_tol(idx, v)
        step = tol / 2
        # V1
        loops = [l.poly for l in idx.loops if l.region == r.id]
        if loops:
            iou = _iou(_exterior(unary_union(loops)), _exterior(sils[v]))
            items.append({"check": "V1_silhouette", "view": v, "score": round(iou, 4), "pass": iou >= PASS["V1"]})
        else:
            items.append({"check": "V1_silhouette", "view": v, "score": 0.0, "pass": False,
                          "detail": "도면 외곽선이 닫힌 윤곽을 만들지 않음"})
        # V2
        mv, mh, mvert = model_points(shape, v, diag, step, with_vertices=True)
        model_pts[v] = (mv, mh)
        model_vert[v] = mvert
        mh_only = mh[~_near_mask(mh, mv, tol / 2)]   # 보이는 선과 겹친 숨은 점만 뺀다(가까운 다른 원은 남김)
        dv = drawing_points(idx, r.id, "outline", step)
        dh = drawing_points(idx, r.id, "hidden", step)
        dh = dh[~_near_mask(dh, dv, tol / 2)]
        it = {"check": "V2_lines", "view": v,
              "outline_recall": round(_frac_near(dv, mv, tol), 4), "outline_precision": round(_frac_near(mv, dv, tol), 4)}
        ok = it["outline_recall"] >= PASS["V2"] and it["outline_precision"] >= PASS["V2"]
        if len(dh):
            it["hidden_recall"] = round(_frac_near(dh, mh_only, tol), 4)
            it["hidden_precision"] = round(_frac_near(mh_only, dh, tol), 4) if len(mh_only) else 0.0
            ok = ok and it["hidden_recall"] >= PASS["V2"] and it["hidden_precision"] >= PASS["V2"]
        it["pass"] = bool(ok)
        if not ok:
            it["detail"] = _v2_detail(it)
        items.append(it)
        # V3
        allm = np.vstack([mv, mh, model_vert.get(v, np.zeros((0, 2)))])
        for c in [c for c in idx.circles if c.region == r.id]:
            th = np.linspace(0, 2 * np.pi, 128, endpoint=False)
            pts = np.column_stack([c.center[0] + c.r * np.cos(th), c.center[1] + c.r * np.sin(th)])
            f = _frac_near(pts, allm, tol)
            circ_ok[c.id] = f >= PASS["V3"]
        missing = [c.id for c in idx.circles if c.region == r.id and not circ_ok.get(c.id)]
        n_c = sum(1 for c in idx.circles if c.region == r.id)
        if n_c:
            items.append({"check": "V3_circles", "view": v, "matched": n_c - len(missing), "total": n_c,
                          "missing": missing, "pass": not missing})
    # V4
    fails, n_chk = [], 0
    for d in idx.dims:
        if not d.region:
            continue
        v = idx.region(d.region).view
        if v not in model_pts:
            continue
        if d.kind in ("diameter", "radius") and d.circle:
            n_chk += 1
            if not circ_ok.get(d.circle):
                fails.append({"dim": d.id, "value": d.value, "why": f"원 {d.circle}이 모델에 없음"})
            continue
        if d.kind not in ("horizontal", "vertical", "aligned") or d.p1 is None or d.p2 is None:
            continue
        n_chk += 1
        tol = view_tol(idx, v)
        mv, mh = model_pts[v]
        allm = np.vstack([mv, mh, model_vert.get(v, np.zeros((0, 2)))])
        centers = np.asarray([c.center for c in idx.circles if c.region == d.region and circ_ok.get(c.id)] or np.zeros((0, 2)))
        cl = drawing_points(idx, d.region, "center", tol / 2)
        centers = np.vstack([centers, cl]) if len(cl) else centers
        bad = []
        ci = {"horizontal": 0, "vertical": 1}.get(d.kind)
        for k, p in (("p1", d.p1), ("p2", d.p2)):
            q = np.asarray([p])
            if _near_mask(q, allm, tol).any() or _near_mask(q, centers, tol).any():
                continue
            # 기준점이 형상 밖(경계 상자 모서리 등)인 치수: 잰 방향 좌표에 모델 모서리가 있으면 통과
            if ci is not None and len(allm) and (np.abs(allm[:, ci] - p[ci]) <= tol).any():
                continue
            bad.append(k)
        if bad:
            fails.append({"dim": d.id, "value": d.value, "why": "치수 기준점이 모델 모서리에 없음(" + ",".join(bad) + ")"})
    items.append({"check": "V4_dims", "checked": n_chk, "fail": fails, "pass": not fails})
    # V5
    items.append(_v5(shape, idx, views))
    ok = all(i["pass"] for i in items)
    return {"pass": ok, "items": items, "summary": summarize(items)}


def _is_circle_poly(poly: Polygon) -> bool:
    x0, y0, x1, y1 = poly.bounds
    w, h = x1 - x0, y1 - y0
    if w <= 0 or abs(w - h) > 0.02 * w:
        return False
    return abs(poly.area / (math.pi * (w / 2) ** 2) - 1) < 0.02


def _v5(shape: dict, idx: Index, views) -> dict:
    meta = shape.get("meta") or {}
    bad = []
    if meta.get("approx"):
        bad.append("hull(뷰 교차) 근사는 단독으로 통과할 수 없음")
    k, p = shape["kind"], shape["params"]
    for v, r in views.items():
        loops = [l for l in idx.loops if l.region == r.id]
        if not loops:
            continue
        main = max(loops, key=lambda l: l.poly.area)
        los = "XYZ"[P.VIEWS[v][2]]
        if main.is_circle:
            ok = (k == "lathe" and p["axis"] == los) or \
                 (k == "prism" and p["axis"] == los and _is_circle_poly(Polygon(P.prism_poly(p).exterior)))
            if not ok:
                bad.append(f"{v} 뷰 외곽이 원인데 모델 단면이 {los}축 원형이 아님({meta.get('plan_kind')})")
        elif k == "lathe" and p["axis"] == los:
            bad.append(f"회전체 축 {los} 방향 뷰({v}) 외곽이 원이 아님")
    return {"check": "V5_kind", "violations": bad, "pass": not bad}


def _v2_detail(it: dict) -> str:
    s = []
    if it["outline_recall"] < PASS["V2"]:
        s.append("도면 외곽선 일부가 모델에 없음")
    if it["outline_precision"] < PASS["V2"]:
        s.append("모델에 도면에 없는 외곽선이 있음")
    if it.get("hidden_recall", 1) < PASS["V2"]:
        s.append("도면 숨은선(속빔·구멍 경계)이 모델에 없음")
    if it.get("hidden_precision", 1) < PASS["V2"]:
        s.append("모델 숨은선이 도면과 다름")
    return ", ".join(s)


def summarize(items: List[dict]) -> str:
    bad = [i for i in items if not i["pass"]]
    if not bad:
        return "V1~V5 모두 통과"
    out = []
    for i in bad:
        c = i["check"]
        if c == "V1_silhouette":
            out.append(f"{i['view']} 윤곽 IoU {i['score']}")
        elif c == "V2_lines":
            out.append(f"{i['view']} 선: {i.get('detail', '')}")
        elif c == "V3_circles":
            out.append(f"{i['view']} 원 {len(i['missing'])}개 누락({', '.join(i['missing'])})")
        elif c == "V4_dims":
            out.append(f"치수 {len(i['fail'])}개 불일치({', '.join(f['dim'] for f in i['fail'])})")
        elif c == "V5_kind":
            out.append("; ".join(i["violations"]))
    return " / ".join(out)
