"""S3 치수 결합 + S4 형상 생성. plan의 번호를 값으로 바꾸고(근거 기록) 형상 dict와 mesh를 만든다.

형상 dict는 geom/parts.py 형식 {kind: lathe|prism|hull, params}에 meta를 붙인다.
모델 원점 = 경계 상자 최소 모서리 = 각 뷰 영역의 원점(index.py 머리말).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np
from shapely.geometry import LineString, Polygon, box as sbox
from shapely.geometry.polygon import orient

from ..geom import parts as P
from .index import Index, Loop

AX = {"X": 0, "Y": 1, "Z": 2}
HOLE_SEGS = 256
TOL_ABS, TOL_REL = 0.5, 0.005


class ShapeError(ValueError):
    pass


def tol(v: float) -> float:
    return max(TOL_ABS, TOL_REL * abs(v))


# S3 ---------------------------------------------------------------------------
def model_extent(idx: Index) -> List[Optional[float]]:
    ext: List[Optional[float]] = [None, None, None]
    for v, r in idx.views().items():
        if v not in P.VIEWS:
            continue
        w, h = idx.view_size(v)
        ui, vi, _ = P.VIEWS[v]
        for i, val in ((ui, w), (vi, h)):
            ext[i] = val if ext[i] is None else max(ext[i], val)
    return ext


class Binder:
    def __init__(self, idx: Index):
        self.idx = idx
        self.values: Dict[str, dict] = {}
        self.notes: List[dict] = []

    def ref(self, key: str, ref: Optional[str], fallback=None, fb_why: str = "") -> Optional[float]:
        if ref:
            if ref.startswith("measure:"):
                c = self.idx.get(ref.split(":")[1])
                val = 2 * c.r
                self.values[key] = {"value": round(val, 4), "source": ref}
                return val
            d = self.idx.get(ref)
            if d.value is None:
                raise ShapeError(f"{ref} 치수 값 없음")
            val = float(d.value)
            if d.kind == "radius":
                val *= 2 if key.endswith(("d", "d_base", "d_top")) else 1
            if d.geom is not None and abs(d.geom * (2 if d.kind == "radius" and key.startswith("d") else 1) - val) > tol(val):
                self.notes.append({"dim": ref, "text": val, "geom": round(d.geom, 4), "issue": "치수 글자와 도면 기하 불일치"})
            self.values[key] = {"value": round(val, 4), "source": ref}
            return val
        if fallback is None:
            return None
        self.values[key] = {"value": round(float(fallback), 4), "source": "measure", "why": fb_why}
        return float(fallback)


# 윤곽 → 회전 단면 --------------------------------------------------------------
def _view_has_axis(view: str, axis: str) -> Tuple[bool, int]:
    ui, vi, wi = P.VIEWS[view]
    a = AX[axis]
    if a == ui:
        return True, 0
    if a == vi:
        return True, 1
    return False, -1


def _r_at(half: Polygon, t: float, tk: int) -> float:
    lo, hi = half.bounds[1 - tk], half.bounds[3 - tk]
    line = LineString([(t, lo - 1), (t, hi + 1)]) if tk == 0 else LineString([(lo - 1, t), (hi + 1, t)])
    g = half.intersection(line)
    if g.is_empty:
        return 0.0
    c = np.asarray([pt for part in getattr(g, "geoms", [g]) for pt in part.coords])
    return float(c[:, 1 - tk].max())


def loop_profile(loop: Loop, view: str, axis: str) -> Tuple[List[List[float]], float]:
    """윤곽(뷰 좌표)에서 [[t, r], ...]와 축의 단면 좌표 중심을 만든다."""
    ok, tk = _view_has_axis(view, axis)
    if not ok:
        raise ShapeError(f"{loop.id}가 있는 {view} 뷰는 축 {axis}를 보이지 않음(축 방향 시선). 축을 포함하는 뷰의 윤곽을 고를 것")
    poly = orient(loop.poly, 1.0)
    x0, y0, x1, y1 = poly.bounds
    if tk == 0:
        c0 = (y0 + y1) / 2
        half = poly.intersection(sbox(x0 - 1, c0, x1 + 1, y1 + 1))
        shift = (0.0, -c0)
    else:
        c0 = (x0 + x1) / 2
        half = poly.intersection(sbox(c0, y0 - 1, x1 + 1, y1 + 1))
        shift = (-c0, 0.0)
    from shapely import affinity
    half = affinity.translate(half, *shift)
    ts = sorted({round(float(q[tk]), 6) for q in np.asarray(half.exterior.coords if hasattr(half, "exterior") else
                                                            [pt for g in half.geoms for pt in g.exterior.coords])})
    t0, t1 = ts[0], ts[-1]
    eps = 1e-5 * max(1.0, t1 - t0)
    prof: List[List[float]] = []
    for t in ts:
        left = _r_at(half, t - eps, tk) if t > t0 else None
        right = _r_at(half, t + eps, tk) if t < t1 else None
        if left is not None:
            prof.append([t, left])
        if right is not None and (left is None or abs(right - left) > 1e-4):
            prof.append([t, right])
    prof = [[round(t - t0, 6), round(r, 6) if r > 1e-3 else 0.0] for t, r in prof]
    # 같은 직선 위 점 줄이기
    out = [prof[0]]
    for i in range(1, len(prof) - 1):
        a, b, c = np.asarray(out[-1]), np.asarray(prof[i]), np.asarray(prof[i + 1])
        cr = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(cr) > 1e-6 or (b[0] == a[0]) != (c[0] == b[0]):
            out.append(prof[i])
    out.append(prof[-1])
    return out, c0


def _main_loop(idx: Index, view: str) -> Optional[Loop]:
    r = idx.view_region(view)
    if r is None:
        return None
    ls = [l for l in idx.loops if l.region == r.id]
    return max(ls, key=lambda l: l.poly.area) if ls else None


def _circle_hole(c) -> List[List[float]]:
    return P.circle_poly(c.center[0], c.center[1], c.r, HOLE_SEGS)


def _cylinder_with_holes(idx: Index, b: Binder, axis: str, prof, inner, length: float, holes: List[dict]) -> dict:
    los = P.LOS_VIEW[axis]
    for f in holes:
        if not f.get("through", True):
            raise ShapeError("막힌 구멍(through=false)은 아직 미지원")
        for cid in f["circles"]:
            if idx.view_of(cid) != los:
                raise ShapeError(f"원기둥의 hole은 축({axis}) 방향 관통만 지원: {cid}는 {idx.view_of(cid)} 뷰 원"
                                 f"(축 방향 원은 {los} 뷰)")
    if inner and (inner[0][0] > 0 or inner[-1][0] < length):
        raise ShapeError("hole이 있는 원기둥의 bore는 관통만 지원")
    r = idx.view_region(los)
    cs = [c for c in idx.circles if r is not None and c.region == r.id and c.role != "center"]
    if not cs:
        raise ShapeError(f"{los} 뷰에 원기둥 외곽 원이 없음")
    main = max(cs, key=lambda c: c.r)
    cx, cy = main.center[0], main.center[1]
    outer = P.circle_poly(cx, cy, prof[0][1], HOLE_SEGS)
    hs = []
    if inner:
        hs.append(P.circle_poly(cx, cy, inner[0][1], HOLE_SEGS))
    for f in holes:
        for cid in f["circles"]:
            c = idx.get(cid)
            hs.append(_circle_hole(c))
            b.values[f"hole.{cid}"] = {"value": round(2 * c.r, 4), "source": cid}
    return {"kind": "prism", "params": {"axis": axis, "length": length, "outer": outer, "holes": hs}}


# S4 ---------------------------------------------------------------------------
def build_part(part: dict, idx: Index) -> Tuple[dict, Binder]:
    b = Binder(idx)
    base = part["base"]
    kind = base["kind"]
    ref = base.get("ref") or {}
    ext = model_extent(idx)
    feats = part.get("features") or []
    meta = {"plan_kind": kind, "approx": kind == "hull", "exact_hull": False, "warnings": []}
    if kind in ("cylinder", "cone", "lathe"):
        axis = base["axis"]
        a = AX[axis]
        cross = [i for i in range(3) if i != a]
        cross_ext = max([ext[i] for i in cross if ext[i]] or [0])
        if kind == "lathe":
            loop = idx.get(base["outline"])
            view = idx.region(loop.region).view
            prof, _ = loop_profile(loop, view, axis)
            b.values["profile"] = {"value": prof, "source": loop.id}
            length = prof[-1][0]
        elif kind == "cylinder":
            d = b.ref("d", ref.get("d"), cross_ext, "축에 수직인 뷰 폭")
            length = b.ref("length", ref.get("length"), ext[a], "축 방향 뷰 길이")
            prof = [[0.0, d / 2], [length, d / 2]]
        else:
            # 원뿔: 어느 끝이 밑면인지는 축을 포함하는 뷰의 윤곽으로 코드가 정한다
            at_start, top_meas = True, 0.0
            for v in idx.views():
                ok, _ = _view_has_axis(v, axis) if v in P.VIEWS else (False, -1)
                lp = _main_loop(idx, v) if ok else None
                if lp is not None:
                    pr, _ = loop_profile(lp, v, axis)
                    at_start = pr[0][1] >= pr[-1][1]
                    top_meas = 2 * min(pr[0][1], pr[-1][1])
                    break
            db = b.ref("d_base", ref.get("d_base"), cross_ext, "축에 수직인 뷰 폭")
            dt = b.ref("d_top", ref.get("d_top"), top_meas, "축 포함 뷰 윤곽의 좁은 끝")
            length = b.ref("height", ref.get("height"), ext[a], "축 방향 뷰 길이")
            prof = [[0.0, db / 2], [length, dt / 2]] if at_start else [[0.0, dt / 2], [length, db / 2]]
            if dt <= tol(db) * 0.2:
                prof = [[0.0, db / 2], [length, 0.0]] if at_start else [[0.0, 0.0], [length, db / 2]]
        inner = None
        for f in feats:
            fr = f.get("ref") or {}
            if f["kind"] == "bore":
                d = b.ref("bore.d", fr.get("d"))
                if f.get("through", True):
                    inner = [[0.0, d / 2], [length, d / 2]]
                else:
                    dep = b.ref("bore.depth", fr.get("depth"))
                    inner = [[length - dep, d / 2], [length, d / 2]] if f.get("from") == "end" else [[0.0, d / 2], [dep, d / 2]]
            elif f["kind"] == "chamfer":
                if kind == "lathe":
                    meta["warnings"].append("lathe 윤곽에 모따기가 이미 들어 있어 chamfer 특징은 건너뜀")
                    continue
                c = b.ref("chamfer.size", fr.get("size"))
                if f.get("at") == "end":
                    t, r = prof[-1]
                    prof = prof[:-1] + [[t - c, r], [t, max(0.0, r - c)]]
                else:
                    t, r = prof[0]
                    prof = [[t, max(0.0, r - c)], [t + c, r]] + prof[1:]
            elif f["kind"] == "hole":
                if kind != "cylinder":
                    raise ShapeError("cone·lathe의 hole 특징은 아직 미지원. 관통 속빔은 bore로")
        holes = [f for f in feats if f["kind"] == "hole"]
        if holes and any(f["kind"] == "chamfer" for f in feats):
            raise ShapeError("hole과 chamfer를 함께 쓰는 원기둥은 아직 미지원")
        if holes:
            # 원판·플랜지: 축 방향 관통 구멍이 있는 원기둥은 원 단면 prism으로 만든다
            shape = _cylinder_with_holes(idx, b, axis, prof, inner, length, holes)
        else:
            params = {"axis": axis, "length": length, "profile": prof}
            if inner:
                params["inner"] = inner
            shape = {"kind": "lathe", "params": params}
    elif kind in ("box", "prism"):
        holes_by_view: Dict[str, List] = {}
        for f in feats:
            if f["kind"] != "hole":
                raise ShapeError(f"{kind}에는 hole 특징만 쓴다({f['kind']})")
            if not f.get("through", True):
                raise ShapeError("막힌 구멍(through=false)은 아직 미지원")
            for cid in f["circles"]:
                c = idx.get(cid)
                v = idx.region(c.region).view
                holes_by_view.setdefault(v, []).append(c)
                b.values[f"hole.{cid}"] = {"value": round(2 * c.r, 4), "source": cid}
        if kind == "box":
            sx = b.ref("size_x", ref.get("size_x"), ext[0], "뷰 폭")
            sy = b.ref("size_y", ref.get("size_y"), ext[1], "뷰 폭")
            sz = b.ref("size_z", ref.get("size_z"), ext[2], "뷰 폭")
            size = [sx, sy, sz]
            if None in size:
                raise ShapeError("box 크기 중 뷰로도 잴 수 없는 축이 있음")
            axis = next((a for a, v in P.LOS_VIEW.items() if v in holes_by_view), "Z")
            ai, bi, ti = P.PLANE[axis]
            outer = [[0, 0], [size[ai], 0], [size[ai], size[bi]], [0, size[bi]]]
            length = size[ti]
        else:
            axis = base["axis"]
            loop = idx.get(base["outline"])
            view = idx.region(loop.region).view
            if P.LOS_VIEW[axis] != view:
                raise ShapeError(f"prism 축 {axis}의 단면은 {P.LOS_VIEW[axis]} 뷰 윤곽이어야 함({loop.id}는 {view})")
            outer = [list(map(float, q)) for q in np.asarray(orient(loop.poly, 1.0).exterior.coords)[:-1]]
            b.values["outline"] = {"value": loop.id, "source": loop.id}
            ti = P.PLANE[axis][2]
            length = b.ref("thickness", ref.get("thickness"), ext[ti], "축 방향 뷰 길이")
            size = [None, None, None]
            x0, y0, x1, y1 = loop.poly.bounds
            ai, bi, _ = P.PLANE[axis]
            size[ai], size[bi], size[ti] = x1, y1, length
        los = P.LOS_VIEW[axis]
        same = [_circle_hole(c) for c in holes_by_view.get(los, [])]
        cross = {v: cs for v, cs in holes_by_view.items() if v != los}
        if not cross:
            shape = {"kind": "prism", "params": {"axis": axis, "length": length, "outer": outer, "holes": same}}
        else:
            views = {los: {"outer": outer, "holes": same}}
            for v, cs in cross.items():
                ui, vi, _ = P.VIEWS[v]
                views[v] = {"outer": [[0, 0], [size[ui], 0], [size[ui], size[vi]], [0, size[vi]]],
                            "holes": [_circle_hole(c) for c in cs]}
            shape = {"kind": "hull", "params": {"size": size, "views": views}}
            meta["exact_hull"] = True
    elif kind == "hull":
        if None in ext:
            raise ShapeError("hull은 세 축 크기가 모두 보여야 함(뷰 2개 이상)")
        views = {}
        for v in idx.views():
            lp = _main_loop(idx, v)
            if lp is None or v not in P.VIEWS:
                continue
            hs = []
            for f in feats:
                if f["kind"] == "hole":
                    hs += [_circle_hole(idx.get(c)) for c in f["circles"] if idx.view_of(c) == v]
            views[v] = {"outer": [list(map(float, q)) for q in np.asarray(orient(lp.poly, 1.0).exterior.coords)[:-1]],
                        "holes": hs}
        shape = {"kind": "hull", "params": {"size": [float(e) for e in ext], "views": views}}
    else:
        raise ShapeError(f"모르는 기본형 {kind}")
    shape["meta"] = meta
    return shape, b


def shape_mesh(shape: dict):
    m = P.part_mesh(shape["kind"], shape["params"])
    m.apply_translation(-m.bounds[0])
    return m
