"""정답 명세에서 유닛 인스턴스와 위치(정지 자세)를 계산한다.

유닛 키 규칙
- 반복(repeat)이 없는 유닛: 유닛 id (예: U05)
- 반복 유닛과 그 하위 유닛: "<유닛 id>@<반복 번호>" (예: U03@0, U04@2)
- 유닛 조립도처럼 반복 유닛 1개만 그린 도면: 유닛 id (@ 없음)

형상 원점 규칙
- box: 바닥면 최소 모서리, size [dx, dy, dz]
- cylinder: 축 방향 시작 면의 중심, axis 방향(+)으로 height만큼 뻗음
- prism·lathe·hull: 경계 상자 최소 모서리 (eqtwin/geom/parts.py)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from eqtwin.spec.schema import EquipmentSpec, Unit

Vec3 = Tuple[float, float, float]
AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}


@dataclass
class Inst:
    key: str
    unit: Unit
    rep: Optional[int]
    origin: Vec3                 # 기준 좌표계(설비 또는 조립도 루트) 원점 기준
    lo: Vec3 = (0.0, 0.0, 0.0)   # 축 정렬 경계 상자
    hi: Vec3 = (0.0, 0.0, 0.0)
    children: List["Inst"] = field(default_factory=list)


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def aabb(unit: Unit, o: Vec3) -> Tuple[Vec3, Vec3]:
    s = unit.shape
    if s.kind == "box":
        dx, dy, dz = s.params["size"]
        return o, (o[0] + dx, o[1] + dy, o[2] + dz)
    if s.kind == "cylinder":
        r, h, ax = s.params["radius"], s.params["height"], AXIS_INDEX[s.params["axis"]]
        lo, hi = [o[i] - r for i in range(3)], [o[i] + r for i in range(3)]
        lo[ax], hi[ax] = o[ax], o[ax] + h
        return tuple(lo), tuple(hi)
    if s.kind in ("prism", "lathe", "hull"):
        from eqtwin.geom.parts import shape_bounds
        lo, hi = shape_bounds(s.model_dump())
        return (o[0] + lo[0], o[1] + lo[1], o[2] + lo[2]), (o[0] + hi[0], o[1] + hi[1], o[2] + hi[2])
    raise ValueError(f"mock는 box·cylinder·prism·lathe·hull만 그린다: {unit.id} {s.kind}")


def joint_offset(unit: Unit) -> Vec3:
    j = unit.joint
    if j.type == "prismatic" and j.axis and j.home:
        return scale(j.axis, j.home)
    return (0.0, 0.0, 0.0)


def children_of(spec: EquipmentSpec) -> Dict[Optional[str], List[Unit]]:
    out: Dict[Optional[str], List[Unit]] = {}
    for u in spec.units:
        out.setdefault(u.parent, []).append(u)
    return out


def instances(spec: EquipmentSpec, root_id: Optional[str] = None) -> List[Inst]:
    """root_id가 없으면 설비 전체(설비 좌표계), 있으면 그 유닛을 원점으로 한 하위 트리(조립도)."""
    kids = children_of(spec)
    out: List[Inst] = []

    def walk(u: Unit, base: Vec3, rep: Optional[int], suffix: str, expand: bool):
        reps = range(u.repeat.count) if (u.repeat and expand) else [None]
        for i in reps:
            o = add(base, u.attach.pos) if base is not None else (0.0, 0.0, 0.0)
            if i is not None:
                o = add(o, scale(u.repeat.pitch, i))
            o = add(o, joint_offset(u))
            r = i if i is not None else rep
            sfx = f"@{i}" if i is not None else suffix
            lo, hi = aabb(u, o)
            out.append(Inst(key=u.id + sfx, unit=u, rep=r, origin=o, lo=lo, hi=hi))
            for c in kids.get(u.id, []):
                if c.repeat and sfx:
                    raise ValueError("mock는 반복 1단계만 지원")
                walk(c, o, r, sfx, expand)

    if root_id is None:
        roots = kids.get(None, [])
        for r in roots:
            walk(r, None, None, "", True)
    else:
        walk(spec.unit(root_id), None, None, "", False)
    return out


def bounds(insts: List[Inst]) -> Tuple[Vec3, Vec3]:
    lo = tuple(min(i.lo[k] for i in insts) for k in range(3))
    hi = tuple(max(i.hi[k] for i in insts) for k in range(3))
    return lo, hi
