"""명세 검사기: schema 이후의 구조·기하 일관성 검사."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List

from .schema import EquipmentSpec

SHAPE_REQUIRED = {
    "box": ["size"],
    "cylinder": ["radius", "height", "axis"],
    "extrude": ["profile", "height"],
    "revolve": ["profile"],
    "prism": ["axis", "length", "outer"],
    "lathe": ["axis", "length", "profile"],
    "hull": ["size"],
    "library": ["library_id"],
}


@dataclass
class Issue:
    code: str
    unit: str | None
    message: str


@dataclass
class Report:
    issues: List[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues

    def add(self, code: str, unit: str | None, message: str) -> None:
        self.issues.append(Issue(code, unit, message))


def validate_spec(spec: EquipmentSpec) -> Report:
    r = Report()
    ids = [u.id for u in spec.units]
    seen = set()
    for uid in ids:
        if uid in seen:
            r.add("DUP_ID", uid, "유닛 id 중복")
        seen.add(uid)
    idset = set(ids)
    roots = [u.id for u in spec.units if u.parent is None]
    if spec.units and len(roots) != 1:
        r.add("ROOT_COUNT", None, f"최상위 유닛은 1개여야 함: {roots}")
    parent = {u.id: u.parent for u in spec.units}
    for u in spec.units:
        if u.parent is not None and u.parent not in idset:
            r.add("PARENT_MISSING", u.id, f"부모 {u.parent} 없음")
        # 순환 검사
        cur, hops = u.parent, 0
        while cur is not None and hops <= len(ids):
            if cur == u.id:
                r.add("CYCLE", u.id, "부모 관계 순환")
                break
            cur, hops = parent.get(cur), hops + 1
        # 형상 파라미터
        need = SHAPE_REQUIRED[u.shape.kind]
        for k in need:
            if k not in u.shape.params:
                r.add("SHAPE_PARAM", u.id, f"{u.shape.kind}에 {k} 없음")
        if u.shape.kind == "box" and "size" in u.shape.params:
            size = u.shape.params["size"]
            if len(size) != 3 or any(float(v) <= 0 for v in size):
                r.add("SHAPE_VALUE", u.id, "box size는 양수 3개")
        if u.shape.kind == "cylinder":
            if float(u.shape.params.get("radius", 0)) <= 0 or float(u.shape.params.get("height", 0)) <= 0:
                r.add("SHAPE_VALUE", u.id, "cylinder radius·height는 양수")
        if u.shape.kind in ("prism", "lathe", "hull") and all(k in u.shape.params for k in need):
            from eqtwin.geom.parts import PartError, shape_bounds
            try:
                shape_bounds(u.shape.model_dump())
            except (PartError, ValueError, TypeError) as e:
                r.add("SHAPE_VALUE", u.id, f"{u.shape.kind}: {e}")
        # 관절
        j = u.joint
        if j.type != "fixed":
            if j.axis is None:
                r.add("JOINT_AXIS", u.id, "운동 관절에 axis 없음")
            else:
                n = math.sqrt(sum(a * a for a in j.axis))
                if abs(n - 1.0) > 1e-3:
                    r.add("JOINT_AXIS", u.id, "axis는 단위벡터")
            if j.range is not None:
                lo, hi = j.range
                if lo > hi:
                    r.add("JOINT_RANGE", u.id, "range 최소 > 최대")
                elif not (lo - 1e-9 <= j.home <= hi + 1e-9):
                    r.add("JOINT_HOME", u.id, "home이 range 밖")
            if u.parent is None:
                r.add("JOINT_ROOT", u.id, "최상위 유닛은 고정이어야 함")
        if u.repeat is not None and u.repeat.count > 1 and all(p == 0 for p in u.repeat.pitch):
            r.add("REPEAT_PITCH", u.id, "반복 간격이 0")
    return r
