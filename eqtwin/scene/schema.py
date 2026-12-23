"""공통 장면 파일 scene-1.0 (계획서 11 2.1~2.3): 형식 검사·읽기·쓰기.

오류는 필수 항목이 깨졌을 때만 낸다(원칙 8). 선택 항목이 없거나 이상하면 비우고 경고만 남긴다.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FORMAT = "scene-1.0"
KINDS = ("equipment", "unit", "part")
SHAPES = ("box", "cylinder", "extrude", "ref")
PLANES = ("XY", "XZ", "YZ")
AXES = ("x", "y", "z")
GRADES = ("precise", "inferred", "hand")
SCALE_SOURCES = ("drawing_dims", "title_scale", "remaining_dims", "drawing_1to1", "user_input", "ratio_only")
SOURCES = ("dxf", "scan", "ppt", "hand", "assembly")
OPTIONAL_NODE = ("name", "dwg_no", "rev", "item_no", "tag", "note")


class SceneError(ValueError):
    """필수 항목이 깨진 장면. errors에 (경로, 코드) 목록."""

    def __init__(self, errors: List[Tuple[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{p}: {c}" for p, c in errors[:8]))


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _vec3(x: Any) -> bool:
    return isinstance(x, (list, tuple)) and len(x) == 3 and all(_num(v) for v in x)


def _pos(x: Any) -> bool:
    return _num(x) and x > 0


def _check_shape(sh: Any, where: str, err: List[Tuple[str, str]]) -> None:
    if not isinstance(sh, dict) or sh.get("type") not in SHAPES:
        err.append((where, "shape_type"))           # 자유 메시 등 정해진 4종이 아닌 형상
        return
    t = sh["type"]
    if t == "box" and not all(_pos(sh.get(k)) for k in ("w", "d", "h")):
        err.append((where, "box_size"))
    elif t == "cylinder":
        if not (_pos(sh.get("d")) and _pos(sh.get("h"))):
            err.append((where, "cylinder_size"))
        if sh.get("axis", "z") not in AXES:
            err.append((where, "cylinder_axis"))
    elif t == "extrude":
        pts = sh.get("points")
        if sh.get("plane", "XY") not in PLANES:
            err.append((where, "extrude_plane"))
        if not _pos(sh.get("h")):
            err.append((where, "extrude_h"))
        if not (isinstance(pts, list) and len(pts) >= 3 and
                all(isinstance(p, (list, tuple)) and len(p) in (2, 3) and all(_num(v) for v in p) for p in pts)):
            err.append((where, "extrude_points"))
        elif abs(profile_area(pts)) <= 1e-9:
            err.append((where, "extrude_area"))
    elif t == "ref":
        if not isinstance(sh.get("path"), str) or not sh["path"]:
            err.append((where, "ref_path"))
        if not all(_pos(sh.get(k)) for k in ("w", "d", "h")):
            err.append((where, "ref_size"))


def profile_area(pts: List[list]) -> float:
    """윤곽 넓이(호 조각 포함). 점의 세 번째 값 = bulge(시작 → 다음 점 호, 양수 = 반시계)."""
    a = polygon_area([(p[0], p[1]) for p in pts])
    n = len(pts)
    for i in range(n):
        b = pts[i][2] if len(pts[i]) > 2 else 0.0
        if abs(b) > 1e-12:
            c = math.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1])
            th = 4 * math.atan(abs(b))
            if c > 0 and math.sin(th / 2) > 1e-12:
                r = c / (2 * math.sin(th / 2))
                a += math.copysign(r * r / 2 * (th - math.sin(th)), b)
    return a


def polygon_area(pts: List[Tuple[float, float]]) -> float:
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def check(scene: Any) -> Dict[str, List]:
    """{errors: [(경로, 코드)], warnings: [(경로, 코드)]}. errors가 비면 쓸 수 있는 장면."""
    err: List[Tuple[str, str]] = []
    warn: List[Tuple[str, str]] = []
    if not isinstance(scene, dict):
        return {"errors": [("", "not_object")], "warnings": []}
    if scene.get("format") != FORMAT:
        err.append(("format", "format"))
    if scene.get("units", "mm") != "mm":
        err.append(("units", "units"))
    nodes = scene.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        err.append(("nodes", "nodes_empty"))
        return {"errors": err, "warnings": warn}
    ids = {}
    for i, n in enumerate(nodes):
        w = f"nodes[{i}]"
        if not isinstance(n, dict):
            err.append((w, "node_not_object"))
            continue
        nid = n.get("id")
        if not isinstance(nid, str) or not nid:
            err.append((w + ".id", "id_missing"))
            continue
        if nid in ids:
            err.append((w + ".id", "id_duplicate"))
        ids[nid] = n
        if n.get("kind") not in KINDS:
            err.append((w + ".kind", "kind"))
        if not _vec3(n.get("pos", [0, 0, 0])) or not _vec3(n.get("rot", [0, 0, 0])):
            err.append((w + ".pos", "pos_rot"))
        if n.get("kind") == "part":
            _check_shape(n.get("shape"), w + ".shape", err)
        elif n.get("shape") is not None:
            _check_shape(n["shape"], w + ".shape", err)
        if n.get("scale_source") not in SCALE_SOURCES:
            err.append((w + ".scale_source", "scale_source"))
        if n.get("grade") not in GRADES:
            err.append((w + ".grade", "grade"))
        if n.get("scale_source") == "ratio_only":
            warn.append((w, "ratio_only"))
        for k in ("name", "dwg_no", "rev", "item_no", "tag"):
            if n.get(k) not in (None, "") and not isinstance(n.get(k), str):
                warn.append((w + "." + k, "not_text"))
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or not isinstance(n.get("id"), str):
            continue
        p = n.get("parent")
        if p is not None and p not in ids:
            err.append((f"nodes[{i}].parent", "parent_missing"))
        # 부모를 따라 올라가다 자기로 돌아오면 고리
        seen, cur = set(), n
        while isinstance(cur, dict) and cur.get("parent") is not None:
            if cur["id"] in seen:
                err.append((f"nodes[{i}].parent", "parent_cycle"))
                break
            seen.add(cur["id"])
            cur = ids.get(cur["parent"])
    if not any(isinstance(n, dict) and n.get("kind") == "part" for n in nodes):
        warn.append(("nodes", "no_part"))
    for j, u in enumerate(scene.get("underlays") or []):
        if not (isinstance(u, dict) and isinstance(u.get("path"), str)):
            warn.append((f"underlays[{j}]", "underlay_bad"))
    for j, r in enumerate(scene.get("scale_refs") or []):
        if not (isinstance(r, dict) and _vec3(r.get("a")) and _vec3(r.get("b")) and _pos(r.get("length"))):
            warn.append((f"scale_refs[{j}]", "scale_ref_bad"))
    return {"errors": err, "warnings": warn}


def normalize(scene: dict) -> dict:
    """검사를 통과한 장면에 기본값을 채운 사본(pos·rot 0, 선택 항목은 빈 칸)."""
    s = copy.deepcopy(scene)
    s.setdefault("units", "mm")
    s.setdefault("underlays", [])
    s.setdefault("scale_refs", [])
    for n in s["nodes"]:
        n.setdefault("parent", None)
        n.setdefault("pos", [0.0, 0.0, 0.0])
        n.setdefault("rot", [0.0, 0.0, 0.0])
        for k in OPTIONAL_NODE:
            n.setdefault(k, [] if k == "note" else "")
        sh = n.get("shape")
        if isinstance(sh, dict):
            if sh["type"] == "cylinder":
                sh.setdefault("axis", "z")
            if sh["type"] == "extrude":
                sh.setdefault("plane", "XY")
                sh["points"] = [[float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0] for p in sh["points"]]
    return s


def load(path) -> dict:
    s = json.loads(Path(path).read_text(encoding="utf-8"))
    r = check(s)
    if r["errors"]:
        raise SceneError(r["errors"])
    return normalize(s)


def save(scene: dict, path) -> Path:
    r = check(scene)
    if r["errors"]:
        raise SceneError(r["errors"])
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(normalize(scene), ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def children(scene: dict, nid: Optional[str]) -> List[dict]:
    return [n for n in scene["nodes"] if n.get("parent") == nid]


def parts(scene: dict) -> List[dict]:
    return [n for n in scene["nodes"] if n.get("kind") == "part"]
