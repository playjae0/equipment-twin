"""정답 세트 생성기. 정답 모델(models/*.py)을 제한 실행기로 돌려 솔리드를 얻고, 뷰별 HLR 투영으로 DXF 시트를 만든다.

시트 1장 = 도곽(테두리·표제란) 안에 부품 1개(다중 도곽 변형은 2~4개). 정답 JSON에는 뷰 위치·축척·선 수·원·치수를 적는다.
작도 습관 변형(variants): bulge, two_arc, broken, overlap, layer_hidden, dim_override, view_scale, multi_border, iso_section,
first_angle(1각법 배치·기호), bom(부품 2개·풍선·부품표), stretch(평면도 가로 1.08배, 뷰 간 모순).
모든 시트의 표제란에 투영법 기호(블록 삽입)를 넣는다.
"""
from __future__ import annotations

import json
import math
import random
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import ezdxf

from ..cad import export as E
from ..cad.hlr import item_bbox, project_clean, shift
from ..cad.sandbox import run_code
from ..cad.views import view_extent

MODELS_DIR = Path(__file__).resolve().parent / "models"
GAP = 40.0             # 뷰 사이 간격(치수 자리 포함)
MARGIN = 30.0
TITLE_W, TITLE_H = 120.0, 30.0
LAYERS = {"OUTLINE": ("CONTINUOUS", 7), "HIDDEN": ("HIDDEN", 3), "CENTER": ("CENTER", 1), "DIM": ("CONTINUOUS", 2),
          "BORDER": ("CONTINUOUS", 7), "TITLE": ("CONTINUOUS", 7), "HATCH": ("CONTINUOUS", 8)}
LINETYPES_MM = {"HIDDEN": ("Hidden __ __ __", [9.525, 6.35, -3.175]),
                "CENTER": ("Center ____ _ ____", [50.8, 31.75, -6.35, 6.35, -6.35])}
DIMSTYLE = "MM35"     # mm 도면용 치수 형식(문자 3.5)
DIMSTYLE_ATTRS = {"dimtxt": 3.5, "dimasz": 2.5, "dimexe": 1.5, "dimexo": 1.0, "dimgap": 1.0, "dimlfac": 1.0,
                  "dimdec": 2, "dimtad": 1, "dimtih": 0, "dimtoh": 0, "dimzin": 8, "dimtxsty": "Standard"}
LAYER_HIDDEN_NAME = "숨은선"     # layer_hidden 변형: 선 종류는 CONTINUOUS, 이름만 숨은선

DEFAULT_VIEWS = ("front", "top", "right")
MODEL_VIEWS = {"m03_u_channel": ("front", "top", "left"), "m09_rib_bracket": ("front", "top", "right", "bottom"),
               "m13_bearing_housing": ("front", "top", "right")}
# (시트 이름, 모델들, 변형들, 축척 바꿀 뷰)
VARIANT_SHEETS = [
    ("v01_bulge", ["m05_pocket_plate"], ["bulge"]),
    ("v02_two_arc", ["m07_flange"], ["two_arc"]),
    ("v03_broken", ["m12_guide_rail"], ["broken"]),
    ("v04_overlap", ["m03_u_channel"], ["overlap"]),
    ("v05_layer_hidden", ["m06_blind_hole_block"], ["layer_hidden"]),
    ("v06_dim_override", ["m13_bearing_housing"], ["dim_override"]),
    ("v07_view_scale", ["m11_step_support"], ["view_scale"]),
    ("v08_multi_border", ["m01_l_bracket", "m02_z_frame", "m10_slope_block"], ["multi_border"]),
    ("v09_iso_section", ["m13_bearing_housing"], ["iso_section"]),
    ("v10_first_angle", ["m11_step_support"], ["first_angle"]),
    ("v11_bom", ["m01_l_bracket", "m15_tab_cover"], ["bom"]),
    ("v12_inconsistent", ["m02_z_frame"], ["stretch"]),
]
VARIANTS = ("bulge", "two_arc", "broken", "overlap", "layer_hidden", "dim_override", "view_scale", "multi_border",
            "iso_section", "first_angle", "bom", "stretch")
STRETCH = 1.08          # stretch 변형: 평면도 가로 배율
EXPECTED_WARNINGS = {"dim_override": ["dim_override"], "stretch": ["extent_mismatch"]}


def model_names() -> List[str]:
    return sorted(p.stem for p in MODELS_DIR.glob("m*.py"))


def run_model(name: str, work: Path):
    """정답 모델을 제한 실행기로 돌림 → (원점 맞춘 Shape, 실행 결과)."""
    code = (MODELS_DIR / f"{name}.py").read_text(encoding="utf-8")
    r = run_code(code, {}, Path(work) / name)
    if not r.ok:
        raise RuntimeError(f"{name}: {r.error_line()}")
    return E.to_origin(E.load(r.brep)), r


# ---- 뷰 그리기 자료 ------------------------------------------------------------------------------------
def view_items(shape, view: str, with_offset: bool = False):
    """뷰 국소 좌표(외곽 최소점 = 0,0)의 보이는 선·숨은선. with_offset이면 (선, (x0, y0))."""
    res = project_clean(shape, view)
    x0, y0, _, _ = item_bbox(res["visible"] + res["hidden"])
    out = {k: shift(v, -x0, -y0) for k, v in res.items()}
    return (out, (x0, y0)) if with_offset else out


def stretch_u(items: List[dict], k: float) -> List[dict]:
    """가로만 k배(선분만 있는 뷰에 쓴다)."""
    out = []
    for it in items:
        if it["type"] != "line":
            raise ValueError("stretch 변형은 선분만 있는 뷰에 쓴다")
        p = it["p"]
        out.append({"type": "line", "p": [p[0] * k, p[1], p[2] * k, p[3]]})
    return out


# ---- 읽기 정답(도면 읽기 R27 채점용) -----------------------------------------------------------------------
def _as_segs(items: List[dict]) -> List[dict]:
    out = []
    for i, it in enumerate(items):
        if it["type"] == "poly":
            pts = it["pts"]
            for a, b in zip(pts, pts[1:]):
                out.append({"type": "line", "p": [a[0], a[1], b[0], b[1]], "ids": [f"a{i}"]})
        else:
            d = {k: it[k] for k in ("type", "p", "c", "r", "a0", "a1") if k in it}
            d["ids"] = [f"a{i}"]
            out.append(d)
    return out


def read_truth(vis: List[dict], hid: List[dict]) -> dict:
    """정답 선(깨끗한 HLR)을 읽기 모듈의 합치기·외형 찾기로 센 값."""
    from ..read import geom as RG
    tol = 1e-4
    mv, mh = RG.merge(_as_segs(vis), tol), RG.merge(_as_segs(hid), tol)
    return {"merged": {"outline": mv, "hidden": mh, "center": []}, "tol": tol,
            "circles": {"outline": [x for x in mv if x["type"] == "circle"],
                        "hidden": [x for x in mh if x["type"] == "circle"]},
            "loops": RG.loops(mv, tol) if mv else []}


def align_truth(views: Sequence[str]) -> List[dict]:
    """배치표에서 바로 이웃한 뷰 쌍(가로 줄 row, 세로 줄 col)."""
    from ..cad.views import LAYOUT
    out = []
    row = sorted([v for v in views if LAYOUT[v][1] == 0], key=lambda v: LAYOUT[v][0])
    col = sorted([v for v in views if LAYOUT[v][0] == 0], key=lambda v: LAYOUT[v][1])
    for kind, seq in (("row", row), ("col", col)):
        for a, b in zip(seq, seq[1:]):
            out.append({"a": a, "b": b, "kind": kind})
    return out


def cylinders(shape) -> List[dict]:
    """원통 면: 축 방향·축 위 한 점·반지름·오목(구멍) 여부."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    import cadquery as cq
    out = []
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        ad = BRepAdaptor_Surface(f.wrapped)
        cy = ad.Cylinder()
        ax = cy.Axis()
        o, d = ax.Location(), ax.Direction()
        u = (ad.FirstUParameter() + ad.LastUParameter()) / 2
        v = (ad.FirstVParameter() + ad.LastVParameter()) / 2
        p = ad.Value(u, v)
        n = f.normalAt(cq.Vector(p.X(), p.Y(), p.Z()))
        w = (p.X() - o.X(), p.Y() - o.Y(), p.Z() - o.Z())
        t = w[0] * d.X() + w[1] * d.Y() + w[2] * d.Z()
        rad = (w[0] - t * d.X(), w[1] - t * d.Y(), w[2] - t * d.Z())
        concave = (n.x * rad[0] + n.y * rad[1] + n.z * rad[2]) < 0
        out.append({"o": (o.X(), o.Y(), o.Z()), "d": (d.X(), d.Y(), d.Z()), "r": cy.Radius(), "concave": concave})
    return out


def pair_truth(shape, views: Sequence[str], truth: Dict[str, dict], offs: Dict[str, Tuple[float, float]]) -> List[dict]:
    from ..cad.views import VIEWS, project_point
    from ..read import pre as RP
    cyl = cylinders(shape)
    out = []
    for p in RP.circle_pairs({}, align_truth(views), truth):
        v = p["view"]
        c = p["circle"]
        tw = VIEWS[v][0]
        concave = None
        for k in cyl:
            if abs(abs(sum(a * b for a, b in zip(k["d"], tw))) - 1) > 1e-6 or abs(k["r"] - c["r"]) > 1e-4:
                continue
            u, w = project_point(v, k["o"])
            if abs(u - offs[v][0] - c["c"][0]) <= 1e-3 and abs(w - offs[v][1] - c["c"][1]) <= 1e-3:
                concave = k["concave"]
                break
        out.append({"view": v, "c": [round(x, 4) for x in c["c"]], "r": round(c["r"], 4), "partner": p["partner"],
                    "line_role": "hidden" if p["line_role"] == "hidden" else "visible", "concave": concave})
    return out


def section_items(shape) -> Tuple[Dict[str, List[dict]], List[List[Tuple[float, float]]]]:
    """정면 단면 A-A: y 가운데에서 잘라 뒤쪽 반을 정면에서 본 선 + 자른 면 경계(빗금)."""
    import cadquery as cq
    bb = shape.BoundingBox()
    ym = (bb.ymin + bb.ymax) / 2
    big = cq.Solid.makeBox(bb.xlen + 2, ym - bb.ymin + 1, bb.zlen + 2, cq.Vector(bb.xmin - 1, bb.ymin - 1, bb.zmin - 1))
    back = shape.cut(big)
    res = project_clean(back, "front")
    loops = []
    for f in back.Faces():
        c = f.Center()
        if abs(c.y - ym) < 1e-6 and abs(abs(f.normalAt(c).y) - 1) < 1e-6:
            for w in [f.outerWire()] + list(f.innerWires()):
                pts = [(p.x, p.z) for p in w.positions([i / 96 for i in range(97)])]
                loops.append(pts)
    x0, y0, _, _ = item_bbox(res["visible"] + res["hidden"])
    res = {k: shift(v, -x0, -y0) for k, v in res.items()}
    loops = [[(x - x0, z - y0) for x, z in lp] for lp in loops]
    return res, loops


# ---- 변형 ---------------------------------------------------------------------------------------------
def break_lines(items: List[dict], rng: random.Random) -> List[dict]:
    out = []
    for it in items:
        if it["type"] == "line" and math.hypot(it["p"][2] - it["p"][0], it["p"][3] - it["p"][1]) > 20:
            k = rng.randint(2, 4)
            x0, y0, x1, y1 = it["p"]
            ts = [0.0] + sorted(rng.uniform(0.15, 0.85) for _ in range(k - 1)) + [1.0]
            for a, b in zip(ts, ts[1:]):
                out.append({"type": "line", "p": [x0 + (x1 - x0) * a, y0 + (y1 - y0) * a,
                                                  x0 + (x1 - x0) * b, y0 + (y1 - y0) * b]})
        else:
            out.append(it)
    return out


def overlap_lines(items: List[dict], rng: random.Random) -> List[dict]:
    out = list(items)
    for it in items:
        if it["type"] == "line" and rng.random() < 0.6:
            x0, y0, x1, y1 = it["p"]
            a, b = rng.uniform(0.0, 0.4), rng.uniform(0.6, 1.0)
            out.append({"type": "line", "p": [x0 + (x1 - x0) * a, y0 + (y1 - y0) * a,
                                              x0 + (x1 - x0) * b, y0 + (y1 - y0) * b]})
    return out


def _ends(it):
    if it["type"] == "line":
        p = it["p"]
        return (p[0], p[1]), (p[2], p[3])
    cx, cy = it["c"]
    r = it["r"]
    return ((cx + r * math.cos(math.radians(it["a0"])), cy + r * math.sin(math.radians(it["a0"]))),
            (cx + r * math.cos(math.radians(it["a1"])), cy + r * math.sin(math.radians(it["a1"]))))


def chain_bulge(items: List[dict]) -> Tuple[List[dict], List[List[Tuple[float, float, float]]]]:
    """선분·호를 끝점으로 이어 LWPOLYLINE(x, y, bulge) 경로로. 이을 수 없는 것은 그대로 돌려준다."""
    segs = [it for it in items if it["type"] in ("line", "arc")]
    rest = [it for it in items if it["type"] not in ("line", "arc")]
    key = lambda p: (round(p[0], 3), round(p[1], 3))   # noqa: E731
    used = [False] * len(segs)
    paths = []
    for i in range(len(segs)):
        if used[i]:
            continue
        used[i] = True
        a, b = _ends(segs[i])
        path = [(segs[i], False)]
        end = key(b)
        grown = True
        while grown:
            grown = False
            for j in range(len(segs)):
                if used[j]:
                    continue
                p, q = _ends(segs[j])
                if key(p) == end:
                    path.append((segs[j], False)); end = key(q)
                elif key(q) == end:
                    path.append((segs[j], True)); end = key(p)
                else:
                    continue
                used[j] = True
                grown = True
                break
        if len(path) == 1:
            rest.append(segs[i])
            continue
        verts = []
        for it, rev in path:
            p, q = _ends(it)
            s = (q if rev else p)
            if it["type"] == "arc":
                sweep = math.radians((it["a1"] - it["a0"]) % 360.0)
                bl = math.tan(sweep / 4) * (-1 if rev else 1)
            else:
                bl = 0.0
            verts.append((s[0], s[1], bl))
        last, rev = path[-1]
        p, q = _ends(last)
        e = p if rev else q
        if key(e) != key(verts[0][:2]):
            verts.append((e[0], e[1], 0.0))
        else:
            verts.append(("closed",))
        paths.append(verts)
    return rest, paths


# ---- DXF 쓰기 -----------------------------------------------------------------------------------------
class Sheet:
    def __init__(self, variants: Sequence[str] = ()):
        self.doc = ezdxf.new("R2010", setup=True)
        self.doc.units = ezdxf.units.MM
        self.msp = self.doc.modelspace()
        self.variants = set(variants)
        for name, (desc, pat) in LINETYPES_MM.items():      # acadiso.lin 값(mm)
            if name in self.doc.linetypes:
                self.doc.linetypes.remove(name)
            self.doc.linetypes.add(name, pattern=pat, description=desc)
        for name, (lt, col) in LAYERS.items():
            if name == "HIDDEN" and "layer_hidden" in self.variants:
                self.doc.layers.add(LAYER_HIDDEN_NAME, color=col, linetype="CONTINUOUS")
            else:
                self.doc.layers.add(name, color=col, linetype=lt)
        ds = self.doc.dimstyles.new(DIMSTYLE)
        for k, v in DIMSTYLE_ATTRS.items():
            ds.dxf.set(k, v)
        self.counts: Dict[str, Dict[str, int]] = {}

    @property
    def hidden_layer(self) -> str:
        return LAYER_HIDDEN_NAME if "layer_hidden" in self.variants else "HIDDEN"

    def _cnt(self, layer, kind, n=1):
        self.counts.setdefault(layer, {}).setdefault(kind, 0)
        self.counts[layer][kind] += n

    def item(self, it: dict, layer: str):
        at = {"layer": layer}
        if layer == LAYER_HIDDEN_NAME:
            at["linetype"] = "CONTINUOUS"
        t = it["type"]
        if t == "line":
            p = it["p"]
            self.msp.add_line((p[0], p[1]), (p[2], p[3]), dxfattribs=at)
            self._cnt(layer, "LINE")
        elif t == "circle":
            if "two_arc" in self.variants:
                self.msp.add_arc(it["c"], it["r"], 0, 180, dxfattribs=at)
                self.msp.add_arc(it["c"], it["r"], 180, 360, dxfattribs=at)
                self._cnt(layer, "ARC", 2)
            else:
                self.msp.add_circle(it["c"], it["r"], dxfattribs=at)
                self._cnt(layer, "CIRCLE")
        elif t == "arc":
            self.msp.add_arc(it["c"], it["r"], it["a0"], it["a1"], dxfattribs=at)
            self._cnt(layer, "ARC")
        else:
            self.msp.add_lwpolyline([tuple(p) for p in it["pts"]], dxfattribs=at)
            self._cnt(layer, "LWPOLYLINE")

    def items(self, items: List[dict], layer: str, rng: random.Random):
        if "broken" in self.variants:
            items = break_lines(items, rng)
        if "overlap" in self.variants:
            items = overlap_lines(items, rng)
        if "bulge" in self.variants and layer == "OUTLINE":
            items, paths = chain_bulge(items)
            for verts in paths:
                closed = verts[-1] == ("closed",)
                pts = verts[:-1] if closed else verts
                self.msp.add_lwpolyline(pts, format="xyb", close=closed, dxfattribs={"layer": layer})
                self._cnt(layer, "LWPOLYLINE")
        for it in items:
            self.item(it, layer)

    def center_mark(self, c, r):
        e = r + 3
        for p, q in (((c[0] - e, c[1]), (c[0] + e, c[1])), ((c[0], c[1] - e), (c[0], c[1] + e))):
            self.msp.add_line(p, q, dxfattribs={"layer": "CENTER"})
            self._cnt("CENTER", "LINE")

    def text(self, s, pos, h=3.5, layer="TITLE"):
        self.msp.add_text(s, height=h, dxfattribs={"layer": layer}).set_placement(pos)
        self._cnt(layer, "TEXT")

    def rect(self, x0, y0, x1, y1, layer):
        self.msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})
        self._cnt(layer, "LWPOLYLINE")

    def lin_dim(self, p1, p2, base, angle, real: float, scale: float, override: Optional[str] = None):
        ov = {"dimlfac": round(1.0 / scale, 6)}
        kw = {"text": override} if override else {}
        d = self.msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, dimstyle=DIMSTYLE, override=ov,
                                    dxfattribs={"layer": "DIM"}, **kw)
        d.render()
        self._cnt("DIM", "DIMENSION")

    def dia_dim(self, c, r, scale: float, angle: float = 45.0):
        ov = {"dimlfac": round(1.0 / scale, 6)}
        d = self.msp.add_diameter_dim(center=c, radius=r, angle=angle, dimstyle=DIMSTYLE, override=ov,
                                      dxfattribs={"layer": "DIM"})
        d.render()
        self._cnt("DIM", "DIMENSION")

    def projection_symbol(self, x: float, y: float, method: str):
        """표제란 투영법 기호(원뿔대): 사다리꼴(좁은 끝 지름 4, 넓은 끝 8, 길이 8) + 동심원 r 2·4.
        두 원이 다 보이는 쪽 = 좁은 끝에서 본 뷰. 3각법은 원이 좁은 끝 쪽, 1각법은 반대쪽."""
        name = "PROJ_" + method.upper()
        if name not in self.doc.blocks:
            b = self.doc.blocks.new(name)
            # 사다리꼴 가운데 (0, 0), 원 중심 (14, 0) 또는 (-14, 0)
            nx = 4.0 if method == "third" else -4.0         # 좁은 끝 x
            wx = -nx
            b.add_line((wx, -4), (wx, 4))
            b.add_line((nx, -2), (nx, 2))
            b.add_line((wx, 4), (nx, 2))
            b.add_line((wx, -4), (nx, -2))
            cx = 14.0
            b.add_circle((cx, 0), 4)
            b.add_circle((cx, 0), 2)
        self.msp.add_blockref(name, (x, y), dxfattribs={"layer": "TITLE"})
        self._cnt("TITLE", "INSERT")

    def balloon(self, c: Tuple[float, float], label: str, tip: Tuple[float, float], r: float = 5.0):
        self.msp.add_circle(c, r, dxfattribs={"layer": "DIM"})
        self._cnt("DIM", "CIRCLE")
        t = self.msp.add_text(label, height=3.5, dxfattribs={"layer": "DIM"})
        t.set_placement(c, align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        self._cnt("DIM", "TEXT")
        dx, dy = tip[0] - c[0], tip[1] - c[1]
        L = math.hypot(dx, dy)
        self.msp.add_line((c[0] + dx / L * r, c[1] + dy / L * r), tip, dxfattribs={"layer": "DIM"})
        self._cnt("DIM", "LINE")

    def bom(self, x0: float, y0: float, rows: List[Tuple[str, str, str, str]], w: float = TITLE_W, rh: float = 7.0):
        """부품표: 머리줄(NO·NAME·QTY·MAT) 위, 행은 그 아래. 칸 x: 0, 15, 85, 100."""
        cols = (0.0, 15.0, 85.0, 100.0)
        n = len(rows) + 1
        y1 = y0 + n * rh
        self.rect(x0, y0, x0 + w, y1, "TITLE")
        for k in range(1, n):
            self.msp.add_line((x0, y0 + k * rh), (x0 + w, y0 + k * rh), dxfattribs={"layer": "TITLE"})
            self._cnt("TITLE", "LINE")
        for cx in cols[1:]:
            self.msp.add_line((x0 + cx, y0), (x0 + cx, y1), dxfattribs={"layer": "TITLE"})
            self._cnt("TITLE", "LINE")
        for k, row in enumerate([("NO", "NAME", "QTY", "MAT")] + list(rows)):
            yy = y1 - (k + 1) * rh + 2
            for cx, val in zip(cols, row):
                self.text(val, (x0 + cx + 2, yy), 3.0)
        return y1

    def hatch(self, loops):
        h = self.msp.add_hatch(color=8, dxfattribs={"layer": "HATCH"})
        h.set_pattern_fill("ANSI31", scale=0.5)
        for lp in loops:
            h.paths.add_polyline_path(lp, is_closed=True)
        self._cnt("HATCH", "HATCH")


def layout(views: Sequence[str], ext: Dict[str, Tuple[float, float]], method: str = "third") -> Dict[str, Tuple[float, float]]:
    """3각법 배치: front 기준, top 위, bottom 아래, right 오른쪽, left 왼쪽, back은 right 오른쪽.
    1각법은 top·bottom, right·left 자리를 맞바꾼다(뷰 그림 자체는 같다)."""
    if method == "first":
        sw = {"top": "bottom", "bottom": "top", "right": "left", "left": "right"}
        e2 = {sw.get(k, k): v for k, v in ext.items()}
        p2 = layout([sw.get(v, v) for v in views], e2, "third")
        return {sw.get(k, k): v for k, v in p2.items()}
    wf, hf = ext["front"]
    pos = {"front": (0.0, 0.0)}
    if "top" in views:
        pos["top"] = (0.0, hf + GAP)
    if "bottom" in views:
        pos["bottom"] = (0.0, -ext["bottom"][1] - GAP)
    if "right" in views:
        pos["right"] = (wf + GAP, 0.0)
    if "left" in views:
        pos["left"] = (-ext["left"][0] - GAP, 0.0)
    if "back" in views:
        bx = wf + GAP + (ext["right"][0] + GAP if "right" in views else 0)
        pos["back"] = (bx, 0.0)
    return pos


def draw_part(sh: Sheet, name: str, shape, views: Sequence[str], origin: Tuple[float, float], rng: random.Random,
              scaled_view: Optional[str] = None, border: bool = True) -> dict:
    """한 부품의 뷰들·치수·도곽 → 정답 dict. border=False면 도곽·표제란 없이 뷰만(부품표 시트용)."""
    method = "first" if "first_angle" in sh.variants else "third"
    bb = shape.BoundingBox()
    size = (round(bb.xlen, 4), round(bb.ylen, 4), round(bb.zlen, 4))
    scale = {v: (0.5 if v == scaled_view else 1.0) for v in views}
    ext = {v: tuple(e * scale[v] for e in view_extent(v, size)) for v in views}
    stretch = {v: (STRETCH if (v == "top" and "stretch" in sh.variants) else 1.0) for v in views}
    ext = {v: (ext[v][0] * stretch[v], ext[v][1]) for v in views}
    pos = layout(views, ext, method)
    extra = {}
    if "iso_section" in sh.variants:
        x_right = max(pos[v][0] + ext[v][0] for v in views)
        sec, loops = section_items(shape)
        sw, shh = item_bbox(sec["visible"])[2:]
        pos["section"] = (x_right + GAP, 0.0)
        ext["section"] = (sw, shh)
        iso = view_items(shape, "iso")
        iw, ih = item_bbox(iso["visible"])[2:]
        pos["iso"] = (x_right + GAP, pos.get("top", (0, ext["front"][1] + GAP))[1])
        ext["iso"] = (iw, ih)
        extra = {"section": (sec, loops), "iso": iso}
    x0 = min(p[0] for p in pos.values())
    y0 = min(p[1] for p in pos.values())
    ox, oy = origin[0] - x0 + MARGIN + 30, origin[1] - y0 + MARGIN + TITLE_H + 20
    pos = {k: (p[0] + ox, p[1] + oy) for k, p in pos.items()}
    ans_views = {}
    dims = []
    override_done = False
    truth, offs = {}, {}
    for v in views:
        it, offs[v] = view_items(shape, v, with_offset=True)
        truth[v] = read_truth(it["visible"], it["hidden"])
        s = scale[v]
        px, py = pos[v]
        if stretch[v] != 1.0:
            it = {k: stretch_u(x, stretch[v]) for k, x in it.items()}
        vis = shift(it["visible"], px, py, s)
        hid = shift(it["hidden"], px, py, s)
        sh.items(vis, "OUTLINE", rng)
        sh.items(hid, sh.hidden_layer, rng)
        circles = [c for c in it["visible"] if c["type"] == "circle"]
        uniq = {}
        for c in circles:
            uniq.setdefault(round(c["r"], 3), c)
        for c in circles:
            sh.center_mark((c["c"][0] * s + px, c["c"][1] * s + py), c["r"] * s)
        w, h = ext[v]
        rw, rh = view_extent(v, size)
        rw = rw * stretch[v]
        ov = None
        if "dim_override" in sh.variants and not override_done:
            ov = f"{rw + 5:g}"
            override_done = True
        sh.lin_dim((px, py), (px + w, py), (px, py - 12), 0, rw, s, ov)
        dims.append({"view": v, "kind": "linear", "axis": "u", "value": float(ov) if ov else rw, "measured": rw,
                     "override": ov is not None})
        sh.lin_dim((px, py), (px, py + h), (px - 12, py), 90, rh, s)
        dims.append({"view": v, "kind": "linear", "axis": "v", "value": rh, "measured": rh, "override": False})
        for k, c in enumerate(uniq.values()):
            sh.dia_dim((c["c"][0] * s + px, c["c"][1] * s + py), c["r"] * s, s, 45.0 + 50.0 * k)
            dims.append({"view": v, "kind": "diameter", "value": round(2 * c["r"], 4),
                         "measured": round(2 * c["r"], 4), "override": False, "c": c["c"]})
        tr = truth[v]
        ans_views[v] = {"kind": "ortho", "origin": [round(px, 4), round(py, 4)], "scale": s,
                        "extent": [round(rw, 4), round(rh, 4)], "n_visible": len(it["visible"]),
                        "n_hidden": len(it["hidden"]),
                        "circles": [{"c": c["c"], "r": c["r"]} for c in circles],
                        "read": {"n_visible": len(tr["merged"]["outline"]), "n_hidden": len(tr["merged"]["hidden"]),
                                 "n_loops": len(tr["loops"]),
                                 "hidden_circles": [{"c": [round(x, 4) for x in c["c"]], "r": round(c["r"], 4)}
                                                    for c in tr["circles"]["hidden"]]}}
    if extra:
        sec, loops = extra["section"]
        px, py = pos["section"]
        sh.items(shift(sec["visible"], px, py), "OUTLINE", rng)
        if loops:
            sh.hatch([[(x + px, y + py) for x, y in lp] for lp in loops])
        sh.text("SECTION A-A", (px, py - 10), 5, "TITLE")
        ans_views["section"] = {"kind": "section", "origin": [round(px, 4), round(py, 4)], "scale": 1.0,
                                "n_visible": len(sec["visible"]), "n_hatch_loops": len(loops)}
        iso = extra["iso"]
        px, py = pos["iso"]
        sh.items(shift(iso["visible"], px, py), "OUTLINE", rng)
        sh.text("ISO", (px, py - 10), 5, "TITLE")
        ans_views["iso"] = {"kind": "iso", "origin": [round(px, 4), round(py, 4)], "scale": 1.0,
                            "n_visible": len(iso["visible"])}
    warn = sorted({w for k, ws in EXPECTED_WARNINGS.items() if k in sh.variants for w in ws})
    extra_ans = {"method": method, "align": align_truth(views), "pairs": pair_truth(shape, views, truth, offs),
                 "warnings": warn, "view_boxes": {v: [pos[v][0], pos[v][1], pos[v][0] + ext[v][0],
                                                      pos[v][1] + ext[v][1]] for v in views}}
    xs = [pos[k][0] for k in pos] + [pos[k][0] + ext[k][0] for k in pos]
    ys = [pos[k][1] for k in pos] + [pos[k][1] + ext[k][1] for k in pos]
    if not border:
        return {"name": name, "box": [min(xs), min(ys), max(xs), max(ys)], "size": list(size),
                "volume": round(shape.Volume(), 4), "views": ans_views, "dims": dims, **extra_ans}
    # 도곽: 테두리 + 표제란(오른쪽 아래)
    bx0, by0 = origin
    bx1 = max(max(xs) + MARGIN + 20, bx0 + TITLE_W + 2 * MARGIN)
    by1 = max(ys) + MARGIN + 20
    sh.rect(bx0, by0, bx1, by1, "BORDER")
    tx0, ty0 = bx1 - TITLE_W, by0
    sh.rect(tx0, ty0, bx1, ty0 + TITLE_H, "TITLE")
    sh.text(name.upper(), (tx0 + 4, ty0 + 18), 5)
    sh.text("SCALE 1:1" + (f"  ({scaled_view} 1:2)" if scaled_view else ""), (tx0 + 4, ty0 + 6), 3.5)
    sh.projection_symbol(tx0 + 92, ty0 + 15, method)
    return {"name": name, "border": [round(bx0, 4), round(by0, 4), round(bx1, 4), round(by1, 4)],
            "size": list(size), "volume": round(shape.Volume(), 4), "views": ans_views, "dims": dims, **extra_ans}


def draw_bom_sheet(sh: Sheet, models: Sequence[Tuple[str, object]], rng: random.Random) -> List[dict]:
    """부품 2개 이상을 도곽 하나에. 뒤 부품은 앞 부품보다 오른쪽·위로 비켜 서로 정렬되지 않게 둔다.
    부품마다 풍선(번호 = 부품표 NO)과 정면도 외형 점을 가리키는 지시선, 표제란 위에 부품표."""
    parts = []
    x, y = 0.0, 0.0
    for name, shape in models:
        views = MODEL_VIEWS.get(name, DEFAULT_VIEWS)
        p = draw_part(sh, name, shape, views, (x, y), rng, None, border=False)
        parts.append(p)
        x, y = p["box"][2] + GAP, p["box"][3] + GAP
    boxes = [p["box"] for p in parts]
    bx0, by0 = min(b[0] for b in boxes) - MARGIN - 30, min(b[1] for b in boxes) - MARGIN - TITLE_H - 50
    bx1, by1 = max(b[2] for b in boxes) + MARGIN + 30, max(b[3] for b in boxes) + MARGIN + 20
    bx1 = max(bx1, bx0 + TITLE_W + 2 * MARGIN)
    rows = []
    for k, p in enumerate(parts, 1):
        fb = p["view_boxes"]["front"]
        tip = (fb[0], fb[1])                         # 정면도 왼쪽 아래 꼭짓점(외곽 상자 최소점이 외형 위)
        c = (fb[0] - 18, fb[1] - 14)
        sh.balloon(c, str(k), tip)
        p["balloon"] = {"label": str(k), "view": "front"}
        rows.append((str(k), p["name"].upper(), "1", "SS400"))
    sh.rect(bx0, by0, bx1, by1, "BORDER")
    tx0, ty0 = bx1 - TITLE_W, by0
    sh.rect(tx0, ty0, bx1, ty0 + TITLE_H, "TITLE")
    sh.text("ASSY_" + parts[0]["name"].upper(), (tx0 + 4, ty0 + 18), 5)
    sh.text("SCALE 1:1", (tx0 + 4, ty0 + 6), 3.5)
    sh.projection_symbol(tx0 + 92, ty0 + 15, "third")
    sh.bom(tx0, ty0 + TITLE_H, rows)
    for p in parts:
        p["border"] = [round(bx0, 4), round(by0, 4), round(bx1, 4), round(by1, 4)]
    return parts


def make_sheet(sheet: str, models: Sequence[str], variants: Sequence[str], out_dir: Path, work: Path,
               cache: Optional[dict] = None, seed: int = 7) -> dict:
    rng = random.Random(f"{seed}:{sheet}")
    sh = Sheet(variants)
    parts = []
    x = 0.0
    shapes = []
    for m in models:
        if cache is not None and m in cache:
            shape = cache[m]
        else:
            shape, _ = run_model(m, work)
            if cache is not None:
                cache[m] = shape
        shapes.append((m, shape))
    if "bom" in variants:
        shapes = []
        parts = draw_bom_sheet(sh, [(m, cache[m] if cache is not None and m in cache else run_model(m, work)[0])
                                    for m in models], rng)
    for m, shape in shapes:
        views = MODEL_VIEWS.get(m, DEFAULT_VIEWS)
        scaled = views[-1] if "view_scale" in variants else None
        p = draw_part(sh, m, shape, views, (x, 0.0), rng, scaled)
        parts.append(p)
        x = p["border"][2] + 20.0
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dxf = out_dir / f"{sheet}.dxf"
    sh.doc.saveas(dxf)
    ans = {"sheet": sheet, "dxf": dxf.name, "variants": list(variants), "parts": parts,
           "hidden": {"layer": sh.hidden_layer, "by": "layer_name" if "layer_hidden" in variants else "linetype"},
           "entities": sh.counts}
    (out_dir / f"{sheet}.answer.json").write_text(json.dumps(ans, ensure_ascii=False, indent=1), encoding="utf-8")
    return ans


def sheet_plan() -> List[Tuple[str, List[str], List[str]]]:
    base = [(m, [m], []) for m in model_names()]
    return base + [(s, ms, vs) for s, ms, vs in VARIANT_SHEETS]


def generate(out_dir: Path, work: Optional[Path] = None, only: Optional[Sequence[str]] = None) -> dict:
    """전 세트 생성 + 다시 읽기 검사. 반환: {"sheets": [...], "ok": n, "failed": [...]}."""
    out_dir = Path(out_dir)
    if work is None:
        with tempfile.TemporaryDirectory(prefix="eqtwin_ts_") as td:
            return generate(out_dir, Path(td), only)
    work = Path(work)
    cache: dict = {}
    sheets, failed = [], []
    for sheet, models, variants in sheet_plan():
        if only and sheet not in only:
            continue
        try:
            ans = make_sheet(sheet, models, variants, out_dir, work, cache)
            prob = reread_check(out_dir / ans["dxf"], ans)
            if prob:
                failed.append({"sheet": sheet, "problems": prob})
            sheets.append(sheet)
        except Exception as e:   # noqa: BLE001 - 시트별 실패를 기록하고 계속
            failed.append({"sheet": sheet, "problems": [f"{type(e).__name__}: {e}"]})
    summary = {"sheets": sheets, "ok": len(sheets) - len({f["sheet"] for f in failed if f["sheet"] in sheets}),
               "failed": failed, "variants": list(VARIANTS)}
    (out_dir / "testset.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def reread_check(dxf: Path, ans: dict) -> List[str]:
    """생성한 DXF를 ezdxf로 다시 읽어 레이어·종류별 개체 수와 치수 측정값이 정답과 맞는지."""
    doc = ezdxf.readfile(str(dxf))
    got: Dict[str, Dict[str, int]] = {}
    for e in doc.modelspace():
        got.setdefault(e.dxf.layer, {}).setdefault(e.dxftype(), 0)
        got[e.dxf.layer][e.dxftype()] += 1
    prob = []
    for layer, kinds in ans["entities"].items():
        for k, n in kinds.items():
            g = got.get(layer, {}).get(k, 0)
            if g != n:
                prob.append(f"{layer}/{k}: 기대 {n}, 읽음 {g}")
    meas = sorted(round(_dim_value(d), 3) for d in doc.modelspace().query("DIMENSION"))
    want = sorted(round(d["measured"], 3) for p in ans["parts"] for d in p["dims"])
    if meas != want:
        prob.append(f"치수 측정값 불일치: 기대 {want[:6]}…, 읽음 {meas[:6]}…")
    return prob


def _dim_value(d) -> float:
    """DIMENSION 실측값(dimlfac 반영). 도면 단위 길이 × 축척 보정."""
    m = d.get_measurement()
    m = m if isinstance(m, (int, float)) else abs(m)
    lfac = d.get_dim_style().dxf.get("dimlfac", 1.0)
    ov = d.override()
    lfac = ov.get("dimlfac", lfac)
    return m * lfac
