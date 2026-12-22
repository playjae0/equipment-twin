"""장면 → CadQuery 솔리드 → STEP·glb·삼면도 DXF (계획서 11 E6).

좌표: mm. 노드의 pos·rot은 부모 기준이고, 회전은 X → Y → Z 순서(도)로 노드 원점에서 한 뒤 옮긴다.
형상의 국소 원점: box·cylinder·ref는 바닥면 가운데, extrude는 윤곽 좌표 그대로(평면 XY: 윤곽 (u, v) → (x, y), +z로 밂;
XZ: (x, z), +y로 밂; YZ: (y, z), +x로 밂).
"""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cadquery as cq

from . import schema as SC

GRADE_TEXT = {"precise": "PRECISE", "inferred": "INFERRED", "hand": "HAND"}


def _plane_xyz(plane: str, u: float, v: float) -> cq.Vector:
    return {"XY": cq.Vector(u, v, 0), "XZ": cq.Vector(u, 0, v), "YZ": cq.Vector(0, u, v)}[plane]


def _plane_dir(plane: str) -> cq.Vector:
    return {"XY": cq.Vector(0, 0, 1), "XZ": cq.Vector(0, 1, 0), "YZ": cq.Vector(1, 0, 0)}[plane]


def bulge_mid(p0: Tuple[float, float], p1: Tuple[float, float], b: float) -> Tuple[float, float]:
    """호 한 조각의 가운데 점. bulge > 0이면 시작 → 끝 반시계 방향 호(DXF와 같은 뜻)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    c = math.hypot(dx, dy)
    mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
    s = b * c / 2.0
    return (mx + dy / c * s, my - dx / c * s)


def extrude_solid(sh: dict) -> cq.Shape:
    plane, pts = sh.get("plane", "XY"), sh["points"]
    edges = []
    n = len(pts)
    for i in range(n):
        p0, p1 = pts[i], pts[(i + 1) % n]
        a, b = (p0[0], p0[1]), (p1[0], p1[1])
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-9:
            continue
        bg = p0[2] if len(p0) > 2 else 0.0
        if abs(bg) > 1e-9:
            m = bulge_mid(a, b, bg)
            edges.append(cq.Edge.makeThreePointArc(_plane_xyz(plane, *a), _plane_xyz(plane, *m), _plane_xyz(plane, *b)))
        else:
            edges.append(cq.Edge.makeLine(_plane_xyz(plane, *a), _plane_xyz(plane, *b)))
    face = cq.Face.makeFromWires(cq.Wire.assembleEdges(edges))
    return cq.Solid.extrudeLinear(face, _plane_dir(plane) * float(sh["h"]))


def _bottom_center(s: cq.Shape) -> cq.Shape:
    bb = s.BoundingBox()
    return s.translate(cq.Vector(-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin))


def local_solid(sh: dict, base: Optional[Path] = None) -> cq.Shape:
    """노드 형상 → 국소 좌표 솔리드. ref 파일을 못 읽으면 외곽 상자(경고는 부르는 쪽)."""
    t = sh["type"]
    if t == "box":
        return cq.Solid.makeBox(sh["w"], sh["d"], sh["h"]).translate(cq.Vector(-sh["w"] / 2, -sh["d"] / 2, 0))
    if t == "cylinder":
        r, h = sh["d"] / 2.0, sh["h"]
        ax = sh.get("axis", "z")
        if ax == "z":
            return cq.Solid.makeCylinder(r, h, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1))
        if ax == "x":
            return cq.Solid.makeCylinder(r, h, cq.Vector(-h / 2, 0, r), cq.Vector(1, 0, 0))
        return cq.Solid.makeCylinder(r, h, cq.Vector(0, -h / 2, r), cq.Vector(0, 1, 0))
    if t == "extrude":
        return extrude_solid(sh)
    p = Path(sh["path"])
    if not p.is_absolute() and base is not None:
        p = base / p
    if p.suffix.lower() in (".step", ".stp") and p.exists():
        from ..cad import export as E
        return _bottom_center(E.load(p))
    return local_solid({"type": "box", "w": sh["w"], "d": sh["d"], "h": sh["h"]})


def _place(s: cq.Shape, n: dict) -> cq.Shape:
    rx, ry, rz = n.get("rot", [0, 0, 0])
    o = cq.Vector(0, 0, 0)
    if rx:
        s = s.rotate(o, cq.Vector(1, 0, 0), rx)
    if ry:
        s = s.rotate(o, cq.Vector(0, 1, 0), ry)
    if rz:
        s = s.rotate(o, cq.Vector(0, 0, 1), rz)
    return s.translate(cq.Vector(*n.get("pos", [0, 0, 0])))


def world_solids(scene: dict, base: Optional[Path] = None) -> Dict[str, cq.Shape]:
    """노드 ID → 장면 좌표 솔리드(형상이 있는 노드만). 부모의 회전·이동을 차례로 더한다."""
    by = {n["id"]: n for n in scene["nodes"]}
    out = {}
    for n in scene["nodes"]:
        if not n.get("shape"):
            continue
        s = _place(local_solid(n["shape"], base), n)
        p = n.get("parent")
        while p is not None and p in by:
            s = _place(s, by[p])
            p = by[p].get("parent")
        out[n["id"]] = s
    return out


def compound(scene: dict, base: Optional[Path] = None) -> cq.Shape:
    ws = list(world_solids(scene, base).values())
    return cq.Compound.makeCompound(ws)


def _extras(n: dict) -> dict:
    ex = {"id": n["id"], "kind": n["kind"], "grade": n["grade"], "scale_source": n["scale_source"]}
    for k in ("name", "dwg_no", "rev", "item_no", "tag"):
        if n.get(k):
            ex[k] = n[k]
    if n.get("shape"):
        ex["source"] = {"ref": "models"}.get(n["shape"]["type"], "scene_" + n["shape"]["type"])
    return ex


def write_glb(scene: dict, out, base: Optional[Path] = None) -> Path:
    """노드 계층 그대로 glb(단위 m). 트윈 화면(load_scene)이 노드 ID·도면번호·등급을 읽는다."""
    from ..cad import export as E
    ws = world_solids(scene, base)

    def tree(n: dict) -> dict:
        d = {"name": n.get("name") or n["id"], "extras": _extras(n),
             "children": [tree(c) for c in SC.children(scene, n["id"])]}
        if n["id"] in ws:
            d["shape"] = ws[n["id"]]
        return d
    roots = SC.children(scene, None)
    root = tree(roots[0]) if len(roots) == 1 else {"name": "scene", "extras": {"id": "SCENE"},
                                                   "children": [tree(r) for r in roots]}
    return E.write_glb_tree(root, out)


def write_step(scene: dict, out, base: Optional[Path] = None) -> Path:
    from ..cad import export as E
    return E.write_step(compound(scene, base), out)


def write_dxf(scene: dict, out, base: Optional[Path] = None, title: str = "") -> dict:
    """장면 전체를 한 부품처럼 삼면도(정면·평면·우측면, 3각법)로, 외형 치수와 원 지름 치수를 넣어 DXF로.
    표제란에 등급·배율 출처를 적는다. 돌려주는 값: 뷰 외곽·치수 목록(다시 읽기 대조용)."""
    from ..cad import export as E
    from ..testset import gen as G
    shp = E.to_origin(compound(scene, base))
    sh = G.Sheet(())
    name = title or (SC.children(scene, None)[0].get("name") or SC.children(scene, None)[0]["id"])
    ans = G.draw_part(sh, name, shp, ["front", "top", "right"], (0.0, 0.0), random.Random(0))
    if len(world_solids(scene, base)) > 1:
        # 떨어진 부품이 여럿이면 뷰마다 외형 테두리를 그어 한 뷰로 읽히게 한다(설비 외형 = 장면 외곽)
        for v, b in ans["view_boxes"].items():
            sh.rect(b[0], b[1], b[2], b[3], "OUTLINE")
    grades = sorted({n["grade"] for n in SC.parts(scene)})
    srcs = sorted({n["scale_source"] for n in SC.parts(scene)})
    bx0, by0, bx1, _ = ans["border"]
    tx0 = bx1 - G.TITLE_W
    sh.text("GRADE " + "/".join(GRADE_TEXT[g] for g in grades), (tx0 + 4, by0 + G.TITLE_H + 4), 3)
    sh.text("SIZE FROM " + "/".join(s.upper() for s in srcs), (tx0 + 4, by0 + G.TITLE_H + 9), 3)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sh.doc.saveas(out)
    return {"dxf": str(out), "size": ans["size"], "views": {k: v.get("extent") for k, v in ans["views"].items()},
            "dims": ans["dims"]}


def export_all(scene: dict, out_dir, base: Optional[Path] = None) -> dict:
    """scene.json·scene.step·scene.glb·scene.dxf를 out_dir에. 실패한 산출물은 건너뛰고 경고."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rep = {"files": {}, "warnings": []}
    SC.save(scene, out / "scene.json")
    rep["files"]["scene.json"] = True
    for name, fn in (("scene.step", write_step), ("scene.glb", write_glb), ("scene.dxf", write_dxf)):
        try:
            fn(scene, out / name, base)
            rep["files"][name] = True
        except Exception as e:  # noqa: BLE001 - 한 산출물이 실패해도 나머지는 낸다(원칙 8)
            rep["files"][name] = False
            rep["warnings"].append({"code": "export_failed", "file": name, "error": f"{type(e).__name__}: {e}"[:200]})
    return rep
