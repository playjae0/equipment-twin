"""도면 2D 기하: 끊긴·겹친 선 합치기, 호 → 원 재구성, 교점 분할 뒤 닫힌 외형(면) 찾기.

선분 {type: line, p: [x0, y0, x1, y1]}, 호 {type: arc, c: [x, y], r, a0, a1}(a0 → a1 반시계, 도),
원 {type: circle, c: [x, y], r}. 합친 결과는 원래 개체 번호를 `ids`에 남긴다.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

Pt = Tuple[float, float]
ANG_TOL = 1e-6          # 선 방향(라디안)
TWO_PI = 2 * math.pi


def tol_for(size: float) -> float:
    """도면 크기에 맞춘 거리 허용 오차."""
    return max(1e-6, 1e-5 * size)


# ---- 기본 ---------------------------------------------------------------------------------------------
def seg_bbox(s: dict) -> Tuple[float, float, float, float]:
    t = s["type"]
    if t == "line":
        x0, y0, x1, y1 = s["p"]
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)
    cx, cy = s["c"]
    r = s["r"]
    if t == "circle":
        return cx - r, cy - r, cx + r, cy + r
    pts = [arc_point(s, s["a0"]), arc_point(s, s["a1"])]
    a0, sw = s["a0"] % 360.0, sweep(s)
    for k in range(4):
        q = 90.0 * k
        if (q - a0) % 360.0 <= sw:
            pts.append(arc_point(s, q))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def bbox_union(boxes: Sequence[Tuple[float, float, float, float]]) -> Tuple[float, float, float, float]:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def sweep(a: dict) -> float:
    s = (a["a1"] - a["a0"]) % 360.0
    return 360.0 if s < 1e-9 and a["type"] == "circle" else s


def arc_point(a: dict, deg: float) -> Pt:
    t = math.radians(deg)
    return a["c"][0] + a["r"] * math.cos(t), a["c"][1] + a["r"] * math.sin(t)


def seg_length(s: dict) -> float:
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        return math.hypot(x1 - x0, y1 - y0)
    if s["type"] == "circle":
        return TWO_PI * s["r"]
    return math.radians(sweep(s)) * s["r"]


def is_axis_line(s: dict, tol_deg: float = 0.01) -> bool:
    if s["type"] != "line":
        return False
    x0, y0, x1, y1 = s["p"]
    a = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 90.0
    return a < tol_deg or a > 90.0 - tol_deg


# ---- 합치기 -------------------------------------------------------------------------------------------
def _groups(vals: List[Tuple[float, int]], tol: float) -> List[List[int]]:
    vals = sorted(vals)
    out: List[List[int]] = []
    last = None
    for v, i in vals:
        if last is None or v - last > tol:
            out.append([])
        out[-1].append(i)
        last = v
    return out


def merge_lines(lines: List[dict], tol: float) -> List[dict]:
    """같은 직선 위에서 닿거나 겹치는 선분을 하나로. 결과 선분의 끝점은 원래 끝점 중 양 끝."""
    info = []
    for i, s in enumerate(lines):
        x0, y0, x1, y1 = s["p"]
        th = math.atan2(y1 - y0, x1 - x0) % math.pi
        if math.pi - th < ANG_TOL:
            th = 0.0
        info.append(th)
    out = []
    for g in _groups([(th, i) for i, th in enumerate(info)], ANG_TOL):
        th = sum(info[i] for i in g) / len(g)
        c, s_ = math.cos(th), math.sin(th)
        offs = []
        for i in g:
            x0, y0, x1, y1 = lines[i]["p"]
            offs.append((-s_ * (x0 + x1) / 2 + c * (y0 + y1) / 2, i))
        for h in _groups(offs, tol):
            iv = []
            for i in h:
                x0, y0, x1, y1 = lines[i]["p"]
                ta, tb = c * x0 + s_ * y0, c * x1 + s_ * y1
                pa, pb = (x0, y0), (x1, y1)
                if ta > tb:
                    ta, tb, pa, pb = tb, ta, pb, pa
                iv.append((ta, tb, pa, pb, i))
            iv.sort()
            cur = None
            for ta, tb, pa, pb, i in iv:
                if cur is not None and ta <= cur[1] + tol:
                    if tb > cur[1]:
                        cur[1], cur[3] = tb, pb
                    cur[4].append(i)
                else:
                    if cur is not None:
                        out.append(cur)
                    cur = [ta, tb, pa, pb, [i]]
            if cur is not None:
                out.append(cur)
    res = []
    for ta, tb, pa, pb, idx in out:
        ids = []
        for i in idx:
            ids += lines[i].get("ids", [])
        res.append({"type": "line", "p": [pa[0], pa[1], pb[0], pb[1]], "ids": ids})
    return res


def merge_arcs(arcs: List[dict], tol: float) -> List[dict]:
    """같은 중심·반지름 호·원을 각도 구간으로 합침. 360도를 덮으면 원."""
    keyed = defaultdict(list)
    xs = _groups([(a["c"][0], i) for i, a in enumerate(arcs)], tol)
    for gx in xs:
        for gy in _groups([(arcs[i]["c"][1], i) for i in gx], tol):
            for gr in _groups([(arcs[i]["r"], i) for i in gy], tol):
                keyed[len(keyed)] = gr
    res = []
    for g in keyed.values():
        cx = sum(arcs[i]["c"][0] for i in g) / len(g)
        cy = sum(arcs[i]["c"][1] for i in g) / len(g)
        r = sum(arcs[i]["r"] for i in g) / len(g)
        ids = []
        iv = []
        full = False
        for i in g:
            a = arcs[i]
            ids += a.get("ids", [])
            if a["type"] == "circle":
                full = True
                continue
            a0 = a["a0"] % 360.0
            sw = sweep(a)
            if a0 + sw > 360.0:
                iv.append((a0, 360.0))
                iv.append((0.0, a0 + sw - 360.0))
            else:
                iv.append((a0, a0 + sw))
        atol = math.degrees(tol / max(r, 1e-9)) + 1e-7
        merged: List[List[float]] = []
        for lo, hi in sorted(iv):
            if merged and lo <= merged[-1][1] + atol:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        if full or (merged and merged[0][0] <= atol and merged[-1][1] >= 360.0 - atol and
                    sum(h - l for l, h in merged) >= 360.0 - atol * (len(merged) + 1) and
                    all(merged[k + 1][0] - merged[k][1] <= atol for k in range(len(merged) - 1))):
            res.append({"type": "circle", "c": [cx, cy], "r": r, "ids": ids})
            continue
        if len(merged) > 1 and merged[0][0] <= atol and merged[-1][1] >= 360.0 - atol:
            last = merged.pop()
            merged[0] = [last[0] - 360.0, merged[0][1]]
        for lo, hi in merged:
            res.append({"type": "arc", "c": [cx, cy], "r": r, "a0": lo % 360.0, "a1": hi % 360.0, "ids": ids})
    return res


def merge(segs: List[dict], tol: float) -> List[dict]:
    lines = [s for s in segs if s["type"] == "line"]
    arcs = [s for s in segs if s["type"] in ("arc", "circle")]
    return merge_lines(lines, tol) + merge_arcs(arcs, tol)


# ---- 교점 ---------------------------------------------------------------------------------------------
def _in_arc(a: dict, deg: float, atol: float) -> Optional[float]:
    """호 위 각도면 a0에서 잰 각(도), 아니면 None."""
    d = (deg - a["a0"]) % 360.0
    sw = sweep(a)
    if d <= sw + atol:
        return min(d, sw)
    if d >= 360.0 - atol:
        return 0.0
    return None


def _line_line(s: dict, t: dict, tol: float) -> List[Tuple[float, float]]:
    """(s의 매개 0~1, t의 매개 0~1) 목록. 평행·겹침이면 서로의 끝점이 상대 위에 있을 때."""
    x0, y0, x1, y1 = s["p"]
    u0, v0, u1, v1 = t["p"]
    dx, dy, ex, ey = x1 - x0, y1 - y0, u1 - u0, v1 - v0
    ls, lt = math.hypot(dx, dy), math.hypot(ex, ey)
    den = dx * ey - dy * ex
    if abs(den) < 1e-12 * ls * lt:
        out = []
        for (px, py), on in (((u0, v0), "t0"), ((u1, v1), "t1")):
            a = ((px - x0) * dx + (py - y0) * dy) / (ls * ls)
            if abs((px - x0) * dy - (py - y0) * dx) / ls <= tol and -tol / ls <= a <= 1 + tol / ls:
                out.append((min(max(a, 0.0), 1.0), 0.0 if on == "t0" else 1.0))
        for (px, py), on in (((x0, y0), 0.0), ((x1, y1), 1.0)):
            b = ((px - u0) * ex + (py - v0) * ey) / (lt * lt)
            if abs((px - u0) * ey - (py - v0) * ex) / lt <= tol and -tol / lt <= b <= 1 + tol / lt:
                out.append((on, min(max(b, 0.0), 1.0)))
        return out
    a = ((u0 - x0) * ey - (v0 - y0) * ex) / den
    b = ((u0 - x0) * dy - (v0 - y0) * dx) / den
    if -tol / ls <= a <= 1 + tol / ls and -tol / lt <= b <= 1 + tol / lt:
        return [(min(max(a, 0.0), 1.0), min(max(b, 0.0), 1.0))]
    return []


def _line_circle_pts(s: dict, c: Pt, r: float, tol: float) -> List[Tuple[float, Pt]]:
    x0, y0, x1, y1 = s["p"]
    dx, dy = x1 - x0, y1 - y0
    fx, fy = x0 - c[0], y0 - c[1]
    A = dx * dx + dy * dy
    B = 2 * (fx * dx + fy * dy)
    C = fx * fx + fy * fy - r * r
    disc = B * B - 4 * A * C
    L = math.sqrt(A)
    # 접할 때: 원 중심에서 직선까지 거리가 r ± tol
    dist = abs(fx * dy - fy * dx) / L
    if disc < 0:
        if abs(dist - r) > tol:
            return []
        disc = 0.0
    sq = math.sqrt(disc)
    out = []
    for a in {(-B - sq) / (2 * A), (-B + sq) / (2 * A)}:
        if -tol / L <= a <= 1 + tol / L:
            a = min(max(a, 0.0), 1.0)
            out.append((a, (x0 + dx * a, y0 + dy * a)))
    return out


def _circle_circle_pts(c1: Pt, r1: float, c2: Pt, r2: float, tol: float) -> List[Pt]:
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    d = math.hypot(dx, dy)
    if d < tol or d > r1 + r2 + tol or d < abs(r1 - r2) - tol:
        return []
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h2 = r1 * r1 - a * a
    h = math.sqrt(max(h2, 0.0))
    mx, my = c1[0] + a * dx / d, c1[1] + a * dy / d
    if h < tol:
        return [(mx, my)]
    return [(mx + h * dy / d, my - h * dx / d), (mx - h * dy / d, my + h * dx / d)]


def _ang(c: Pt, p: Pt) -> float:
    return math.degrees(math.atan2(p[1] - c[1], p[0] - c[0])) % 360.0


def split_params(segs: List[dict], tol: float) -> List[List[float]]:
    """선분은 0~1 매개, 호는 a0에서 잰 각(도)으로, 각 기하를 나눌 위치."""
    n = len(segs)
    cuts: List[List[float]] = [[] for _ in range(n)]
    boxes = [seg_bbox(s) for s in segs]
    order = sorted(range(n), key=lambda i: boxes[i][0])
    for oi, i in enumerate(order):
        bi = boxes[i]
        for j in order[oi + 1:]:
            bj = boxes[j]
            if bj[0] > bi[2] + tol:
                break
            if bj[1] > bi[3] + tol or bj[3] < bi[1] - tol:
                continue
            s, t = segs[i], segs[j]
            if s["type"] == "line" and t["type"] == "line":
                for a, b in _line_line(s, t, tol):
                    cuts[i].append(a)
                    cuts[j].append(b)
                continue
            if s["type"] == "line" or t["type"] == "line":
                li, ai = (i, j) if s["type"] == "line" else (j, i)
                ln, ar = segs[li], segs[ai]
                atol = math.degrees(tol / ar["r"])
                for a, p in _line_circle_pts(ln, ar["c"], ar["r"], tol):
                    d = _in_arc(ar, _ang(ar["c"], p), atol)
                    if d is not None:
                        cuts[li].append(a)
                        cuts[ai].append(d)
                continue
            for p in _circle_circle_pts(s["c"], s["r"], t["c"], t["r"], tol):
                da = _in_arc(s, _ang(s["c"], p), math.degrees(tol / s["r"]))
                db = _in_arc(t, _ang(t["c"], p), math.degrees(tol / t["r"]))
                if da is not None and db is not None:
                    cuts[i].append(da)
                    cuts[j].append(db)
    return cuts


# ---- 면 찾기 ------------------------------------------------------------------------------------------
class _Nodes:
    def __init__(self, tol: float):
        self.tol = tol
        self.cell = max(tol * 4, 1e-9)
        self.grid: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        self.pts: List[Pt] = []

    def get(self, p: Pt) -> int:
        gx, gy = int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))
        for ix in (gx - 1, gx, gx + 1):
            for iy in (gy - 1, gy, gy + 1):
                for k in self.grid.get((ix, iy), ()):
                    q = self.pts[k]
                    if abs(q[0] - p[0]) <= self.tol and abs(q[1] - p[1]) <= self.tol:
                        return k
        self.pts.append(p)
        self.grid[(gx, gy)].append(len(self.pts) - 1)
        return len(self.pts) - 1


def _pieces(segs: List[dict], tol: float):
    """교점에서 나눈 조각: (시작 점, 끝 점, 조각 기하). 원은 반원 두 개로 먼저 나눈다."""
    base = []
    for s in segs:
        if s["type"] == "circle":
            base.append({"type": "arc", "c": s["c"], "r": s["r"], "a0": 0.0, "a1": 180.0, "ids": s.get("ids", [])})
            base.append({"type": "arc", "c": s["c"], "r": s["r"], "a0": 180.0, "a1": 360.0,
                         "ids": s.get("ids", [])})
        else:
            base.append(s)
    cuts = split_params(base, tol)
    out = []
    for s, cs in zip(base, cuts):
        if s["type"] == "line":
            x0, y0, x1, y1 = s["p"]
            ts = sorted(set([0.0, 1.0] + [c for c in cs if 0.0 < c < 1.0]))
            L = math.hypot(x1 - x0, y1 - y0)
            for a, b in zip(ts, ts[1:]):
                if (b - a) * L <= tol:
                    continue
                pa = (x0 + (x1 - x0) * a, y0 + (y1 - y0) * a)
                pb = (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)
                out.append({"type": "line", "p": [pa[0], pa[1], pb[0], pb[1]], "ids": s.get("ids", [])})
        else:
            sw = sweep(s)
            ds = sorted(set([0.0, sw] + [c for c in cs if 0.0 < c < sw]))
            for a, b in zip(ds, ds[1:]):
                if math.radians(b - a) * s["r"] <= tol:
                    continue
                out.append({"type": "arc", "c": s["c"], "r": s["r"], "a0": (s["a0"] + a) % 360.0,
                            "a1": (s["a0"] + b) % 360.0, "ids": s.get("ids", [])})
    return out


def _ends(p: dict) -> Tuple[Pt, Pt]:
    if p["type"] == "line":
        x0, y0, x1, y1 = p["p"]
        return (x0, y0), (x1, y1)
    return arc_point(p, p["a0"]), arc_point(p, p["a0"] + sweep(p))


def _near(p: dict, forward: bool, frac: float = 0.01) -> Pt:
    if p["type"] == "line":
        x0, y0, x1, y1 = p["p"]
        f = frac if forward else 1 - frac
        return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
    sw = sweep(p)
    return arc_point(p, p["a0"] + (sw * frac if forward else sw * (1 - frac)))


def _sample(p: dict, forward: bool, n_arc: int = 24) -> List[Pt]:
    """조각을 진행 방향 점 열로(끝점 제외)."""
    if p["type"] == "line":
        x0, y0, x1, y1 = p["p"]
        return [(x0, y0)] if forward else [(x1, y1)]
    sw = sweep(p)
    k = max(2, int(math.ceil(n_arc * sw / 360.0)))
    ds = [sw * i / k for i in range(k)]
    if not forward:
        ds = [sw - d for d in ds]
    return [arc_point(p, p["a0"] + d) for d in ds]


def polygon_area(pts: Sequence[Pt]) -> float:
    a = 0.0
    for (x0, y0), (x1, y1) in zip(pts, list(pts[1:]) + [pts[0]]):
        a += x0 * y1 - x1 * y0
    return a / 2


def point_in_poly(p: Pt, pts: Sequence[Pt]) -> bool:
    x, y = p
    inside = False
    n = len(pts)
    for k in range(n):
        x0, y0 = pts[k]
        x1, y1 = pts[(k + 1) % n]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def faces(segs: List[dict], tol: float) -> Dict[str, List[dict]]:
    """닫힌 외형. faces = 가장 작은 닫힌 영역(반시계, 넓이 +), outers = 연결 덩어리마다 바깥 경계(반시계로 뒤집음).

    각 외형: {segs: [진행 순서 조각, 호는 ccw 표시], area, pts(표본 다각형), ids}.
    """
    pcs = _pieces(segs, tol)
    nodes = _Nodes(tol)
    edges = []
    seen = set()
    for p in pcs:
        a, b = _ends(p)
        u, v = nodes.get(a), nodes.get(b)
        if u == v:
            continue
        m = _near(p, True, 0.5)
        key = (min(u, v), max(u, v), round(m[0] / (tol * 10)), round(m[1] / (tol * 10)))
        if key in seen:
            continue
        seen.add(key)
        edges.append((u, v, p))
    # 끝이 열린 선(차수 1) 반복 제거
    alive = [True] * len(edges)
    deg = defaultdict(int)
    for u, v, _ in edges:
        deg[u] += 1
        deg[v] += 1
    changed = True
    while changed:
        changed = False
        for k, (u, v, _) in enumerate(edges):
            if alive[k] and (deg[u] < 2 or deg[v] < 2):
                alive[k] = False
                deg[u] -= 1
                deg[v] -= 1
                changed = True
    out_h = defaultdict(list)    # node → [(angle, half-edge id)]
    halves = []                  # (from, to, edge idx, forward)
    for k, (u, v, p) in enumerate(edges):
        if not alive[k]:
            continue
        for fr, to, fw in ((u, v, True), (v, u, False)):
            q = _near(p, fw)
            o = nodes.pts[fr]
            ang = math.atan2(q[1] - o[1], q[0] - o[0])
            halves.append((fr, to, k, fw))
            out_h[fr].append((ang, len(halves) - 1))
    pos = {}
    for n_, lst in out_h.items():
        lst.sort()
        for i, (_, h) in enumerate(lst):
            pos[h] = (n_, i)
    twin = {}
    idx = {}
    for h, (fr, to, k, fw) in enumerate(halves):
        idx[(k, fw)] = h
    for h, (fr, to, k, fw) in enumerate(halves):
        twin[h] = idx[(k, not fw)]
    used = [False] * len(halves)
    res_f, res_o = [], []
    for h0 in range(len(halves)):
        if used[h0]:
            continue
        loop = []
        h = h0
        guard = 0
        while not used[h] and guard < len(halves) + 1:
            used[h] = True
            loop.append(h)
            t = twin[h]
            n_, i = pos[t]
            lst = out_h[n_]
            h = lst[(i - 1) % len(lst)][1]
            guard += 1
        pts: List[Pt] = []
        out_segs = []
        ids = []
        for hh in loop:
            fr, to, k, fw = halves[hh]
            p = edges[k][2]
            pts += _sample(p, fw)
            ids += p.get("ids", [])
            out_segs.append(_directed(p, fw))
        if len(pts) < 3:
            continue
        area = polygon_area(pts)
        item = {"segs": out_segs, "area": area, "pts": pts, "ids": sorted(set(ids))}
        if area > tol * tol:
            res_f.append(item)
        elif area < -tol * tol:
            item = {"segs": [_reverse(s) for s in reversed(out_segs)], "area": -area, "pts": pts[::-1],
                    "ids": item["ids"]}
            res_o.append(item)
    return {"faces": res_f, "outers": res_o}


def _directed(p: dict, forward: bool) -> dict:
    if p["type"] == "line":
        x0, y0, x1, y1 = p["p"]
        return {"type": "line", "p": [x0, y0, x1, y1] if forward else [x1, y1, x0, y0]}
    a1 = (p["a0"] + sweep(p)) % 360.0
    if forward:
        return {"type": "arc", "c": list(p["c"]), "r": p["r"], "a0": p["a0"], "a1": a1, "ccw": True}
    return {"type": "arc", "c": list(p["c"]), "r": p["r"], "a0": a1, "a1": p["a0"], "ccw": False}


def _reverse(s: dict) -> dict:
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        return {"type": "line", "p": [x1, y1, x0, y0]}
    return {"type": "arc", "c": s["c"], "r": s["r"], "a0": s["a1"], "a1": s["a0"], "ccw": not s["ccw"]}


def exact_area(segs: List[dict]) -> float:
    """진행 순서 조각(선·호, 호는 ccw 표시)의 넓이(그린 정리). 반시계면 +."""
    a = 0.0
    for s in segs:
        if s["type"] == "line":
            x0, y0, x1, y1 = s["p"]
            a += x0 * y1 - x1 * y0
            continue
        (cx, cy), r = s["c"], s["r"]
        if s["type"] == "circle":
            a += 2 * r * r * math.pi
            continue
        sw = math.radians((s["a1"] - s["a0"]) % 360.0 if s.get("ccw", True) else (s["a0"] - s["a1"]) % 360.0)
        t0 = math.radians(s["a0"])
        t1 = t0 + (sw if s.get("ccw", True) else -sw)
        a += r * (cx * (math.sin(t1) - math.sin(t0)) - cy * (math.cos(t1) - math.cos(t0))) + r * r * (t1 - t0)
    return a / 2


def loops(segs: List[dict], tol: float) -> List[dict]:
    """닫힌 외형 목록과 포함 관계.

    kind "face": 선으로 둘러싸인 가장 작은 영역. kind "outer": 이어진 선 덩어리의 바깥 경계(덩어리가 면 하나면 생략).
    parent: 이 외형을 안에 품는 가장 작은 다른 외형의 번호(없으면 None). 결과는 넓이 큰 순.
    """
    fs = faces(segs, tol)
    items = []
    face_keys = set()
    for f in fs["faces"]:
        k = (round(exact_area(f["segs"]) / (tol * tol * 100)), tuple(f["ids"]))
        face_keys.add(k)
        items.append(dict(f, kind="face", area=exact_area(f["segs"])))
    for o in fs["outers"]:
        ar = exact_area(o["segs"])
        k = (round(ar / (tol * tol * 100)), tuple(o["ids"]))
        if k in face_keys:
            continue
        items.append(dict(o, kind="outer", area=ar))
    items.sort(key=lambda x: -x["area"])
    for i, it in enumerate(items):
        it["bbox"] = bbox_union([seg_bbox(_undirected(s)) for s in it["segs"]])
        it["parent"] = None
    for i, it in enumerate(items):
        probe = it["pts"][0]
        best = None
        for j in range(i):
            o = items[j]
            if o["area"] <= it["area"] + tol * tol or not _bbox_in(it["bbox"], o["bbox"], tol):
                continue
            if o["kind"] == "outer" and _shares(o, it):
                continue
            mid = _inner_probe(it, tol)
            if point_in_poly(mid if mid else probe, o["pts"]) and (best is None or o["area"] < items[best]["area"]):
                best = j
        it["parent"] = best
    for i, it in enumerate(items):
        it["id"] = i
        it["in_outer"] = None
        if it["kind"] == "face":
            for j in range(i):
                o = items[j]
                if o["kind"] == "outer" and _shares(o, it) and _bbox_in(it["bbox"], o["bbox"], tol):
                    it["in_outer"] = j
                    break
    return items


def _undirected(s: dict) -> dict:
    if s["type"] == "arc" and not s.get("ccw", True):
        return {"type": "arc", "c": s["c"], "r": s["r"], "a0": s["a1"], "a1": s["a0"]}
    return s


def _bbox_in(a, b, tol) -> bool:
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def _shares(o: dict, it: dict) -> bool:
    return bool(set(o["ids"]) & set(it["ids"])) and it["kind"] == "face"


def _inner_probe(it: dict, tol: float) -> Optional[Pt]:
    """외형 경계 위가 아닌, 바로 안쪽 점(첫 조각 중점에서 왼쪽으로 조금)."""
    s = it["segs"][0]
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        d = max(tol * 10, 1e-4 * L)
        return mx - (y1 - y0) / L * d, my + (x1 - x0) / L * d
    return None
