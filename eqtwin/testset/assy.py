"""조립 시험 세트(R29, T3·T4): 정답 위치를 아는 조립도 + 부품도 + 정답 JSON.

조립도 한 장 = 부품 솔리드를 정답 위치에 놓은 합친 형상의 삼면도(보이는 선·숨은선), 부품마다 풍선(지시선 끝은
정면도 부품 외곽 상자 가운데), 부품표(NO·NAME·DWG NO·REV·QTY·TYPE). 부품도는 MAKE이고 has_drawing인 부품만
따로 DXF(표제란에 DWG NO·REV). 구매품(BUY)은 상자 솔리드로 조립도에만 그린다.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cadquery as cq

from ..cad import export as E
from ..cad.hlr import item_bbox, shift
from .gen import DEFAULT_VIEWS, GAP, MARGIN, MODEL_VIEWS, TITLE_H, TITLE_W, Sheet, draw_part, layout, run_model, view_items

BOM_W = 170.0
BOM_COLS = (0.0, 12.0, 64.0, 110.0, 125.0, 140.0)
BOM_HEAD = ("NO", "NAME", "DWG NO", "REV", "QTY", "TYPE")

# 부품: (번호, 모델 이름 또는 ("box", 크기), 이름, 도면번호, 개정, 종류, 부품도 있음, 위치들(외곽 최소점, mm))
ASSEMBLIES: Dict[str, dict] = {
    "a01_bracket_unit": {
        "dwg_no": "EQ-A01", "rev": "B", "bom_cols": BOM_HEAD,
        "parts": [
            ("1", "m05_pocket_plate", "BASE PLATE", "EQ-A01-001", "A", "MAKE", True, [(0, 0, 0)]),
            ("2", "m01_l_bracket", "L BRACKET", "EQ-A01-002", "B", "MAKE", True, [(5, 10, 15)]),
            ("3", "m14_cone_nozzle", "NOZZLE", "EQ-A01-003", "A", "MAKE", True, [(88, 20, 15)]),
        ]},
    "a02_rail_unit": {
        "dwg_no": "EQ-A02", "rev": "A", "bom_cols": BOM_HEAD,
        "parts": [
            ("1", "m12_guide_rail", "GUIDE RAIL", "EQ-A02-001", "A", "MAKE", True, [(0, 0, 0)]),
            ("2", "m13_bearing_housing", "BEARING HOUSING", "EQ-A02-002", "C", "MAKE", True, [(65, -10, 30)]),
            ("3", ("box", (40.0, 40.0, 50.0)), "MOTOR", "MTR-40", "", "BUY", False, [(168, 0, 30)]),
            ("4", "m06_blind_hole_block", "STOPPER", "EQ-A02-004", "A", "MAKE", False, [(0, 0, 30)]),
        ]},
    "a03_cover_unit": {
        "dwg_no": "", "rev": "", "bom_cols": ("NO", "NAME", "QTY"),
        "parts": [
            ("1", "m05_pocket_plate", "M05_POCKET_PLATE", "", "", "MAKE", True, [(0, 0, 0)]),
            ("2", "m06_blind_hole_block", "M06_BLIND_HOLE_BLOCK", "", "", "MAKE", True, [(0, 0, 15), (60, 40, 15)]),
            ("3", "m15_tab_cover", "M15_TAB_COVER", "", "", "MAKE", True, [(-5, 5, 45)]),
        ]},
    "a04_turned_unit": {          # 부품도와 다른 방향(Z축 90°·180°)으로 놓인 부품
        "dwg_no": "EQ-A04", "rev": "A", "bom_cols": BOM_HEAD,
        "parts": [
            ("1", "m12_guide_rail", "BASE RAIL", "EQ-A04-001", "A", "MAKE", True, [(0, 0, 0)]),
            ("2", "m01_l_bracket", "L BRACKET", "EQ-A04-002", "A", "MAKE", True, [(10, -5, 30, 90)]),
            ("3", "m10_slope_block", "SLOPE BLOCK", "EQ-A04-003", "B", "MAKE", True, [(110, -5, 30, 180)]),
        ]},
}


def _solid(model, work: Path, cache: dict):
    if isinstance(model, tuple):
        sx, sy, sz = model[1]
        return cq.Workplane("XY").box(sx, sy, sz, centered=False).val()
    if model not in cache:
        cache[model] = E.to_origin(run_model(model, work)[0])
    return cache[model]


def _proj_min(view: str, b: Sequence[float], size: Sequence[float]) -> Tuple[float, float]:
    """부품 외곽 [x0,y0,z0,x1,y1,z1] → 그 뷰 국소 좌표에서의 최소점(u, v)."""
    x0, y0, z0, x1, y1, z1 = b
    dx, dy, dz = size
    return {"front": (x0, z0), "back": (dx - x1, z0), "top": (x0, y0), "bottom": (x0, dy - y1),
            "right": (y0, z0), "left": (dy - y1, z0)}[view]


def _bom(sh: Sheet, x0: float, y0: float, rows: List[Tuple[str, ...]], cols: Sequence[str], rh: float = 7.0) -> float:
    xs = [BOM_COLS[BOM_HEAD.index(c)] for c in cols]
    w = BOM_W
    n = len(rows) + 1
    y1 = y0 + n * rh
    sh.rect(x0, y0, x0 + w, y1, "TITLE")
    for k in range(1, n):
        sh.msp.add_line((x0, y0 + k * rh), (x0 + w, y0 + k * rh), dxfattribs={"layer": "TITLE"})
    for cx in xs[1:]:
        sh.msp.add_line((x0 + cx, y0), (x0 + cx, y1), dxfattribs={"layer": "TITLE"})
    for k, row in enumerate([tuple(cols)] + list(rows)):
        yy = y1 - (k + 1) * rh + 2
        for cx, val in zip(xs, row):
            if val:
                sh.text(val, (x0 + cx + 2, yy), 3.0)
    return y1


def make_assembly(name: str, out_dir: Path, work: Path, cache: Optional[dict] = None, seed: int = 11) -> dict:
    spec = ASSEMBLIES[name]
    cache = {} if cache is None else cache
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(f"{seed}:{name}")
    placed, truth_parts = [], []
    for no, model, pname, dwg, rev, typ, has_dwg, poss in spec["parts"]:
        s = _solid(model, work, cache)
        boxes = []
        for pz in poss:
            x, y, z = pz[:3]
            r = s if len(pz) < 4 or not pz[3] else E.to_origin(s.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), pz[3]))
            t = r.translate(cq.Vector(x, y, z))
            placed.append(t)
            bb = t.BoundingBox()
            boxes.append([bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax])
        truth_parts.append({"no": no, "name": pname, "dwg_no": dwg, "rev": rev, "qty": len(poss), "type": typ,
                            "model": model if isinstance(model, str) else None, "has_drawing": has_dwg,
                            "boxes": boxes})
    comp = cq.Compound.makeCompound(placed)
    cb = comp.BoundingBox()
    o = (cb.xmin, cb.ymin, cb.zmin)
    size = (cb.xlen, cb.ylen, cb.zlen)
    for p in truth_parts:
        p["boxes"] = [[round(b[i] - o[i % 3], 4) for i in range(6)] for b in p["boxes"]]
    sh = Sheet(())
    views = DEFAULT_VIEWS
    items, ext = {}, {}
    for v in views:
        it = view_items(comp, v)
        items[v] = it
        bb = item_bbox(it["visible"] + it["hidden"])
        ext[v] = (bb[2], bb[3])
    pos = layout(views, ext, "third")
    x0v = min(p[0] for p in pos.values())
    y0v = min(p[1] for p in pos.values())
    ox, oy = -x0v + MARGIN + 40, -y0v + MARGIN + TITLE_H + 60
    pos = {k: (p[0] + ox, p[1] + oy) for k, p in pos.items()}
    for v in views:
        px, py = pos[v]
        sh.items(shift(items[v]["visible"], px, py), "OUTLINE", rng)
        sh.items(shift(items[v]["hidden"], px, py), sh.hidden_layer, rng)
    # 풍선: 정면도 위쪽에 번호 순서로, 지시선 끝 = 부품 정면 외곽 상자 가운데
    fx, fy = pos["front"]
    top_y = fy + ext["front"][1]
    bal = []
    for k, p in enumerate(truth_parts):
        b = p["boxes"][0]
        u0, v0 = _proj_min("front", b, size)
        w, h = b[3] - b[0], b[5] - b[2]
        tip = (fx + u0 + w / 2, fy + v0 + h / 2)
        c = (fx - 25 + 22 * k, top_y + 18 + 8 * (k % 2))
        sh.balloon(c, p["no"], tip)
        bal.append({"no": p["no"], "tip": [round(tip[0] - fx, 4), round(tip[1] - fy, 4)]})
    xs = [pos[v][0] for v in views] + [pos[v][0] + ext[v][0] for v in views]
    ys = [pos[v][1] for v in views] + [pos[v][1] + ext[v][1] for v in views]
    bx0, by0 = 0.0, 0.0
    bx1 = max(max(xs) + MARGIN + 20, BOM_W + 2 * MARGIN + 40)
    by1 = max(ys) + MARGIN + 40
    rows = []
    for p in truth_parts:
        vals = {"NO": p["no"], "NAME": p["name"], "DWG NO": p["dwg_no"], "REV": p["rev"], "QTY": str(p["qty"]),
                "TYPE": p["type"]}
        rows.append(tuple(vals[c] for c in spec["bom_cols"]))
    tx0, ty0 = bx1 - BOM_W, by0
    bom_top = _bom(sh, tx0, ty0 + TITLE_H, rows, spec["bom_cols"])
    by1 = max(by1, bom_top + MARGIN)
    sh.rect(bx0, by0, bx1, by1, "BORDER")
    sh.rect(tx0, ty0, bx1, ty0 + TITLE_H, "TITLE")
    sh.text("ASSY " + name.upper(), (tx0 + 4, ty0 + 20), 4)
    if spec["dwg_no"]:
        sh.text(f"DWG NO {spec['dwg_no']}", (tx0 + 4, ty0 + 12), 2.5)
    if spec["rev"]:
        sh.text(f"REV {spec['rev']}", (tx0 + 70, ty0 + 12), 2.5)
    sh.text("SCALE 1:1", (tx0 + 4, ty0 + 4), 2.5)
    sh.projection_symbol(tx0 + 140, ty0 + 15, "third")
    adir = out_dir / name
    adir.mkdir(parents=True, exist_ok=True)
    sh.doc.saveas(adir / f"{name}.dxf")
    # 부품도
    for (no, model, pname, dwg, rev, typ, has_dwg, poss), tp in zip(spec["parts"], truth_parts):
        if not (has_dwg and typ == "MAKE" and isinstance(model, str)):
            continue
        ps = Sheet(())
        r = draw_part(ps, pname, _solid(model, work, cache), MODEL_VIEWS.get(model, DEFAULT_VIEWS), (0.0, 0.0),
                      random.Random(f"{seed}:{model}"))
        bxr = r["border"]
        ttx0, tty0 = bxr[2] - TITLE_W, bxr[1]
        if dwg:
            ps.text(f"DWG NO {dwg}", (ttx0 + 4, tty0 + 12), 2.5)
        if rev:
            ps.text(f"REV {rev}", (ttx0 + 60, tty0 + 12), 2.5)
        stem = dwg if dwg else pname.lower()
        ps.doc.saveas(adir / f"{stem}.dxf")
        tp["file"] = f"{stem}.dxf"
    ans = {"name": name, "dwg_no": spec["dwg_no"], "rev": spec["rev"], "size": [round(x, 4) for x in size],
           "parts": truth_parts, "balloons": bal}
    (adir / "assembly.answer.json").write_text(json.dumps(ans, ensure_ascii=False, indent=1), encoding="utf-8")
    return ans


def write_part_models(name: str, out_dir: Path, work: Path, cache: Optional[dict] = None) -> Path:
    """부품도가 있는 부품의 정답 STEP을 <out>/<도면 이름>/model.step으로(사람이 고친 코드·이전 model 결과 대신)."""
    cache = {} if cache is None else cache
    spec = ASSEMBLIES[name]
    root = Path(out_dir)
    for no, model, pname, dwg, rev, typ, has_dwg, poss in spec["parts"]:
        if has_dwg and typ == "MAKE" and isinstance(model, str):
            stem = dwg if dwg else pname.lower()
            E.write_step(_solid(model, work, cache), root / stem / "model.step")
    return root


def generate(out_dir: Path, work: Optional[Path] = None, only: Optional[Sequence[str]] = None) -> List[dict]:
    work = Path(work) if work else Path(out_dir) / "_work"
    cache: dict = {}
    return [make_assembly(n, out_dir, work, cache) for n in ASSEMBLIES if not only or n in only]
