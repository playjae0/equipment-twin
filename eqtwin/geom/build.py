"""설비 명세(EquipmentSpec) → 유닛 인스턴스 트리 → mesh → glTF(.glb).

좌표 규칙 (docs/handoff/01_아키텍처.md 3.6)
- 설비 좌표계: mm, Z 위. 유닛 좌표계는 부모 유닛 좌표계 기준.
- 유닛 국소 변환 = 이동(attach.pos + repeat.pitch × i) · 회전(attach.rot, XYZ 고정축 순서, deg) · 관절(q)
  - prismatic: axis × q 이동, revolute: 유닛 원점을 지나는 axis 기준 q deg 회전. axis는 attach 회전 뒤 좌표계 기준
  - q 기본값 = joint.home
- 형상 원점: box = 바닥면 최소 모서리, cylinder = 축 방향 시작 면 중심, extrude = profile 평면(XY) 원점,
  revolve = Z축 위 원점, prism·lathe·hull = 경계 상자 최소 모서리(eqtwin/geom/parts.py)

인스턴스 키 (mock 정답 레이블과 같은 규칙)
- 반복 없는 유닛: 유닛 id. 반복 유닛과 그 하위 유닛: "<id>@<i>"
- 조립도(root 지정): 지정 유닛을 원점에 두고 반복은 전개하지 않음(1개만), 키는 유닛 id
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh

from eqtwin.spec.schema import EquipmentSpec, Unit

GEOM_VERSION = "geom-1.0"
CYL_SECTIONS = 128
AXIS_VEC = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}


class GeomError(ValueError):
    """형상 파라미터 오류. 메시지에 유닛 id를 포함한다."""


# 변환 ---------------------------------------------------------------------------
def translation(v) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = v
    return m


def rotation_xyz(deg) -> np.ndarray:
    """XYZ 고정축 순서: X 먼저, 다음 Y, 다음 Z (R = Rz · Ry · Rx)."""
    rx, ry, rz = (math.radians(a) for a in deg)
    m = trimesh.transformations.euler_matrix(rx, ry, rz, axes="sxyz")
    return m


def joint_matrix(unit: Unit, q: Optional[float]) -> np.ndarray:
    j = unit.joint
    if j.type == "fixed" or not j.axis:
        return np.eye(4)
    q = j.home if q is None else q
    ax = np.asarray(j.axis, dtype=float)
    n = np.linalg.norm(ax)
    if n == 0:
        raise GeomError(f"{unit.id}: 관절 축 길이 0")
    ax = ax / n
    if j.type == "prismatic":
        return translation(ax * q)
    return trimesh.transformations.rotation_matrix(math.radians(q), ax)


# 형상 -----------------------------------------------------------------------------
def unit_mesh(unit: Unit) -> trimesh.Trimesh:
    s, p = unit.shape, unit.shape.params
    try:
        if s.kind == "box":
            dx, dy, dz = (float(v) for v in p["size"])
            if min(dx, dy, dz) <= 0:
                raise GeomError(f"{unit.id}: box size는 양수여야 함 {p['size']}")
            m = trimesh.creation.box(extents=(dx, dy, dz))
            m.apply_translation((dx / 2, dy / 2, dz / 2))
            return m
        if s.kind == "cylinder":
            r, h, ax = float(p["radius"]), float(p["height"]), p.get("axis", "Z")
            if r <= 0 or h <= 0:
                raise GeomError(f"{unit.id}: cylinder radius·height는 양수여야 함")
            m = trimesh.creation.cylinder(radius=r, height=h, sections=CYL_SECTIONS)
            m.apply_translation((0, 0, h / 2))
            if ax == "X":
                m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, (0, 1, 0)))
            elif ax == "Y":
                m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2, (1, 0, 0)))
            elif ax != "Z":
                raise GeomError(f"{unit.id}: cylinder axis는 X·Y·Z 중 하나 ({ax})")
            return m
        if s.kind == "extrude":
            return _extrude(unit, [tuple(map(float, xy)) for xy in p["profile"]], float(p["height"]))
        if s.kind == "revolve":
            prof = np.asarray(p["profile"], dtype=float)
            if prof.ndim != 2 or prof.shape[1] != 2 or (prof[:, 0] < 0).any():
                raise GeomError(f"{unit.id}: revolve profile은 [[r>=0, z], ...]")
            return trimesh.creation.revolve(prof, sections=CYL_SECTIONS)
        if s.kind in ("prism", "lathe", "hull"):
            from .parts import PartError, part_mesh
            try:
                return part_mesh(s.kind, p)
            except PartError as e:
                raise GeomError(f"{unit.id}: {s.kind} {e}") from None
        if s.kind == "library":
            raise GeomError(f"{unit.id}: library 형상은 표준품 라이브러리(R5 이후) 필요")
    except KeyError as e:
        raise GeomError(f"{unit.id}: {s.kind} 파라미터 누락 {e}") from None
    raise GeomError(f"{unit.id}: 알 수 없는 형상 {s.kind}")


def shape_mesh_local(shape: dict, label: str = "candidate") -> trimesh.Trimesh:
    """명세 shape dict({kind, params}) → 국소 mesh(유닛 변환 없음). 형상 후보 채점용(R15)."""
    from types import SimpleNamespace
    sh = SimpleNamespace(kind=shape["kind"], params=shape.get("params") or {})
    return unit_mesh(SimpleNamespace(id=label, shape=sh))


def _ear_clip(pts: np.ndarray) -> List[Tuple[int, int, int]]:
    """단순 다각형(구멍 없음, 반시계) 귀 자르기 삼각분할. 추가 패키지 없이 extrude 뚜껑을 만든다."""
    idx = list(range(len(pts)))
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        n = len(idx)
        for k in range(n):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % n]
            a, b, c = pts[i0], pts[i1], pts[i2]
            if cross(a, b, c) <= 1e-12:
                continue
            if any(cross(a, b, pts[j]) >= 0 and cross(b, c, pts[j]) >= 0 and cross(c, a, pts[j]) >= 0
                   for j in idx if j not in (i0, i1, i2)):
                continue
            tris.append((i0, i1, i2))
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    if len(tris) != len(pts) - 2:
        raise GeomError("extrude profile 삼각분할 실패(자기 교차 의심)")
    return tris


def _extrude(unit: Unit, prof: List[Tuple[float, float]], h: float) -> trimesh.Trimesh:
    from shapely.geometry import Polygon
    if len(prof) > 3 and prof[0] == prof[-1]:
        prof = prof[:-1]
    poly = Polygon(prof)
    if len(prof) < 3 or not poly.is_valid or poly.area <= 0 or h <= 0:
        raise GeomError(f"{unit.id}: extrude profile이 올바른 다각형이 아니거나 height ≤ 0")
    if not poly.exterior.is_ccw:
        prof = prof[::-1]
    pts = np.asarray(prof, dtype=float)
    n = len(pts)
    try:
        tris = _ear_clip(pts)
    except GeomError as e:
        raise GeomError(f"{unit.id}: {e}") from None
    verts = np.vstack([np.column_stack([pts, np.zeros(n)]), np.column_stack([pts, np.full(n, h)])])
    faces = [(c, b, a) for a, b, c in tris] + [(a + n, b + n, c + n) for a, b, c in tris]
    for i in range(n):
        j = (i + 1) % n
        faces += [(i, j, j + n), (i, j + n, i + n)]
    m = trimesh.Trimesh(verts, np.asarray(faces), process=True)
    m.fix_normals()
    return m


# 인스턴스 트리 -----------------------------------------------------------------------
@dataclass
class Node:
    key: str
    unit: Unit
    rep: Optional[int]
    parent: Optional[str]          # 부모 인스턴스 키
    local: np.ndarray               # 부모 기준 국소 변환(관절 제외)
    world: np.ndarray = field(default_factory=lambda: np.eye(4))
    children: List[str] = field(default_factory=list)


class Assembly:
    """명세 1개의 인스턴스 트리. 관절 값을 바꾸면 world 변환을 다시 계산한다."""

    def __init__(self, spec: EquipmentSpec, root_id: Optional[str] = None):
        self.spec, self.root_id = spec, root_id
        self.nodes: Dict[str, Node] = {}
        self.order: List[str] = []
        self.q: Dict[str, float] = {}       # 유닛 id → 관절 값 (반복 인스턴스는 같은 값 공유)
        self._meshes: Dict[str, trimesh.Trimesh] = {}
        kids: Dict[Optional[str], List[Unit]] = {}
        ids = {u.id for u in spec.units}
        for u in spec.units:
            if u.parent is not None and u.parent not in ids:
                raise GeomError(f"{u.id}: 부모 {u.parent} 가 명세에 없음")
            kids.setdefault(u.parent, []).append(u)
        self._kids = kids
        if root_id is None:
            for u in kids.get(None, []):
                self._walk(u, None, None, "", True, top=True)
        else:
            self._walk(spec.unit(root_id), None, None, "", False, top=True)
        if len(self.order) != len(set(self.order)):
            raise GeomError("인스턴스 키 중복")
        self.update()

    def _walk(self, u: Unit, parent: Optional[str], rep: Optional[int], suffix: str, expand: bool, top=False,
              depth=0):
        if depth > 32:
            raise GeomError(f"{u.id}: 계층 깊이 32 초과(순환 의심)")
        reps = range(u.repeat.count) if (u.repeat and expand) else [None]
        for i in reps:
            pos = np.zeros(3) if top else np.asarray(u.attach.pos, dtype=float)
            if i is not None:
                if suffix:
                    raise GeomError(f"{u.id}: 반복 안의 반복은 지원하지 않음")
                pos = pos + np.asarray(u.repeat.pitch, dtype=float) * i
            local = translation(pos) @ (np.eye(4) if top else rotation_xyz(u.attach.rot))
            sfx = f"@{i}" if i is not None else suffix
            key = u.id + sfx
            self.nodes[key] = Node(key, u, i if i is not None else rep, parent, local)
            self.order.append(key)
            if parent:
                self.nodes[parent].children.append(key)
            for c in self._kids.get(u.id, []):
                self._walk(c, key, i if i is not None else rep, sfx, expand, depth=depth + 1)

    # 관절 ---------------------------------------------------------------------
    def set_joint(self, unit_id: str, q: float) -> None:
        self.spec.unit(unit_id)
        self.q[unit_id] = float(q)
        self.update()

    def update(self) -> None:
        for key in self.order:            # 부모가 항상 먼저 나온다
            n = self.nodes[key]
            m = n.local @ joint_matrix(n.unit, self.q.get(n.unit.id))
            n.world = (self.nodes[n.parent].world @ m) if n.parent else m

    # mesh -----------------------------------------------------------------------
    def local_mesh(self, key: str) -> trimesh.Trimesh:
        uid = self.nodes[key].unit.id
        if uid not in self._meshes:
            self._meshes[uid] = unit_mesh(self.nodes[key].unit)
        return self._meshes[uid]

    def world_mesh(self, key: str) -> trimesh.Trimesh:
        m = self.local_mesh(key).copy()
        m.apply_transform(self.nodes[key].world)
        return m

    def world_origin(self, key: str) -> Tuple[float, float, float]:
        return tuple(float(v) for v in self.nodes[key].world[:3, 3])

    def bounds(self) -> np.ndarray:
        b = np.array([self.world_mesh(k).bounds for k in self.order])
        return np.array([b[:, 0].min(axis=0), b[:, 1].max(axis=0)])

    # glTF -------------------------------------------------------------------------
    def to_scene(self) -> trimesh.Scene:
        """노드 계층 = 유닛 인스턴스 계층. 노드 변환 = 국소 변환 · 관절(q)."""
        scene = trimesh.Scene(base_frame="world")
        for key in self.order:
            n = self.nodes[key]
            m = n.local @ joint_matrix(n.unit, self.q.get(n.unit.id))
            scene.add_geometry(self.local_mesh(key), node_name=key, geom_name=n.unit.id,
                               parent_node_name=n.parent or "world", transform=m)
        scene.metadata["eqtwin"] = self.joint_table()
        return scene

    def joint_table(self) -> dict:
        out = {"geom_version": GEOM_VERSION, "equipment": self.spec.equipment.id,
               "root": self.root_id, "joints": {}, "nodes": {}}
        for key in self.order:
            n = self.nodes[key]
            out["nodes"][key] = {"unit": n.unit.id, "parent": n.parent, "rep": n.rep}
            j = n.unit.joint
            if j.type != "fixed":
                out["joints"][n.unit.id] = {"type": j.type, "axis": list(j.axis or ()),
                                            "range": list(j.range) if j.range else None, "home": j.home}
        return out

    def export_glb(self, path: Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.to_scene().export(file_type="glb"))
        side = path.with_suffix(".joints.json")
        side.write_text(json.dumps(self.joint_table(), ensure_ascii=False, indent=1), encoding="utf-8")
        return path


def check_joint_follow(asm: Assembly, unit_id: str, q: float, tol: float = 1e-6) -> dict:
    """관절 값을 q로 바꿨을 때 그 유닛의 모든 하위 인스턴스가 같은 강체 변환으로 따라 움직이고,
    나머지는 그대로인지 확인한다. 끝나면 관절 값을 원래대로 돌린다."""
    before = {k: n.world.copy() for k, n in asm.nodes.items()}
    old = asm.q.get(unit_id)
    asm.set_joint(unit_id, q)
    movers = [k for k, n in asm.nodes.items() if n.unit.id == unit_id]
    desc = set()
    for m in movers:
        stack = list(asm.nodes[m].children)
        while stack:
            k = stack.pop()
            desc.add(k)
            stack += asm.nodes[k].children
    ok_desc = ok_other = True
    for k, n in asm.nodes.items():
        if k in movers:
            continue
        if k in desc:
            anc = next(m for m in movers if _is_under(asm, k, m))
            # 하위 노드의 상대 변환(이동 유닛 기준)이 그대로여야 한다
            rel_b = np.linalg.inv(before[anc]) @ before[k]
            rel_a = np.linalg.inv(asm.nodes[anc].world) @ n.world
            ok_desc &= bool(np.allclose(rel_a, rel_b, atol=tol))
        else:
            ok_other &= bool(np.allclose(n.world, before[k], atol=tol))
    moved = any(not np.allclose(asm.nodes[m].world, before[m], atol=tol) for m in movers)
    if old is None:
        asm.q.pop(unit_id, None)
    else:
        asm.q[unit_id] = old
    asm.update()
    return {"unit": unit_id, "q": q, "movers": len(movers), "descendants": len(desc), "moved": moved,
            "descendants_follow": ok_desc, "others_fixed": ok_other,
            "ok": moved and ok_desc and ok_other}


def _is_under(asm: Assembly, key: str, anc: str) -> bool:
    p = asm.nodes[key].parent
    while p:
        if p == anc:
            return True
        p = asm.nodes[p].parent
    return False
