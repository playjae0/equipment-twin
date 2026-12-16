"""명세 패치(S23 출력) 적용·차이 계산.

경로 문법 (유닛을 순번이 아니라 id로 가리킨다. 유닛 추가·삭제 뒤에도 경로가 흔들리지 않게 하기 위함)
| op | path | value |
|---|---|---|
| add | /units/<id> | 유닛 전체(dict). id가 이미 있으면 오류 |
| remove | /units/<id> | 없음. 그 유닛을 부모로 가진 유닛이 남아 있으면 오류 |
| replace | /units/<id>/<필드>[/<하위 키>...] | 새 값. 필드: name, function_class, parent, attach, shape, joint, repeat, tags, bom_items |
| add | /units/<id>/<필드>/... | replace와 같게 처리(없던 키 추가 허용) |
| remove | /units/<id>/<필드>/<키> | dict 키 삭제(예: shape params 키) 또는 Optional 필드를 null로 |

목록 안 순번(/attach/pos/0)도 쓸 수 있다. 적용 결과는 pydantic으로 다시 검사한다.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Dict, List, Sequence, Tuple

from pydantic import ValidationError

from eqtwin.spec.schema import EquipmentSpec

PATCH_VERSION = "patch-1.0"
EDITABLE = {"name", "function_class", "parent", "attach", "shape", "joint", "repeat", "tags", "bom_items"}
DIFF_FIELDS = ["name", "function_class", "parent", "attach", "shape", "joint", "repeat"]


class PatchError(ValueError):
    pass


def _op(o) -> Tuple[str, str, Any]:
    if hasattr(o, "op"):
        return o.op, o.path, o.value
    return o["op"], o["path"], o.get("value")


def parse_path(path: str) -> Tuple[str, List[str]]:
    parts = path.strip().split("/")
    if len(parts) < 3 or parts[0] != "" or parts[1] != "units" or not parts[2]:
        raise PatchError(f"경로 형식 오류: {path} (예: /units/U03/attach/pos)")
    rest = parts[3:]
    if rest and rest[0] not in EDITABLE:
        raise PatchError(f"수정할 수 없는 필드: {rest[0]} ({path})")
    return parts[2], rest


def _set(obj: Any, keys: List[str], value: Any, remove: bool, path: str) -> None:
    cur = obj
    for k in keys[:-1]:
        if isinstance(cur, list):
            try:
                cur = cur[int(k)]
            except (ValueError, IndexError):
                raise PatchError(f"목록 순번 오류: {path}") from None
        elif isinstance(cur, dict):
            if k not in cur or cur[k] is None:
                raise PatchError(f"경로 없음: {path}")
            cur = cur[k]
        else:
            raise PatchError(f"경로 없음: {path}")
    last = keys[-1]
    if isinstance(cur, list):
        try:
            i = int(last)
            if remove:
                cur.pop(i)
            else:
                cur[i] = value
        except (ValueError, IndexError):
            raise PatchError(f"목록 순번 오류: {path}") from None
    elif isinstance(cur, dict):
        if remove:
            if last not in cur:
                raise PatchError(f"지울 키 없음: {path}")
            if len(keys) == 1:
                cur[last] = None
            else:
                del cur[last]
        else:
            cur[last] = value
    else:
        raise PatchError(f"경로 없음: {path}")


def apply_patch(spec: EquipmentSpec, ops: Sequence) -> EquipmentSpec:
    """새 명세를 반환한다(원본은 바꾸지 않음). 실패하면 PatchError."""
    if not ops:
        raise PatchError("빈 패치")
    d = spec.model_dump(mode="json")
    units: List[dict] = d["units"]
    for o in ops:
        op, path, value = _op(o)
        uid, rest = parse_path(path)
        idx = next((i for i, u in enumerate(units) if u["id"] == uid), None)
        if not rest:
            if op == "add":
                if idx is not None:
                    raise PatchError(f"이미 있는 유닛: {uid}")
                if not isinstance(value, dict):
                    raise PatchError(f"유닛 추가 값은 dict: {path}")
                u = copy.deepcopy(value)
                u["id"] = uid
                units.append(u)
            elif op == "remove":
                if idx is None:
                    raise PatchError(f"없는 유닛: {uid}")
                kids = [u["id"] for u in units if u.get("parent") == uid]
                if kids:
                    raise PatchError(f"자식이 있는 유닛은 지울 수 없음: {uid} ← {kids}")
                units.pop(idx)
            else:
                raise PatchError(f"유닛 전체 replace는 쓰지 않음(필드 단위로): {path}")
            continue
        if idx is None:
            raise PatchError(f"없는 유닛: {uid} ({path})")
        _set(units[idx], rest, copy.deepcopy(value), op == "remove", path)
    ids = [u["id"] for u in units]
    if len(ids) != len(set(ids)):
        raise PatchError("유닛 id 중복")
    for u in units:
        if u.get("parent") is not None and u["parent"] not in ids:
            raise PatchError(f"{u['id']}: 부모 {u['parent']} 없음")
    try:
        return EquipmentSpec.model_validate(d)
    except ValidationError as e:
        raise PatchError(f"명세 형식 오류: {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from None


def spec_hash(spec: EquipmentSpec) -> str:
    return hashlib.sha256(spec.model_dump_json().encode("utf-8")).hexdigest()[:16]


# ---- 차이 ---------------------------------------------------------------------------------
def _close(a: Any, b: Any, tol: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), abs_tol=tol)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_close(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k], tol) for k in a)
    return a == b


def spec_diff(cur: EquipmentSpec, target: EquipmentSpec, tol: float = 1e-6) -> List[dict]:
    """cur → target 패치(필드 단위 replace, 유닛 add·remove). 삭제는 잎부터, 추가는 target 순서."""
    a = {u.id: u.model_dump(mode="json") for u in cur.units}
    b = {u.id: u.model_dump(mode="json") for u in target.units}
    ops: List[dict] = []
    gone = [i for i in a if i not in b]
    while gone:                       # 잎부터
        leaf = [i for i in gone if not any(a[j].get("parent") == i for j in gone if j != i)]
        leaf = leaf or gone[:1]
        for i in leaf:
            ops.append({"op": "remove", "path": f"/units/{i}"})
            gone.remove(i)
    for i, u in b.items():
        if i not in a:
            v = {k: u[k] for k in u if k not in ("provenance", "confidence", "status")}
            ops.append({"op": "add", "path": f"/units/{i}", "value": v})
    for i, u in b.items():
        if i in a:
            for f in DIFF_FIELDS:
                if not _close(a[i].get(f), u.get(f), tol):
                    ops.append({"op": "replace", "path": f"/units/{i}/{f}", "value": u.get(f)})
    # remove가 자식 때문에 막히지 않도록: 자식의 parent replace를 먼저
    rm = [o for o in ops if o["op"] == "remove"]
    rest = [o for o in ops if o["op"] != "remove"]
    return rest + rm


def spec_matches(a: EquipmentSpec, b: EquipmentSpec, tol: float = 0.01) -> bool:
    return not spec_diff(a, b, tol)


def dump_ops(ops: Sequence) -> List[dict]:
    out = []
    for o in ops:
        op, path, value = _op(o)
        out.append({"op": op, "path": path, "value": value})
    return json.loads(json.dumps(out, default=list))
