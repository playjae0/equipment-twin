"""S2 해석 계획(plan.json) 형식과 검사. LLM은 번호(R·L·C·D)와 종류 이름만 쓴다. 값은 S3가 채운다.

{"parts": [{"name": str, "regions": [R..],
            "base": {"kind": box|cylinder|cone|lathe|prism|hull, "axis": X|Y|Z,
                     "outline": L.., "ref": {파라미터: "D3" | "measure:C1"}},
            "features": [{"kind": hole, "circles": [C..], "through": true}
                         | {"kind": bore, "ref": {"d": D.. | "measure:C.."}, "through": true}
                         | {"kind": bore, "ref": {"d": .., "depth": D..}, "from": "start"|"end"}
                         | {"kind": chamfer, "ref": {"size": D..}, "at": "start"|"end"}],
            "confidence": 0..1, "why": str}]}
"""
from __future__ import annotations

import copy
import re
from typing import Dict, List, Tuple

from .index import Index

BASE_KINDS = {
    "box": {"axis": False, "outline": False, "refs": ("size_x", "size_y", "size_z")},
    "cylinder": {"axis": True, "outline": False, "refs": ("d", "length")},
    "cone": {"axis": True, "outline": False, "refs": ("d_base", "d_top", "height")},
    "lathe": {"axis": True, "outline": True, "refs": ()},
    "prism": {"axis": True, "outline": True, "refs": ("thickness",)},
    "hull": {"axis": False, "outline": False, "refs": ()},
}
FEATURE_KINDS = {"hole": ("depth",), "bore": ("d", "depth"), "chamfer": ("size",)}
REF_RE = re.compile(r"^(D\d+|measure:C\d+)$")
VOCAB = {"base": sorted(BASE_KINDS), "feature": sorted(FEATURE_KINDS), "axis": ["X", "Y", "Z"]}


class PlanError(ValueError):
    pass


def _refs_ok(idx: Index, ref: Dict[str, str], allowed, where: str, errs: List[str]) -> None:
    if not isinstance(ref, dict):
        errs.append(f"{where}.ref는 객체")
        return
    for k, v in ref.items():
        if allowed and k not in allowed:
            errs.append(f"{where}.ref.{k}: 모르는 파라미터(가능: {', '.join(allowed)})")
            continue
        if not isinstance(v, str) or not REF_RE.match(v):
            errs.append(f"{where}.ref.{k}: 값은 'D번호' 또는 'measure:C번호' (숫자 직접 입력 불가)")
            continue
        rid = v.split(":")[-1]
        try:
            idx.get(rid)
        except KeyError:
            errs.append(f"{where}.ref.{k}: {rid} 없음")


def check_plan(plan: dict, idx: Index) -> List[str]:
    """형식·참조 오류 목록(빈 목록 = 통과)."""
    errs: List[str] = []
    if not isinstance(plan, dict) or not isinstance(plan.get("parts"), list) or not plan["parts"]:
        return ["parts 목록이 비었거나 없음"]
    for i, part in enumerate(plan["parts"]):
        w = f"parts[{i}]"
        if not isinstance(part, dict):
            errs.append(f"{w}는 객체")
            continue
        for r in part.get("regions") or []:
            try:
                if idx.region(r).kind != "view":
                    errs.append(f"{w}.regions: {r}는 뷰 영역이 아님")
            except KeyError:
                errs.append(f"{w}.regions: {r} 없음")
        base = part.get("base")
        if not isinstance(base, dict) or base.get("kind") not in BASE_KINDS:
            errs.append(f"{w}.base.kind는 {'/'.join(sorted(BASE_KINDS))} 중 하나")
            continue
        spec = BASE_KINDS[base["kind"]]
        if spec["axis"] and base.get("axis") not in ("X", "Y", "Z"):
            errs.append(f"{w}.base.axis는 X·Y·Z")
        if spec["outline"]:
            lid = base.get("outline")
            if not isinstance(lid, str) or not any(l.id == lid for l in idx.loops):
                errs.append(f"{w}.base.outline: 닫힌 윤곽 L 번호가 필요({lid})")
        _refs_ok(idx, base.get("ref") or {}, spec["refs"], f"{w}.base", errs)
        for j, f in enumerate(part.get("features") or []):
            fw = f"{w}.features[{j}]"
            if not isinstance(f, dict) or f.get("kind") not in FEATURE_KINDS:
                errs.append(f"{fw}.kind는 {'/'.join(sorted(FEATURE_KINDS))} 중 하나")
                continue
            _refs_ok(idx, f.get("ref") or {}, FEATURE_KINDS[f["kind"]], fw, errs)
            if f["kind"] == "hole":
                cs = f.get("circles")
                if not isinstance(cs, list) or not cs:
                    errs.append(f"{fw}.circles: 원 C 번호 목록 필요")
                else:
                    for c in cs:
                        if not any(x.id == c for x in idx.circles):
                            errs.append(f"{fw}.circles: {c} 없음")
                if f.get("through", True) is not True and "depth" not in (f.get("ref") or {}):
                    errs.append(f"{fw}: 관통이 아니면 ref.depth 필요")
            if f["kind"] == "bore" and "d" not in (f.get("ref") or {}):
                errs.append(f"{fw}.ref.d 필요")
            if f["kind"] == "chamfer":
                if "size" not in (f.get("ref") or {}):
                    errs.append(f"{fw}.ref.size 필요")
                if f.get("at") not in ("start", "end"):
                    errs.append(f"{fw}.at는 start 또는 end")
    return errs


def normalize(plan: dict) -> dict:
    p = copy.deepcopy(plan)
    for part in p.get("parts", []):
        part.setdefault("name", "part")
        part.setdefault("features", [])
        part["base"].setdefault("ref", {})
        for f in part["features"]:
            f.setdefault("ref", {})
            if f["kind"] in ("hole", "bore"):
                f.setdefault("through", "depth" not in f["ref"])
    return p
