"""세트 A(문서 08 10.1): 단품 진단 mock. 종류 9 × seed → DXF + 정답 glb + 정답 계획(의미형) + 틀린 계획.

정답 계획은 번호(L·C·D)를 모르는 '의미형'으로 적고(뷰, 원 중심·지름), resolve_plan()이 S0 번호 체계에 맞춰
번호 계획(plan.json)으로 바꾼다. 그래서 S0이 번호를 어떻게 매기든 정답이 흔들리지 않는다.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import ezdxf
import numpy as np
import shapely
import trimesh
from ezdxf import bbox
from shapely.geometry import Polygon

SET_A_VERSION = "set-a-1.1"
KINDS = ["cone", "frustum", "tube", "shaft", "plate", "blade", "flange", "grooved_shaft", "bracket"]
OV = {"dimtxt": 3.5, "dimasz": 3, "dimdec": 2, "dimzin": 8, "dimlfac": 1}
MATS = ["S45C", "SUS304", "SCM440", "A6061-T6", "SKD11", "C1100"]


class Ctx:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)

    def pick(self, lo, hi, step):
        n = max(0, int(round((hi - lo) / step)))
        return lo + step * self.rng.randint(0, n)


# 정답 형상 ----------------------------------------------------------------------
def ring_xy(cx, cy, r, n=96):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def prism(poly: Polygon, z0: float, z1: float) -> trimesh.Trimesh:
    tris = shapely.constrained_delaunay_triangles(poly)
    V, F = [], []

    def add(p):
        V.append(p)
        return len(V) - 1
    for t in tris.geoms:
        c = list(t.exterior.coords)[:3]
        F.append([add((x, y, z1)) for x, y in c])
        F.append([add((x, y, z0)) for x, y in c][::-1])
    for ring in [poly.exterior] + list(poly.interiors):
        pts = list(ring.coords)[:-1]
        for i in range(len(pts)):
            p, q = pts[i], pts[(i + 1) % len(pts)]
            a, b, c, d = add((p[0], p[1], z0)), add((q[0], q[1], z0)), add((q[0], q[1], z1)), add((p[0], p[1], z1))
            F.append([a, b, c])
            F.append([a, c, d])
    m = trimesh.Trimesh(np.array(V, float), np.array(F), process=True)
    m.merge_vertices()
    m.fix_normals()
    return m


def to_origin(m):
    m.apply_translation(-m.bounds[0])
    return m


def rot_z_to_x(m):
    m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    return m


def revolve_x(prof) -> trimesh.Trimesh:
    """prof = [[r, x], ...] (Z축 회전 후 X축으로)."""
    m = trimesh.creation.revolve(np.array(prof, float), sections=128)
    return to_origin(rot_z_to_x(m))


# 도면 --------------------------------------------------------------------------
class Dwg:
    def __init__(self, cx: Ctx, ext):
        self.doc = ezdxf.new("R2018", setup=True)
        self.doc.header["$INSUNITS"] = 4
        self.doc.header["$MEASUREMENT"] = 1
        self.doc.header["$LTSCALE"] = 0.5
        for name, lt, col in [("OUTLINE", "CONTINUOUS", 7), ("HIDDEN", "HIDDEN", 2), ("CENTER", "CENTER", 1),
                              ("DIM", "CONTINUOUS", 3), ("TEXT", "CONTINUOUS", 7)]:
            self.doc.layers.add(name, linetype=lt, color=col)
        self.msp = self.doc.modelspace()
        self.X, self.Y, self.Z = ext
        self.gap = cx.pick(40, 60, 5)
        self.views = set()
        self.vbox: Dict[str, List[float]] = {}     # 정답 뷰 상자(도면 좌표, 외형·숨은선만)

    def _grow(self, v, x0, y0, x1, y1):
        b = self.vbox.setdefault(VIEW_NAME.get(v, v), [x0, y0, x1, y1])
        b[:] = [min(b[0], x0), min(b[1], y0), max(b[2], x1), max(b[3], y1)]

    def tr(self, v, p):
        self.views.add(v)
        a, b = p
        if v == "front":
            return (a, b)
        if v == "top":
            return (a, b + self.Z + self.gap)
        return (a + self.X + self.gap, b)

    def line(self, v, p, q, layer="OUTLINE"):
        a, b = self.tr(v, p), self.tr(v, q)
        if layer in ("OUTLINE", "HIDDEN"):
            self._grow(v, min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        self.msp.add_line(a, b, dxfattribs={"layer": layer})

    def rect(self, v, x0, y0, x1, y1, layer="OUTLINE"):
        for p, q in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
            self.line(v, p, q, layer)

    def poly(self, v, pts, layer="OUTLINE"):
        for i in range(len(pts)):
            self.line(v, pts[i], pts[(i + 1) % len(pts)], layer)

    def circle(self, v, c, r, layer="OUTLINE"):
        x, y = self.tr(v, c)
        if layer in ("OUTLINE", "HIDDEN"):
            self._grow(v, x - r, y - r, x + r, y + r)
        self.msp.add_circle((x, y), r, dxfattribs={"layer": layer})

    def cmark(self, v, c, r, ext=3):
        x, y = c
        self.line(v, (x - r - ext, y), (x + r + ext, y), "CENTER")
        self.line(v, (x, y - r - ext), (x, y + r + ext), "CENTER")

    def hidden_v(self, v, x, y0, y1):
        self.line(v, (x, y0), (x, y1), "HIDDEN")

    def hidden_h(self, v, y, x0, x1):
        self.line(v, (x0, y), (x1, y), "HIDDEN")

    def hdim(self, v, p1, p2, base_y):
        self.msp.add_linear_dim(base=self.tr(v, (p1[0], base_y)), p1=self.tr(v, p1), p2=self.tr(v, p2), angle=0,
                                dimstyle="EZDXF", override=OV, dxfattribs={"layer": "DIM"}).render()

    def vdim(self, v, p1, p2, base_x):
        self.msp.add_linear_dim(base=self.tr(v, (base_x, p1[1])), p1=self.tr(v, p1), p2=self.tr(v, p2), angle=90,
                                dimstyle="EZDXF", override=OV, dxfattribs={"layer": "DIM"}).render()

    def ddim(self, v, c, r, angle=45):
        self.msp.add_diameter_dim(center=self.tr(v, c), radius=r, angle=angle, dimstyle="EZDXF", override=OV,
                                  dxfattribs={"layer": "DIM"}).render()

    def finish(self, pid, mat, path):
        e = bbox.extents(self.msp)
        x0, y0 = e.extmin.x - 20, e.extmin.y - 50
        x1, y1 = max(e.extmax.x + 20, x0 + 190), e.extmax.y + 20
        a = {"layer": "TEXT"}
        for p, q in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
            self.msp.add_line(p, q, dxfattribs=a)
        tx0, ty1 = x1 - 120, y0 + 30
        for p, q in [((tx0, y0), (tx0, ty1)), ((tx0, ty1), (x1, ty1)), ((tx0, y0 + 15), (x1, y0 + 15))]:
            self.msp.add_line(p, q, dxfattribs=a)
        self.msp.add_text(f"DWG-{pid}", height=5, dxfattribs=a).set_placement((tx0 + 4, y0 + 19))
        self.msp.add_text(f"MATERIAL: {mat}", height=3.5, dxfattribs=a).set_placement((tx0 + 4, y0 + 9.5))
        self.msp.add_text("SCALE 1:1   UNITS: mm   THIRD ANGLE PROJECTION", height=2.5,
                          dxfattribs=a).set_placement((tx0 + 4, y0 + 3.5))
        self.doc.saveas(path)
        rnd = lambda b: [round(float(v), 3) for v in b]
        regs = [{"kind": "view", "view": v, "box": rnd(b)} for v, b in sorted(self.vbox.items())]
        regs.append({"kind": "frame", "view": None, "box": rnd([x0, y0, x1, y1])})
        regs.append({"kind": "title_block", "view": None, "box": rnd([tx0, y0, x1, ty1])})
        return regs


# 의미형 계획 도우미 ----------------------------------------------------------------
def H(view, c, r):
    return {"view": view, "c": [float(c[0]), float(c[1])], "r": float(r)}


def plan1(kind, axis=None, outline=None, features=None):
    base = {"kind": kind}
    if axis:
        base["axis"] = axis
    if outline:
        base["outline"] = {"view": outline}
    return {"parts": [{"name": "part", "base": base, "features": features or []}]}


# 부품 ---------------------------------------------------------------------------
def part_cone(cx):
    D = cx.pick(60, 120, 10)
    Hh = cx.pick(80, 150, 10)
    R = D / 2
    d = Dwg(cx, (D, D, Hh))
    d.line("front", (0, 0), (D, 0))
    d.line("front", (0, 0), (R, Hh))
    d.line("front", (D, 0), (R, Hh))
    d.line("front", (R, -5), (R, Hh + 5), "CENTER")
    d.circle("top", (R, R), R)
    d.cmark("top", (R, R), R)
    d.hdim("front", (0, 0), (D, 0), -15)
    d.vdim("front", (D, 0), (R, Hh), D + 15)
    d.ddim("top", (R, R), R, 45)
    m = to_origin(trimesh.creation.cone(R, Hh, sections=128))
    truth = {"kind": "cone", "params": {"base_diameter": D, "height": Hh}, "axis": "Z"}
    oracle = plan1("cone", "Z")
    wrong = {"hull": plan1("hull"), "cylinder": plan1("cylinder", "Z"), "cone_X": plan1("cone", "X")}
    return d, m, truth, oracle, wrong


def part_frustum(cx):
    D = cx.pick(30, 60, 5)
    dmin = max(10, int(math.ceil(D * 0.4 / 5) * 5))
    dmax = int(math.floor(D * 0.7 / 5) * 5)
    dd = cx.pick(dmin, max(dmin, dmax), 5)
    Lc = cx.pick(10, 25, 5)
    L = cx.pick(80, 140, 10)
    R, r = D / 2, dd / 2
    d = Dwg(cx, (L, D, D))
    f = "front"
    d.line(f, (0, 0), (Lc, 0))
    d.line(f, (0, D), (Lc, D))
    d.line(f, (0, 0), (0, D))
    d.line(f, (Lc, 0), (Lc, D))
    d.line(f, (Lc, 0), (L, R - r))
    d.line(f, (Lc, D), (L, R + r))
    d.line(f, (L, R - r), (L, R + r))
    d.line(f, (-5, R), (L + 5, R), "CENTER")
    d.circle("side", (R, R), R)
    d.circle("side", (R, R), r)
    d.cmark("side", (R, R), R)
    d.hdim(f, (0, 0), (L, R - r), -15)
    d.hdim(f, (0, D), (Lc, D), D + 12)
    d.vdim(f, (0, 0), (0, D), -15)
    d.vdim(f, (L, R - r), (L, R + r), L + 15)
    d.ddim("side", (R, R), r, 30)
    m = revolve_x([[0, 0], [R, 0], [R, Lc], [r, L], [0, L]])
    truth = {"kind": "frustum_pin", "params": {"large_diameter": D, "small_diameter": dd, "cyl_length": Lc,
                                               "total_length": L}, "axis": "X"}
    oracle = plan1("lathe", "X", "front")
    wrong = {"hull": plan1("hull"), "cylinder": plan1("cylinder", "X"), "cone": plan1("cone", "X")}
    return d, m, truth, oracle, wrong


def part_tube(cx):
    OD = cx.pick(40, 100, 10)
    wall = cx.pick(5, 15, 5)
    if OD - 2 * wall < 15:
        wall = 5
    ID = OD - 2 * wall
    L = cx.pick(30, 120, 10)
    Ro, Ri = OD / 2, ID / 2
    d = Dwg(cx, (OD, OD, L))
    d.rect("front", 0, 0, OD, L)
    d.hidden_v("front", Ro - Ri, 0, L)
    d.hidden_v("front", Ro + Ri, 0, L)
    d.line("front", (Ro, -5), (Ro, L + 5), "CENTER")
    d.circle("top", (Ro, Ro), Ro)
    d.circle("top", (Ro, Ro), Ri)
    d.cmark("top", (Ro, Ro), Ro)
    d.hdim("front", (0, 0), (OD, 0), -15)
    d.vdim("front", (OD, 0), (OD, L), OD + 15)
    d.hdim("front", (Ro - Ri, L), (Ro + Ri, L), L + 12)
    d.ddim("top", (Ro, Ro), Ro, 45)
    d.ddim("top", (Ro, Ro), Ri, 135)
    m = to_origin(trimesh.creation.annulus(Ri, Ro, L, sections=128))
    truth = {"kind": "tube", "params": {"outer_diameter": OD, "inner_diameter": ID, "length": L}, "axis": "Z"}
    oracle = plan1("cylinder", "Z", features=[{"kind": "bore", "circle": H("top", (Ro, Ro), Ri), "through": True}])
    wrong = {"solid": plan1("cylinder", "Z"), "hull": plan1("hull"),
             "prism_hole": {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Z", "outline": {"view": "top"}},
                                       "features": [{"kind": "hole", "circles": [H("top", (Ro, Ro), Ri)]}]}]}}
    # prism+구멍은 같은 관을 만든다(정답과 같은 부피) → 오답이 아니라 '다른 정답'
    wrong_equiv = {"prism_hole"}
    return d, m, truth, oracle, wrong, wrong_equiv


def _shaft_side(d, Rm, dias, c):
    rl = dias[-1] / 2
    d.circle("side", (Rm, Rm), rl)
    if c:
        d.circle("side", (Rm, Rm), rl - c)
    run = rl
    for i in range(len(dias) - 2, -1, -1):
        r = dias[i] / 2
        if r > run + 1e-9:
            d.circle("side", (Rm, Rm), r)
            run = r
        elif r < run - 1e-9:
            d.circle("side", (Rm, Rm), r, "HIDDEN")
    d.cmark("side", (Rm, Rm), Rm)


def _shaft_front(d, dias, lens, c):
    n = len(dias)
    L = sum(lens)
    Rm = max(dias) / 2
    xs = [0]
    for l in lens:
        xs.append(xs[-1] + l)
    f = "front"
    for i in range(n):
        r = dias[i] / 2
        xe = xs[i + 1] - (c if i == n - 1 else 0)
        d.line(f, (xs[i], Rm - r), (xe, Rm - r))
        d.line(f, (xs[i], Rm + r), (xe, Rm + r))
    d.line(f, (0, Rm - dias[0] / 2), (0, Rm + dias[0] / 2))
    for i in range(n - 1):
        r = max(dias[i], dias[i + 1]) / 2
        d.line(f, (xs[i + 1], Rm - r), (xs[i + 1], Rm + r))
    rl = dias[-1] / 2
    if c:
        d.line(f, (L - c, Rm - rl), (L - c, Rm + rl))
        d.line(f, (L - c, Rm - rl), (L, Rm - rl + c))
        d.line(f, (L - c, Rm + rl), (L, Rm + rl - c))
    d.line(f, (L, Rm - rl + c), (L, Rm + rl - c))
    d.line(f, (-5, Rm), (L + 5, Rm), "CENTER")
    for i in range(n):
        r = dias[i] / 2
        xm = (xs[i] + xs[i + 1]) / 2 - (c / 2 if i == n - 1 else 0)
        d.vdim(f, (xm, Rm - r), (xm, Rm + r), xm)
    for i in range(n):
        d.hdim(f, (xs[i], Rm - dias[i] / 2), (xs[i + 1], Rm - dias[i] / 2 if i < n - 1 else Rm - rl + c), -12)
    d.hdim(f, (0, Rm - dias[0] / 2), (L, Rm - rl + c), -26)
    if c:
        d.hdim(f, (L - c, Rm + rl), (L, Rm + rl - c), 2 * Rm + 10)
    d.vdim(f, (L, Rm - rl + c), (L, Rm + rl - c), L + 15)
    prof = [[0, 0]]
    for i in range(n):
        r = dias[i] / 2
        prof += [[r, xs[i]], [r, xs[i + 1] - (c if i == n - 1 else 0)]]
    prof += [[rl - c, L], [0, L]]
    return revolve_x(prof), Rm


def part_shaft(cx):
    n = cx.rng.choice([3, 4])
    dias = cx.rng.sample(list(range(20, 65, 5)), n)
    lens = [cx.pick(15, 50, 5) for _ in range(n)]
    c = cx.rng.choice([1, 2])
    if dias[-1] / 2 - c < 5:
        c = 1
    L = sum(lens)
    d = Dwg(cx, (L, max(dias), max(dias)))
    m, Rm = _shaft_front(d, dias, lens, c)
    _shaft_side(d, Rm, dias, c)
    truth = {"kind": "stepped_shaft", "params": {"diameters": dias, "lengths": lens, "chamfer": c}, "axis": "X"}
    oracle = plan1("lathe", "X", "front")
    wrong = {"cylinder": plan1("cylinder", "X"), "hull": plan1("hull"), "lathe_side": plan1("lathe", "Y", "front")}
    return d, m, truth, oracle, wrong


def part_grooved_shaft(cx):
    d1 = cx.pick(30, 60, 5)
    dg = d1 - cx.pick(6, 12, 2)
    d2 = cx.pick(max(dg + 2, 20), d1 - 5, 1)
    l1 = cx.pick(20, 50, 5)
    g = cx.pick(3, 8, 1)
    l3 = cx.pick(15, 40, 5)
    l4 = cx.pick(20, 50, 5)
    c = cx.rng.choice([0, 1, 2])
    dias, lens = [d1, dg, d1, d2], [l1, g, l3, l4]
    L = sum(lens)
    d = Dwg(cx, (L, d1, d1))
    m, Rm = _shaft_front(d, dias, lens, c)
    _shaft_side(d, Rm, dias, c)
    truth = {"kind": "grooved_shaft", "params": {"diameters": dias, "lengths": lens, "chamfer": c}, "axis": "X"}
    oracle = plan1("lathe", "X", "front")
    wrong = {"cylinder": plan1("cylinder", "X"), "hull": plan1("hull"), "cone": plan1("cone", "X")}
    return d, m, truth, oracle, wrong


def part_plate(cx):
    W = cx.pick(100, 200, 10)
    Hh = cx.pick(60, min(140, W - 20), 10)
    T = cx.pick(6, 20, 2)
    hd = cx.pick(8, 14, 2)
    ex = cx.pick(10, 20, 5)
    ey = cx.pick(10, 20, 5)
    ex = max(ex, int(math.ceil((hd / 2 + 4) / 5) * 5))
    ey = max(ey, int(math.ceil((hd / 2 + 4) / 5) * 5))
    room = min(W - 2 * (ex + hd), Hh - 2 * (ey + hd))
    Dc = cx.pick(20, 50, 5)
    while Dc > room - 4 and Dc > 10:
        Dc -= 5
    r, Rc = hd / 2, Dc / 2
    holes = [(ex, ey), (W - ex, ey), (ex, Hh - ey), (W - ex, Hh - ey)]
    ccx, ccy = W / 2, Hh / 2
    d = Dwg(cx, (W, Hh, T))
    d.rect("front", 0, 0, W, T)
    for x in (ex, W - ex):
        d.hidden_v("front", x - r, 0, T)
        d.hidden_v("front", x + r, 0, T)
        d.line("front", (x, -3), (x, T + 3), "CENTER")
    d.hidden_v("front", ccx - Rc, 0, T)
    d.hidden_v("front", ccx + Rc, 0, T)
    d.line("front", (ccx, -3), (ccx, T + 3), "CENTER")
    d.rect("top", 0, 0, W, Hh)
    for h in holes:
        d.circle("top", h, r)
        d.cmark("top", h, r)
    d.circle("top", (ccx, ccy), Rc)
    d.cmark("top", (ccx, ccy), Rc)
    d.rect("side", 0, 0, Hh, T)
    for y in (ey, Hh - ey):
        d.hidden_v("side", y - r, 0, T)
        d.hidden_v("side", y + r, 0, T)
        d.line("side", (y, -3), (y, T + 3), "CENTER")
    d.hidden_v("side", ccy - Rc, 0, T)
    d.hidden_v("side", ccy + Rc, 0, T)
    d.line("side", (ccy, -3), (ccy, T + 3), "CENTER")
    d.hdim("top", (0, Hh), (ex, Hh - ey), Hh + 10)
    d.hdim("top", (ex, Hh - ey), (W - ex, Hh - ey), Hh + 10)
    d.hdim("top", (0, Hh), (W, Hh), Hh + 22)
    d.vdim("top", (0, 0), (ex, ey), -10)
    d.vdim("top", (ex, ey), (ex, Hh - ey), -10)
    d.vdim("top", (0, 0), (0, Hh), -22)
    d.hdim("front", (0, T), (ccx, T + 3), T + 10)
    d.hdim("side", (0, T), (ccy, T + 3), T + 10)
    d.ddim("top", holes[3], r, 45)
    d.ddim("top", (ccx, ccy), Rc, 45)
    d.vdim("front", (0, 0), (0, T), -12)
    poly = Polygon([(0, 0), (W, 0), (W, Hh), (0, Hh)], [ring_xy(x, y, r) for x, y in holes] + [ring_xy(ccx, ccy, Rc, 128)])
    m = to_origin(prism(poly, 0, T))
    all_h = [H("top", h, r) for h in holes] + [H("top", (ccx, ccy), Rc)]
    truth = {"kind": "plate_with_holes", "params": {"W": W, "H": Hh, "T": T, "hole": hd, "center_hole": Dc}, "axis": "Z"}
    oracle = {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Z", "outline": {"view": "top"}},
                         "features": [{"kind": "hole", "circles": all_h}]}]}
    wrong = {"box": plan1("box"),
             "no_center": {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Z", "outline": {"view": "top"}},
                                      "features": [{"kind": "hole", "circles": all_h[:4]}]}]},
             "box_holes": {"parts": [{"name": "part", "base": {"kind": "box"}, "features": [{"kind": "hole", "circles": all_h}]}]}}
    return d, m, truth, oracle, wrong, {"box_holes"}


def part_blade(cx):
    L = cx.pick(150, 300, 10)
    T = cx.pick(3, 8, 1)
    b = cx.pick(8, 15, 1)
    hd = cx.pick(6, 10, 2)
    W = cx.pick(30, 60, 5)
    while W - b < hd + 10:
        W += 5
    hy = int(round((W - b) / 2))
    a = cx.pick(20, 50, 5)
    p = cx.pick(int(L * 0.4 / 10) * 10, int(L * 0.7 / 10) * 10, 10)
    while a + p > L - 20:
        p -= 10
    r = hd / 2
    Fl = W - b
    t2 = T / 2
    d = Dwg(cx, (L, W, T))
    d.rect("front", 0, 0, L, T)
    d.hidden_h("front", t2, 0, L)
    for x in (a, a + p):
        d.hidden_v("front", x - r, 0, T)
        d.hidden_v("front", x + r, 0, T)
        d.line("front", (x, -3), (x, T + 3), "CENTER")
    d.rect("top", 0, 0, L, W)
    d.line("top", (0, Fl), (L, Fl))
    for x in (a, a + p):
        d.circle("top", (x, hy), r)
        d.cmark("top", (x, hy), r)
    d.poly("side", [(0, 0), (Fl, 0), (W, t2), (Fl, T), (0, T)])
    d.hidden_v("side", hy - r, 0, T)
    d.hidden_v("side", hy + r, 0, T)
    d.line("side", (hy, -3), (hy, T + 3), "CENTER")
    d.hdim("top", (0, W), (L, W), W + 12)
    d.vdim("top", (0, 0), (0, W), -12)
    d.vdim("top", (L, Fl), (L, W), L + 10)
    d.hdim("side", (0, T), (hy, T + 3), T + 10)
    d.hdim("top", (0, 0), (a, hy), -10)
    d.hdim("top", (a, hy), (a + p, hy), -10)
    d.ddim("top", (a + p, hy), r, 45)
    d.vdim("front", (0, 0), (0, T), -12)
    d.vdim("side", (W, 0), (W, t2), W + 10)
    d.hdim("side", (Fl, T), (W, t2), T + 10)
    flat = Polygon([(0, 0), (L, 0), (L, Fl), (0, Fl)], [ring_xy(a, hy, r), ring_xy(a + p, hy, r)])
    m1 = prism(flat, 0, T)
    m2 = prism(Polygon([(Fl, 0), (W, t2), (Fl, T)]), 0, L)
    v = m2.vertices.copy()
    m2.vertices = np.column_stack([v[:, 2], v[:, 0], v[:, 1]])
    m = to_origin(trimesh.util.concatenate([m1, m2]))
    hs = [H("top", (a, hy), r), H("top", (a + p, hy), r)]
    truth = {"kind": "blade", "params": {"L": L, "W": W, "T": T, "bevel": b, "hole": hd}, "axis": "X"}
    oracle = {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "X", "outline": {"view": "side"}},
                         "features": [{"kind": "hole", "circles": hs}]}]}
    wrong = {"no_holes": plan1("prism", "X", "side"), "box_holes": {"parts": [{"name": "part", "base": {"kind": "box"},
                                                                                 "features": [{"kind": "hole", "circles": hs}]}]},
             "hull": plan1("hull")}
    return d, m, truth, oracle, wrong


def part_flange(cx):
    OD = cx.pick(100, 200, 10)
    T = cx.pick(10, 25, 5)
    Dc = cx.pick(30, int(OD * 0.4 / 5) * 5, 5)
    hd = cx.pick(8, 16, 2)
    nb = cx.rng.choice([4, 6, 8])
    pcd = cx.pick(int((Dc + hd + 12) / 5 + 1) * 5, int((OD - hd - 12) / 5) * 5, 5)
    R, Rc, r, Rp = OD / 2, Dc / 2, hd / 2, pcd / 2
    th0 = math.pi / nb if cx.rng.random() < 0.5 else 0.0
    bolts = [(R + Rp * math.cos(th0 + 2 * math.pi * k / nb), R + Rp * math.sin(th0 + 2 * math.pi * k / nb))
             for k in range(nb)]
    d = Dwg(cx, (OD, OD, T))
    d.circle("top", (R, R), R)
    d.circle("top", (R, R), Rc)
    d.cmark("top", (R, R), R)
    d.circle("top", (R, R), Rp, "CENTER")
    for bc in bolts:
        d.circle("top", bc, r)
    d.rect("front", 0, 0, OD, T)
    xs = sorted({round(x, 6) for bx, _ in bolts for x in (bx - r, bx + r)} | {R - Rc, R + Rc})
    for x in xs:
        d.hidden_v("front", x, 0, T)
    d.line("front", (R, -3), (R, T + 3), "CENTER")
    d.ddim("top", (R, R), R, 30)
    d.ddim("top", (R, R), Rc, 210)
    d.ddim("top", bolts[0], r, 45)
    d.vdim("front", (0, 0), (0, T), -12)
    d.hdim("front", (0, 0), (OD, 0), -15)
    poly = Polygon(ring_xy(R, R, R, 256), [ring_xy(R, R, Rc, 128)] + [ring_xy(x, y, r) for x, y in bolts])
    m = to_origin(prism(poly, 0, T))
    hs = [H("top", (R, R), Rc)] + [H("top", bc, r) for bc in bolts]
    truth = {"kind": "flange", "params": {"OD": OD, "T": T, "bore": Dc, "bolt": hd, "n": nb, "pcd": pcd}, "axis": "Z"}
    oracle = {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Z", "outline": {"view": "top"}},
                         "features": [{"kind": "hole", "circles": hs}]}]}
    wrong = {"no_bolts": {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Z", "outline": {"view": "top"}},
                                     "features": [{"kind": "hole", "circles": hs[:1]}]}]},
             "cylinder": plan1("cylinder", "Z"),
             "tube": plan1("cylinder", "Z", features=[{"kind": "bore", "circle": hs[0], "through": True}])}
    return d, m, truth, oracle, wrong


def part_bracket(cx):
    L = cx.pick(60, 140, 10)
    Hh = cx.pick(50, 120, 10)
    W = cx.pick(30, 80, 10)
    t = cx.pick(6, 15, 1)
    hd = cx.pick(6, 12, 2)
    r = hd / 2
    nh = cx.rng.choice([1, 2])
    ys = [W / 2] if nh == 1 else [W / 4, 3 * W / 4]
    if nh == 2 and W / 4 < r + 3:
        ys = [W / 2]
    xh = cx.pick(int(t + r + 5), int(L - r - 5), 1)
    zh = cx.pick(int(t + r + 5), int(Hh - r - 5), 1)
    d = Dwg(cx, (L, W, Hh))
    # 정면 (X-Z): L자
    d.poly("front", [(0, 0), (L, 0), (L, t), (t, t), (t, Hh), (0, Hh)])
    d.hidden_v("front", xh - r, 0, t)
    d.hidden_v("front", xh + r, 0, t)
    d.line("front", (xh, -3), (xh, t + 3), "CENTER")
    d.hidden_h("front", zh - r, 0, t)
    d.hidden_h("front", zh + r, 0, t)
    d.line("front", (-3, zh), (t + 3, zh), "CENTER")
    # 평면 (X-Y)
    d.rect("top", 0, 0, L, W)
    d.line("top", (t, 0), (t, W))
    for y in ys:
        d.circle("top", (xh, y), r)
        d.cmark("top", (xh, y), r)
        d.hidden_h("top", y - r, 0, t)
        d.hidden_h("top", y + r, 0, t)
    # 우측면 (Y-Z)
    d.rect("side", 0, 0, W, Hh)
    d.line("side", (0, t), (W, t))
    for y in ys:
        d.circle("side", (y, zh), r)
        d.cmark("side", (y, zh), r)
        d.hidden_v("side", y - r, 0, t)
        d.hidden_v("side", y + r, 0, t)
    d.hdim("front", (0, 0), (L, 0), -15)
    d.vdim("front", (0, 0), (0, Hh), -15)
    d.vdim("front", (L, 0), (L, t), L + 12)
    d.hdim("front", (0, Hh), (t, Hh), Hh + 10)
    d.hdim("top", (0, 0), (xh, ys[0]), -10)
    d.vdim("top", (L, 0), (L, W), L + 12)
    d.vdim("side", (W, 0), (W, zh), W + 10)
    d.ddim("top", (xh, ys[-1]), r, 45)
    d.ddim("side", (ys[-1], zh), r, 45)
    hp = Polygon([(0, 0), (L, 0), (L, W), (0, W)], [ring_xy(xh, y, r) for y in ys])
    m1 = prism(hp, 0, t)
    vp = Polygon([(0, t), (W, t), (W, Hh), (0, Hh)], [ring_xy(y, zh, r) for y in ys])
    m2 = prism(vp, 0, t)
    v = m2.vertices.copy()
    m2.vertices = np.column_stack([v[:, 2], v[:, 0], v[:, 1]])
    m = to_origin(trimesh.util.concatenate([m1, m2]))
    hs = [H("top", (xh, y), r) for y in ys] + [H("side", (y, zh), r) for y in ys]
    truth = {"kind": "l_bracket", "params": {"L": L, "H": Hh, "W": W, "t": t, "hole": hd, "n": len(ys)}, "axis": "Y"}
    oracle = {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Y", "outline": {"view": "front"}},
                         "features": [{"kind": "hole", "circles": hs}]}]}
    wrong = {"no_holes": plan1("prism", "Y", "front"), "box": plan1("box"),
             "half_holes": {"parts": [{"name": "part", "base": {"kind": "prism", "axis": "Y", "outline": {"view": "front"}},
                                       "features": [{"kind": "hole", "circles": hs[:len(ys)]}]}]}}
    return d, m, truth, oracle, wrong


PARTS: Dict[str, Callable] = {"cone": part_cone, "frustum": part_frustum, "tube": part_tube, "shaft": part_shaft,
                              "plate": part_plate, "blade": part_blade, "flange": part_flange,
                              "grooved_shaft": part_grooved_shaft, "bracket": part_bracket}


def gen_one(kind: str, seed: int, out: Path) -> dict:
    cx = Ctx(seed * 1009 + KINDS.index(kind))
    res = PARTS[kind](cx)
    d, m, truth, oracle, wrong = res[:5]
    equiv = sorted(res[5]) if len(res) > 5 else []
    name = f"{kind}_s{seed:03d}"
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    regions = d.finish(name, cx.rng.choice(MATS), str(folder / f"{name}.dxf"))
    m.export(str(folder / "truth.glb"))
    truth.update({"name": name, "kind_set": kind, "seed": seed, "views": sorted(d.views), "generator": SET_A_VERSION,
                  "regions": regions})
    rec = {"truth": truth, "oracle": oracle, "wrong": wrong, "equivalent": equiv}
    (folder / "truth.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


def gen_set(out: Path, seeds=range(5), kinds=None) -> List[Path]:
    out = Path(out)
    dirs = []
    for k in kinds or KINDS:
        for s in seeds:
            gen_one(k, s, out)
            dirs.append(out / f"{k}_s{s:03d}")
    return dirs


# 의미형 → 번호 계획 --------------------------------------------------------------
VIEW_NAME = {"side": "side_right"}


class ResolveError(ValueError):
    pass


def _circle_id(idx, h: dict) -> str:
    v = VIEW_NAME.get(h["view"], h["view"])
    reg = idx.view_region(v)
    if reg is None:
        raise ResolveError(f"{v} 뷰 없음")
    best, bd = None, None
    for c in idx.circles:
        if c.region != reg.id or c.role == "center":
            continue
        dd = math.hypot(c.center[0] - h["c"][0], c.center[1] - h["c"][1]) + abs(c.r - h["r"])
        if bd is None or dd < bd:
            best, bd = c, dd
    if best is None or bd > max(0.5, 0.01 * h["r"]):
        raise ResolveError(f"{v} 원 {h} 를 찾지 못함")
    return best.id


def _main_loop_id(idx, view: str) -> str:
    v = VIEW_NAME.get(view, view)
    reg = idx.view_region(v)
    ls = [l for l in idx.loops if reg is not None and l.region == reg.id]
    if not ls:
        raise ResolveError(f"{v} 뷰 윤곽 없음")
    return max(ls, key=lambda l: l.poly.area).id


def resolve_plan(sem: dict, idx) -> dict:
    out = {"parts": []}
    for part in sem["parts"]:
        b = dict(part["base"])
        if isinstance(b.get("outline"), dict):
            b["outline"] = _main_loop_id(idx, b["outline"]["view"])
        feats = []
        for f in part.get("features") or []:
            f = dict(f)
            if f["kind"] == "hole":
                f["circles"] = [_circle_id(idx, h) for h in f["circles"]]
            elif f["kind"] == "bore":
                f["ref"] = {"d": "measure:" + _circle_id(idx, f.pop("circle"))}
            feats.append(f)
        out["parts"].append({"name": part.get("name", "part"), "regions": [r.id for r in idx.views().values()],
                             "base": b, "features": feats})
    return out
