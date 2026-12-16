"""사람 명세 수정(작업대·CLI --edits). 수정은 패치(diag.patch 경로 문법)로 기록하고, 고친 필드의 출처를 남긴다.

같은 패치 목록을 기본 명세에 적용하면 언제나 같은 결과가 나온다. 작업대 화면과 CLI가 같은 결과를 내는 근거.
"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

from eqtwin.diag.patch import PatchError, apply_patch, parse_path, spec_diff
from eqtwin.spec.schema import EquipmentSpec

EDIT_FIELDS = ["name", "function_class", "parent", "attach", "shape", "joint", "repeat", "tags", "bom_items"]
HUMAN_MARK = "human:edit"


def apply_human_edits(spec: EquipmentSpec, ops: Sequence[dict]) -> EquipmentSpec:
    """패치를 적용하고, 고친 유닛의 provenance에 human:edit, status=reviewed를 남긴다. 실패하면 PatchError."""
    if not ops:
        return spec
    new = apply_patch(spec, ops)
    touched: Dict[str, set] = {}
    for o in ops:
        uid, rest = parse_path(o["path"])
        touched.setdefault(uid, set()).add(rest[0] if rest else "*")
    units = []
    for u in new.units:
        if u.id in touched:
            prov = dict(u.provenance.fields)
            for f in touched[u.id]:
                prov[f] = HUMAN_MARK
            u = u.model_copy(update={"provenance": u.provenance.model_copy(update={"fields": prov}),
                                     "status": "reviewed"})
        units.append(u)
    return new.model_copy(update={"units": units})


def unit_edit_ops(cur: EquipmentSpec, uid: str, value: dict) -> List[dict]:
    """유닛 1개의 편집 필드 값(dict) → 현재 명세 대비 패치. 바뀐 필드만 replace로 낸다."""
    try:
        u = cur.unit(uid)
    except KeyError:
        raise PatchError(f"없는 유닛: {uid}") from None
    bad = [k for k in value if k not in EDIT_FIELDS]
    if bad:
        raise PatchError(f"고칠 수 없는 필드: {bad} (가능: {EDIT_FIELDS})")
    d = cur.model_dump(mode="json")
    for x in d["units"]:
        if x["id"] == uid:
            x.update(value)
    try:
        target = EquipmentSpec.model_validate(d)
    except Exception as e:  # noqa: BLE001  pydantic 오류를 한 줄로
        errs = getattr(e, "errors", None)
        msg = f"{errs()[0]['loc']} {errs()[0]['msg']}" if callable(errs) else str(e)
        raise PatchError(f"명세 형식 오류: {msg}") from None
    ops = [o for o in spec_diff(cur, target) if parse_path(o["path"])[0] == uid]
    # spec_diff는 tags·bom_items를 보지 않으므로 따로 비교한다
    tu = target.unit(uid)
    for f in ("tags", "bom_items"):
        a, b = [x.model_dump(mode="json") if hasattr(x, "model_dump") else x for x in getattr(u, f)], \
               [x.model_dump(mode="json") if hasattr(x, "model_dump") else x for x in getattr(tu, f)]
        if a != b:
            ops.append({"op": "replace", "path": f"/units/{uid}/{f}", "value": b})
    return ops


def edit_fields(spec: EquipmentSpec, uid: str) -> dict:
    """작업대 편집 칸에 보일 유닛 필드."""
    d = spec.unit(uid).model_dump(mode="json")
    return {k: d[k] for k in EDIT_FIELDS}


def edited_paths(ops: Sequence[dict]) -> List[Tuple[str, str]]:
    return [(o["op"], o["path"]) for o in ops]
