"""자리별 검증 함수. (SiteDef, SiteInput, 출력 모델) → 오류 문자열 목록."""
from __future__ import annotations

import math


def unit_axis(site, inp, out):
    if out.type == "fixed":
        return []
    if out.axis is None:
        return ["운동 관절에 axis 없음"]
    n = math.sqrt(sum(a * a for a in out.axis))
    return [] if abs(n - 1.0) <= 1e-3 else [f"axis 크기 {n:.3f} ≠ 1"]


def range_order(site, inp, out):
    lo, hi = out.range
    errs = []
    if lo > hi:
        errs.append("range 최소 > 최대")
    elif not (lo <= out.home <= hi):
        errs.append("home이 range 밖")
    return errs


def no_self_parent(site, inp, out):
    unit = inp.context.get("unit_key")
    return ["자기 자신을 부모로 지정"] if out.parent is not None and out.parent == unit else []


def positive_scales(site, inp, out):
    return [f"{k} 축척 ≤ 0" for k, v in out.view_scales.items() if v <= 0]
