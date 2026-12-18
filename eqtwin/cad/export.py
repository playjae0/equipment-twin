"""CadQuery 형상 → STEP·glTF(glb)·화면 뷰어 입력, 부피·외곽·부피 IoU."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cadquery as cq

EMPTY_MODEL = {"meshes": {}, "instances": [], "bounds": [[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]], "joints": []}
IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def as_shape(obj) -> cq.Shape:
    if isinstance(obj, cq.Shape):
        return obj
    if isinstance(obj, cq.Workplane):
        vals = [v for v in obj.vals() if isinstance(v, cq.Shape)]
        return vals[0] if len(vals) == 1 else cq.Compound.makeCompound(vals)
    if isinstance(obj, (str, Path)):
        return load(obj)
    return cq.Shape.cast(obj)


def load(path) -> cq.Shape:
    p = str(path)
    if p.lower().endswith((".brep", ".brp")):
        return cq.Shape.importBrep(p)
    return cq.importers.importStep(p).val()


def stats(shape) -> dict:
    s = as_shape(shape)
    bb = s.BoundingBox()
    return {"volume": round(s.Volume(), 4), "n_solids": len(s.Solids()), "valid": bool(s.isValid()),
            "bbox": [round(v, 4) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)]}


def volume_iou(a, b) -> float:
    """부피 IoU = vol(A∩B)/vol(A∪B). 같은 좌표계(외곽 최소점이 원점)라고 본다."""
    sa, sb = as_shape(a), as_shape(b)
    inter = sa.intersect(sb).Volume()
    union = sa.Volume() + sb.Volume() - inter
    return 0.0 if union <= 0 else round(max(0.0, min(1.0, inter / union)), 4)


def to_origin(shape) -> cq.Shape:
    s = as_shape(shape)
    bb = s.BoundingBox()
    return s.translate(cq.Vector(-bb.xmin, -bb.ymin, -bb.zmin))


def mesh(shape, tol: float = 0.1, angular: float = 0.2) -> Tuple[List[float], List[int]]:
    vs, fs = as_shape(shape).tessellate(tol, angular)
    v = [round(c, 4) for p in vs for c in (p.x, p.y, p.z)]
    f = [int(i) for t in fs for i in t]
    return v, f


def viewer_payload(parts: Sequence[Tuple[str, object]], tol: float = 0.1) -> dict:
    """[(부품 이름, 형상)] → 화면 WebGL 뷰어(viewer.js) 입력. 형상은 이미 놓일 자리 좌표로 들어온다."""
    meshes: Dict[str, dict] = {}
    inst = []
    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    for i, (name, shp) in enumerate(parts):
        s = as_shape(shp)
        v, f = mesh(s, tol)
        if not f:
            continue
        meshes[name] = {"v": v, "f": f, "class": "part", "color_index": i}
        inst.append({"key": name, "unit": name, "m": IDENTITY})
        bb = s.BoundingBox()
        lo = [min(lo[0], bb.xmin), min(lo[1], bb.ymin), min(lo[2], bb.zmin)]
        hi = [max(hi[0], bb.xmax), max(hi[1], bb.ymax), max(hi[2], bb.zmax)]
    if not inst:
        return dict(EMPTY_MODEL)
    return {"meshes": meshes, "instances": inst, "bounds": [[round(x, 4) for x in lo], [round(x, 4) for x in hi]],
            "joints": []}


def write_glb(parts: Sequence[Tuple[str, object]], out, tol: float = 0.1) -> Optional[Path]:
    """부품별 mesh를 glb 한 파일로. 빈 장면이면 쓰지 않고 None."""
    import numpy as np
    import trimesh
    scene = trimesh.Scene()
    for name, shp in parts:
        v, f = mesh(shp, tol)
        if not f:
            continue
        scene.add_geometry(trimesh.Trimesh(np.asarray(v, float).reshape(-1, 3), np.asarray(f, int).reshape(-1, 3),
                                           process=False), node_name=name, geom_name=name)
    if not scene.geometry:
        return None
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    scene.export(str(out))
    return out


def write_step(shape, out) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    as_shape(shape).exportStep(str(out))
    return out
