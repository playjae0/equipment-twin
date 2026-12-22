"""장면 입구 (계획서 11 3절): 도면 읽기 결과 → 장면, 조립 결과 → 장면. LLM은 쓰지 않는다."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import schema as SC

GAP = 30.0
DEPTH_RATIO = 0.1      # 깊이(두께)를 못 정한 부품의 가정 두께 = 아는 치수 중 작은 값 × 0.1 (경고와 함께)


def scale_source(views: List[dict]) -> str:
    """뷰의 축척 근거 → 장면 배율 출처."""
    whys = [v.get("scale_why") for v in views if v.get("kind", "view") == "view"] or \
        [v.get("scale_why") for v in views]
    if whys and all(w == "dims" for w in whys):
        return "drawing_dims"
    if any(w in ("dims", "neighbor") for w in whys):
        return "remaining_dims"
    if any(w == "title" for w in whys):
        return "title_scale"
    return "drawing_1to1"


def _arc_pt(c, r, a):
    return (c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)))


def _seg_ends(s: dict) -> Tuple[Tuple[float, float], Tuple[float, float], float]:
    """선·호 조각 → (시작, 끝, bulge). 호는 a0 → a1, ccw면 반시계."""
    if s["type"] == "line":
        p = s["p"]
        return (p[0], p[1]), (p[2], p[3]), 0.0
    a0, a1 = s["a0"], s["a1"]
    sweep = (a1 - a0) % 360.0 if s.get("ccw", True) else -((a0 - a1) % 360.0)
    if abs(sweep) < 1e-9:
        sweep = 360.0
    return _arc_pt(s["c"], s["r"], a0), _arc_pt(s["c"], s["r"], a1), math.tan(math.radians(sweep) / 4.0)


def profile_points(segs: List[dict], tol: float = 1e-3) -> Optional[List[List[float]]]:
    """이어진 조각 고리 → [[u, v, bulge], ...]. 끝이 다음 시작과 안 맞으면 조각을 뒤집어 잇는다. 못 이으면 None."""
    if not segs:
        return None
    ends = [_seg_ends(s) for s in segs]
    order = [ends[0]]
    rest = ends[1:]
    while rest:
        cur = order[-1][1]
        for i, (a, b, bg) in enumerate(rest):
            if math.dist(a, cur) <= tol:
                order.append((a, b, bg))
                break
            if math.dist(b, cur) <= tol:
                order.append((b, a, -bg))
                break
        else:
            return None
        rest.pop(i)
    if math.dist(order[-1][1], order[0][0]) > tol:
        return None
    return [[round(a[0], 4), round(a[1], 4), round(bg, 6)] for a, _b, bg in order]


def _outer_profile(part: dict) -> Optional[List[List[float]]]:
    loops = part["summary"].get("loops") or {}
    cand = [(v.get("area") or 0, k) for k, v in loops.items() if v.get("view") == "front" and v.get("parent") is None]
    if not cand:
        return None
    _area, key = max(cand)
    prof = (part.get("dwg") or {}).get("profiles", {}).get(key)
    if not prof:
        return None
    return profile_points(prof.get("segs") or [])


def part_node(part: dict, nid: str, parent: str, x: float, name: str = "") -> Tuple[dict, float]:
    """부품 하나 → 노드(외곽 상자 또는 정면 외곽 윤곽 압출). 돌려주는 값: (노드, 다음 부품 x 자리)."""
    s = part["summary"]
    size = list(s.get("size") or [None, None, None])
    notes = []
    known = [v for v in size if v]
    if not known:
        size, notes = [100.0, 100.0, 100.0], ["size_unknown"]
    else:
        for k in range(3):
            if not size[k]:
                size[k] = round(max(min(known) * DEPTH_RATIO, 1.0), 3)
                notes.append(("width", "depth", "height")[k] + "_assumed")
    w, d, h = (float(v) for v in size)
    shape = {"type": "box", "w": w, "d": d, "h": h}
    pts = None if "size_unknown" in notes else _outer_profile(part)
    if pts:
        us = [p[0] for p in pts]
        vs = [p[1] for p in pts]
        cu, v0 = (min(us) + max(us)) / 2, min(vs)
        pts = [[round(p[0] - cu, 4), round(p[1] - v0, 4), p[2]] for p in pts]
        if abs(SC.polygon_area([(p[0], p[1]) for p in pts])) > 1e-6 and (max(us) - min(us)) > 0:
            shape = {"type": "extrude", "plane": "XZ", "points": pts, "h": d}
        else:
            notes.append("profile_box")
    elif "size_unknown" not in notes:
        notes.append("profile_box")
    ss = scale_source(s.get("views") or [])
    if "size_unknown" in notes:
        ss = "ratio_only"
    pos_y = -d / 2 if shape["type"] == "extrude" else 0.0
    node = {"id": nid, "parent": parent, "kind": "part", "name": name, "shape": shape,
            "pos": [round(x + w / 2, 4), round(pos_y, 4), 0.0], "rot": [0.0, 0.0, 0.0],
            "scale_source": ss, "grade": "inferred", "note": notes}
    return node, x + w + GAP


def from_read(res: dict, name: str = "") -> dict:
    """도면 읽기 결과(read.run.read_file) → 장면. 부품은 x 방향으로 30 mm 띄워 늘어놓는다."""
    from ..assy.run import title_info
    sheets = {s["id"]: s for s in res["s1"]["sheets"]}
    root = {"id": "EQ", "parent": None, "kind": "equipment", "name": name, "pos": [0.0, 0.0, 0.0],
            "rot": [0.0, 0.0, 0.0], "scale_source": "drawing_dims", "grade": "inferred"}
    nodes, x = [root], 0.0
    multi = len(sheets) > 1
    for p in res["parts"]:
        ti = title_info(sheets.get(p["sheet"], {}))
        nid = (f"{p['sheet']}.{p['part']}" if multi else p["part"])
        n, x = part_node(p, nid, "EQ", x, ti["title"] or nid)
        n["dwg_no"], n["rev"] = ti["dwg_no"], ti["rev"]
        n["src"] = {"sheet": p["sheet"], "part": p["part"]}   # 읽기 결과 부품(장면 → CAD 연결용)
        nodes.append(n)
    if len(nodes) > 1:
        srcs = {n["scale_source"] for n in nodes[1:]}
        root["scale_source"] = srcs.pop() if len(srcs) == 1 else "remaining_dims"
    return {"format": SC.FORMAT, "units": "mm", "source": {"kind": "dxf", "file": name}, "nodes": nodes}


def from_dxf(path) -> dict:
    from ..read import run as RR
    return from_read(RR.read_file(path), Path(path).stem)


def _ref_path(stem: str, sources: List[str], out: Optional[Path], models: Optional[Path]) -> Optional[Path]:
    cands = []
    if "llm" in sources and out is not None:
        cands.append(Path(out) / "parts" / stem / "model.step")
    if models is not None:
        d = Path(models) / stem
        cands += [d / "model.step"] + sorted(d.glob("*/model.step"))
    return next((c for c in cands if c.exists()), None)


def from_assembly(rep: dict, out: Optional[Path] = None, models: Optional[Path] = None, name: str = "") -> dict:
    """조립 결과(assy.run.assemble의 rep 또는 assembly.json) → 장면. 실솔리드로 놓인 부품은 그 STEP을 ref로,
    상자로 놓인 부품은 box로. 위치는 배치 외곽(corner·size)을 그대로 쓴다."""
    nodes = [{"id": "EQ", "parent": None, "kind": "equipment", "name": name, "pos": [0.0, 0.0, 0.0],
              "rot": [0.0, 0.0, 0.0], "scale_source": "drawing_dims", "grade": "inferred"}]
    for u in rep.get("units", []):
        nodes.append({"id": u["id"], "parent": "EQ", "kind": "unit", "name": u.get("title") or u["id"],
                      "dwg_no": u.get("dwg_no") or "", "rev": u.get("rev") or "", "pos": [0.0, 0.0, 0.0],
                      "rot": [0.0, 0.0, 0.0], "scale_source": "drawing_dims", "grade": "inferred"})
        for it in u.get("items", []):
            for ins in it.get("instances", []):
                c, s = ins["corner"], ins["size"]
                rz = float(ins.get("rot_z", 0) or 0)
                src = ins.get("source", "")
                ref = _ref_path(it.get("drawing") or "", [src], out, models) if src in ("llm", "models", "solid") else None
                if ref is not None:
                    w0, d0 = (s[1], s[0]) if int(round(rz / 90.0)) % 2 else (s[0], s[1])
                    shape = {"type": "ref", "path": str(ref), "w": w0, "d": d0, "h": s[2]}
                    rot = [0.0, 0.0, rz]
                else:
                    shape = {"type": "box", "w": s[0], "d": s[1], "h": s[2]}
                    rot = [0.0, 0.0, 0.0]
                nodes.append({"id": ins["id"], "parent": u["id"], "kind": "part", "name": it.get("name") or ins["id"],
                              "dwg_no": it.get("dwg_no") or "", "rev": it.get("rev") or "", "item_no": str(it.get("no", "")),
                              "shape": shape, "pos": [c[0] + s[0] / 2, c[1] + s[1] / 2, c[2]], "rot": rot,
                              "scale_source": "drawing_dims", "grade": "inferred",
                              "note": ([] if ref is not None else ["box_" + (src or "placed")])})
    return {"format": SC.FORMAT, "units": "mm", "source": {"kind": "assembly", "file": name}, "nodes": nodes}
