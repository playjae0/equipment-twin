"""정답 명세에 알려진 오류 1개를 넣는다 (R4 대조 검출 시험, R7 진단 루프 시험).

오류 7종 (S22 원인 종류와 같은 이름)
| 종류 | 넣는 방법 |
|---|---|
| position | 유닛 1개의 attach.pos 한 축 +50 mm |
| size | box 한 변 +40 mm, cylinder 반지름 +15 mm |
| shape_kind | box → 같은 높이 cylinder(Z축, 반지름 = 짧은 변/2, 중심 유지). 자식 위치는 보정 |
| missing_unit | 자식 없는 유닛 1개 삭제 |
| extra_unit | 최상위 유닛 아래 100×100×100 box 1개 추가 (UX1) |
| hierarchy | 조립도에 그려진 유닛 1개를 그 조립도 밖 부모로 옮김(정지 자세의 설비 좌표는 유지) |
| scale | 유닛 1개와 하위 트리를 그 유닛 원점 기준 0.5배 (1:2 상세도를 1:1로 읽은 경우) |

선택은 seed로 결정적. 반환: (오류 명세, 기록 dict{type, unit, detail})
"""
from __future__ import annotations

import random
from typing import Dict, List, Optional, Tuple

from eqtwin.spec.schema import EquipmentSpec, Shape, Unit

ERROR_TYPES = ["position", "size", "shape_kind", "missing_unit", "extra_unit", "hierarchy", "scale"]


def _children(spec: EquipmentSpec) -> Dict[Optional[str], List[Unit]]:
    out: Dict[Optional[str], List[Unit]] = {}
    for u in spec.units:
        out.setdefault(u.parent, []).append(u)
    return out


def _subtree(spec: EquipmentSpec, uid: str) -> List[Unit]:
    kids = _children(spec)
    out, stack = [], [spec.unit(uid)]
    while stack:
        u = stack.pop()
        out.append(u)
        stack += kids.get(u.id, [])
    return out


def _add(a, b) -> Tuple[float, float, float]:
    return tuple(float(x) + float(y) for x, y in zip(a, b))


def inject(spec: EquipmentSpec, kind: str, seed: int, assembly_roots: List[str] = ()) -> Tuple[EquipmentSpec, dict]:
    if kind not in ERROR_TYPES:
        raise ValueError(kind)
    rng = random.Random(f"{kind}/{seed}")
    sp = spec.model_copy(deep=True)
    kids = _children(sp)
    roots = [u for u in sp.units if u.parent is None]
    non_root = [u for u in sp.units if u.parent is not None]
    rec = {"type": kind, "unit": None, "detail": ""}

    if kind == "position":
        u = rng.choice(non_root)
        ax = rng.randrange(3)
        p = list(u.attach.pos)
        p[ax] += 50.0
        u.attach.pos = tuple(p)
        rec.update(unit=u.id, detail=f"attach.pos[{'XYZ'[ax]}] +50")
    elif kind == "size":
        u = rng.choice(sp.units)
        if u.shape.kind == "box":
            i = rng.randrange(3)
            s = list(u.shape.params["size"])
            s[i] += 40.0
            u.shape.params["size"] = s
            rec.update(unit=u.id, detail=f"size[{i}] +40")
        else:
            u.shape.params["radius"] = u.shape.params["radius"] + 15.0
            rec.update(unit=u.id, detail="radius +15")
    elif kind == "shape_kind":
        u = rng.choice([x for x in sp.units if x.shape.kind == "box"])
        dx, dy, dz = u.shape.params["size"]
        c = (dx / 2, dy / 2, 0.0)
        u.shape = Shape(kind="cylinder", params={"radius": min(dx, dy) / 2, "height": dz, "axis": "Z"})
        if u.parent is not None:
            u.attach.pos = _add(u.attach.pos, c)
        for k in kids.get(u.id, []):
            k.attach.pos = _add(k.attach.pos, (-c[0], -c[1], 0.0))
        rec.update(unit=u.id, detail="box -> cylinder Z")
    elif kind == "missing_unit":
        u = rng.choice([x for x in non_root if not kids.get(x.id)])
        sp.units = [x for x in sp.units if x.id != u.id]
        rec.update(unit=u.id, detail="removed")
    elif kind == "extra_unit":
        r = roots[0]
        sz = r.shape.params.get("size", [400, 400, 400])
        u = Unit(id="UX1", name="EXTRA", parent=r.id,
                 attach={"pos": (sz[0] * 0.5, sz[1] * 0.5, sz[2] if r.shape.kind == "box" else 0.0)},
                 shape=Shape(kind="box", params={"size": [100.0, 100.0, 100.0]}))
        sp.units.append(u)
        rec.update(unit="UX1", detail="added")
    elif kind == "hierarchy":
        cands = []
        for ar in assembly_roots:
            out_parent = sp.unit(ar).parent
            if out_parent is None:
                continue
            for x in _subtree(sp, ar):
                if x.id != ar:
                    cands.append((x, ar, out_parent))
        if not cands:
            raise ValueError("hierarchy: 조립도 하위 유닛 없음")
        u, ar, newp = rng.choice(sorted(cands, key=lambda t: t[0].id))
        # 정지 자세 설비 좌표 유지: 새 부모 기준 위치 = 경로의 attach 합 (회전 없음 전제, mock)
        pos, cur = u.attach.pos, sp.unit(u.parent)
        while cur.id != newp:
            pos = _add(pos, cur.attach.pos)
            if cur.joint.type == "prismatic" and cur.joint.axis and cur.joint.home:
                pos = _add(pos, tuple(a * cur.joint.home for a in cur.joint.axis))
            cur = sp.unit(cur.parent)
        old = u.parent
        u.parent, u.attach.pos = newp, pos
        rec.update(unit=u.id, detail=f"parent {old} -> {newp} (out of assembly {ar})")
    elif kind == "scale":
        pref = [sp.unit(a) for a in assembly_roots if sp.unit(a).parent is not None]
        u = rng.choice(pref or non_root)
        k = 0.5
        for x in _subtree(sp, u.id):
            p = x.shape.params
            if x.shape.kind == "box":
                p["size"] = [v * k for v in p["size"]]
            elif x.shape.kind == "cylinder":
                p["radius"], p["height"] = p["radius"] * k, p["height"] * k
            if x.id != u.id:
                x.attach.pos = tuple(v * k for v in x.attach.pos)
                if x.repeat:
                    x.repeat.pitch = tuple(v * k for v in x.repeat.pitch)
            if x.joint.type == "prismatic" and x.id != u.id:
                x.joint.home *= k
        rec.update(unit=u.id, detail="subtree x0.5")
    return sp, rec
