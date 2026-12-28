"""OpenCascade HLR 투영(정확 모서리). 솔리드 → 뷰별 보이는 선·숨은선(선분·호·원·곡선).

- 날카로운 모서리(V/H)와 곡면 윤곽선(OutLine V/H)을 쓴다. 접선 모서리(Rg1)는 도면 관습대로 뺀다(옵션).
- 좌표는 views.py의 뷰 2D(원점 이동 없음). 호는 반시계 방향 시작·끝 각(도)으로 정규화한다.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .views import VIEWS

TOL = 1e-6


def _r(v: float) -> float:
    return round(float(v), 6)


def _edges(shape) -> list:
    out = []
    if shape is None or shape.IsNull():
        return out
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        out.append(TopoDS.Edge_s(ex.Current()))
        ex.Next()
    return out


def _ang(cx: float, cy: float, x: float, y: float) -> float:
    return math.degrees(math.atan2(y - cy, x - cx)) % 360.0


def edge_item(edge, deflection: float = 0.05) -> Optional[dict]:
    """투영된 2D 모서리 1개 → {type: line|arc|circle|poly, ...}. 길이 0이면 None."""
    c = BRepAdaptor_Curve(edge)
    t0, t1 = c.FirstParameter(), c.LastParameter()
    kind = c.GetType()
    p0, p1 = c.Value(t0), c.Value(t1)
    if kind == GeomAbs_Line:
        if p0.Distance(p1) < TOL:
            return None
        return {"type": "line", "p": [_r(p0.X()), _r(p0.Y()), _r(p1.X()), _r(p1.Y())]}
    if kind == GeomAbs_Circle:
        circ = c.Circle()
        ctr = circ.Location()
        cx, cy, r = ctr.X(), ctr.Y(), circ.Radius()
        if abs(t1 - t0) >= 2 * math.pi - 1e-7 or p0.Distance(p1) < TOL and abs(t1 - t0) > math.pi:
            return {"type": "circle", "c": [_r(cx), _r(cy)], "r": _r(r)}
        pm = c.Value((t0 + t1) / 2)
        a0, a1, am = _ang(cx, cy, p0.X(), p0.Y()), _ang(cx, cy, p1.X(), p1.Y()), _ang(cx, cy, pm.X(), pm.Y())
        # 반시계로 a0 → a1 사이에 중간점이 있어야 한다. 아니면 뒤집는다.
        if (am - a0) % 360.0 > (a1 - a0) % 360.0:
            a0, a1 = a1, a0
        return {"type": "arc", "c": [_r(cx), _r(cy)], "r": _r(r), "a0": _r(a0), "a1": _r(a1)}
    pts = []
    d = GCPnts_QuasiUniformDeflection(c, deflection, t0, t1)
    if d.IsDone() and d.NbPoints() >= 2:
        for i in range(1, d.NbPoints() + 1):
            p = d.Value(i)
            pts.append([_r(p.X()), _r(p.Y())])
        if len(pts) == 2:                       # 짧은 곡선이 두 점(현)만 남아 직선으로 바뀌지 않게 가운데 점을 넣는다
            p = c.Value((t0 + t1) / 2)
            pts.insert(1, [_r(p.X()), _r(p.Y())])
    else:
        pts = [[_r(p0.X()), _r(p0.Y())], [_r(p1.X()), _r(p1.Y())]]
    return {"type": "poly", "pts": pts}


def project(shape, view: str, tangent: bool = False, deflection: float = 0.05) -> Dict[str, List[dict]]:
    """솔리드(OCP TopoDS_Shape 또는 cadquery Shape/Workplane) → {"visible": [...], "hidden": [...]}."""
    shape = getattr(shape, "wrapped", shape)
    if hasattr(shape, "val"):
        shape = shape.val().wrapped
    toward, xdir = VIEWS[view]
    try:   # 접하는 면 사이 모서리(원을 호 둘로 만든 원통의 이음 등)를 매끈한 모서리로 표시해 접선 모서리처럼 뺀다
        from OCP.BRepLib import BRepLib
        BRepLib.EncodeRegularity_s(shape, 1e-6)
    except Exception:   # noqa: BLE001 - 표시 실패 시 그대로 투영
        pass
    algo = HLRBRep_Algo()
    algo.Add(shape)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*toward), gp_Dir(*xdir))))
    algo.Update()
    algo.Hide()
    h = HLRBRep_HLRToShape(algo)
    vis = [h.VCompound(), h.OutLineVCompound()] + ([h.Rg1LineVCompound()] if tangent else [])
    hid = [h.HCompound(), h.OutLineHCompound()] + ([h.Rg1LineHCompound()] if tangent else [])
    out = {"visible": [], "hidden": []}
    for key, comps in (("visible", vis), ("hidden", hid)):
        for comp in comps:
            for e in _edges(comp):
                it = edge_item(e, deflection)
                if it:
                    out[key].append(it)
    return out


def item_bbox(items: List[dict]) -> List[float]:
    """선 목록의 2D 외곽 상자 [x0, y0, x1, y1] (호는 끝점·사분점 포함)."""
    xs, ys = [], []
    for it in items:
        for x, y in item_points(it):
            xs.append(x)
            ys.append(y)
    if not xs:
        return [0.0, 0.0, 0.0, 0.0]
    return [min(xs), min(ys), max(xs), max(ys)]


def item_points(it: dict) -> List[tuple]:
    t = it["type"]
    if t == "line":
        p = it["p"]
        return [(p[0], p[1]), (p[2], p[3])]
    if t == "poly":
        return [tuple(p) for p in it["pts"]]
    cx, cy = it["c"]
    r = it["r"]
    if t == "circle":
        return [(cx - r, cy), (cx + r, cy), (cx, cy - r), (cx, cy + r)]
    a0, a1 = it["a0"], it["a1"]
    span = (a1 - a0) % 360.0 or 360.0
    angs = [a0, a0 + span] + [k * 90.0 for k in range(-4, 9) if 0 < (k * 90.0 - a0) % 360.0 < span]
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in angs]


def item_length(it: dict) -> float:
    t = it["type"]
    if t == "line":
        p = it["p"]
        return math.hypot(p[2] - p[0], p[3] - p[1])
    if t == "circle":
        return 2 * math.pi * it["r"]
    if t == "arc":
        return math.radians((it["a1"] - it["a0"]) % 360.0 or 360.0) * it["r"]
    pts = it["pts"]
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))


def shift(items: List[dict], dx: float, dy: float, s: float = 1.0) -> List[dict]:
    """선 목록을 s배 축척 후 (dx, dy) 이동."""
    out = []
    for it in items:
        t = it["type"]
        if t == "line":
            p = it["p"]
            out.append({"type": "line", "p": [p[0] * s + dx, p[1] * s + dy, p[2] * s + dx, p[3] * s + dy]})
        elif t == "poly":
            out.append({"type": "poly", "pts": [[x * s + dx, y * s + dy] for x, y in it["pts"]]})
        else:
            n = dict(it)
            n["c"] = [it["c"][0] * s + dx, it["c"][1] * s + dy]
            n["r"] = it["r"] * s
            out.append(n)
    return out


# ---- 정리: 옆에서 본 원(일직선 곡선) → 선분, 같은 직선 위 선분 합치기, 보이는 선과 겹친 숨은선 빼기 ----------
LTOL = 1e-4


def _collinear_poly(pts: List[list]) -> Optional[dict]:
    if len(pts) < 2:
        return None
    a, b = max(((p, q) for p in pts for q in pts), key=lambda pq: math.hypot(pq[0][0] - pq[1][0], pq[0][1] - pq[1][1]))
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    if L < TOL:
        return None
    for p in pts:
        if abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / L > LTOL:
            return None
    return {"type": "line", "p": [a[0], a[1], b[0], b[1]]}


def _line_key(p: List[float]):
    dx, dy = p[2] - p[0], p[3] - p[1]
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    if ux < -1e-9 or (abs(ux) <= 1e-9 and uy < 0):
        ux, uy = -ux, -uy
    off = -uy * p[0] + ux * p[1]                # 직선까지 원점 거리(부호 있음)
    t0, t1 = ux * p[0] + uy * p[1], ux * p[2] + uy * p[3]
    return (ux, uy, off), (min(t0, t1), max(t0, t1))


def _groups(lines: List[dict]) -> List[tuple]:
    groups: List[list] = []                     # [(ux, uy, off), [(t0, t1), ...]]
    for it in lines:
        (ux, uy, off), iv = _line_key(it["p"])
        for g in groups:
            gx, gy, go = g[0]
            if abs(gx * uy - gy * ux) < 1e-7 and abs(go - off) < LTOL:
                g[1].append(iv)
                break
        else:
            groups.append([(ux, uy, off), [iv]])
    return groups


def _union(ivs: List[tuple]) -> List[tuple]:
    out: List[list] = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1] + LTOL:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def _subtract(ivs: List[tuple], cut: List[tuple]) -> List[tuple]:
    res = []
    for a, b in ivs:
        segs = [(a, b)]
        for c0, c1 in cut:
            nxt = []
            for s0, s1 in segs:
                if c1 <= s0 + LTOL or c0 >= s1 - LTOL:
                    nxt.append((s0, s1))
                    continue
                if c0 > s0 + LTOL:
                    nxt.append((s0, c0))
                if c1 < s1 - LTOL:
                    nxt.append((c1, s1))
            segs = nxt
        res += segs
    return [s for s in res if s[1] - s[0] > LTOL]


def _line_from(key, t0: float, t1: float) -> dict:
    ux, uy, off = key
    nx, ny = -uy * off, ux * off
    return {"type": "line", "p": [_r(nx + ux * t0), _r(ny + uy * t0), _r(nx + ux * t1), _r(ny + uy * t1)]}


def _curve_key(it: dict) -> tuple:
    return (it["type"], round(it["c"][0], 4), round(it["c"][1], 4), round(it["r"], 4),
            round(it.get("a0", 0.0), 3), round(it.get("a1", 0.0), 3))


def _on_visible_round(it: dict, vis_curves: List[dict]) -> bool:
    """숨은 곡선(점열·호·원) 전체가 같은 원 위의 보이는 원·호들로 덮이는가.

    구멍끼리 만나는 곡선은 큰 구멍의 축 방향에서 보면 그 구멍의 원과 정확히 겹치지만 점열(poly)로 나온다.
    모델링 순서에 따라 같은 원이 보이는 쪽은 호 여러 개, 숨은 쪽은 원 하나로 나오기도 한다."""
    if it["type"] == "poly":
        pts = it["pts"]
        if len(pts) < 3:                        # 두 점은 원 위에 있어도 현(직선)일 수 있다
            return False
    else:
        a0 = it.get("a0", 0.0)
        span = (it["a1"] - a0) % 360.0 or 360.0 if it["type"] == "arc" else 360.0
        n = max(8, int(span))
        pts = [(it["c"][0] + it["r"] * math.cos(math.radians(a0 + span * i / n)),
                it["c"][1] + it["r"] * math.sin(math.radians(a0 + span * i / n))) for i in range(n + 1)]
    rounds: Dict[tuple, List[dict]] = {}
    for v in vis_curves:
        if v["type"] in ("circle", "arc"):
            rounds.setdefault((round(v["c"][0], 4), round(v["c"][1], 4), round(v["r"], 4)), []).append(v)
    for same in rounds.values():
        (cx, cy), r = same[0]["c"], same[0]["r"]
        if any(abs(math.hypot(x - cx, y - cy) - r) > LTOL for x, y in pts):
            continue
        slack = math.degrees(LTOL / r)

        def drawn(x: float, y: float) -> bool:
            a = _ang(cx, cy, x, y)
            return any(v["type"] == "circle" or
                       (a - v["a0"] + slack) % 360.0 <= ((v["a1"] - v["a0"]) % 360.0 or 360.0) + 2 * slack
                       for v in same)
        if all(drawn(x, y) for x, y in pts):
            return True
    return False


def clean(res: Dict[str, List[dict]]) -> Dict[str, List[dict]]:
    """project() 결과 정리. 선분은 같은 직선끼리 합치고, 숨은선 중 보이는 선과 겹친 부분은 뺀다."""
    split = {}
    for key in ("visible", "hidden"):
        lines, curves, seen = [], [], set()
        for it in res.get(key, []):
            if it["type"] == "poly":
                ln = _collinear_poly(it["pts"])
                it = ln or it
            if it["type"] == "line":
                lines.append(it)
            elif it["type"] in ("circle", "arc"):
                k = _curve_key(it)
                if k not in seen:
                    seen.add(k)
                    curves.append(it)
            else:
                curves.append(it)
        split[key] = (_groups(lines), curves)
    vis_groups, vis_curves = split["visible"]
    hid_groups, hid_curves = split["hidden"]
    out = {"visible": [], "hidden": []}
    vis_by_key = []
    for k, ivs in vis_groups:
        u = _union(ivs)
        vis_by_key.append((k, u))
        out["visible"] += [_line_from(k, a, b) for a, b in u]
    for k, ivs in hid_groups:
        u = _union(ivs)
        for vk, vu in vis_by_key:
            if abs(vk[0] * k[1] - vk[1] * k[0]) < 1e-7 and abs(vk[2] - k[2]) < LTOL:
                u = _subtract(u, vu)
        out["hidden"] += [_line_from(k, a, b) for a, b in u]
    vkeys = {_curve_key(c) for c in vis_curves if c["type"] != "poly"}
    out["visible"] += vis_curves
    out["hidden"] += [c for c in hid_curves if (c["type"] == "poly" or _curve_key(c) not in vkeys)
                      and not _on_visible_round(c, vis_curves)]
    return out


def project_clean(shape, view: str, tangent: bool = False) -> Dict[str, List[dict]]:
    return clean(project(shape, view, tangent))
