"""대조 보고(S22 입력): 투영 대조 결과에 부호 있는 mm 차이를 붙여 유닛별로 모은다.

compare_sheet(keep_geom=True)의 실루엣(도면 좌표, 정렬 후)에서 뷰마다
- 가로·세로 설비 축의 최소·최대 경계 차이 d_lo, d_hi (도면 − 모델, 설비 mm, 설비 축 부호 기준)
- 채움 비율 fill = 면적 / 경계 상자 면적 (상자 1.0, 원 약 0.785)
을 구하고, 유닛 id(반복 인스턴스 '@i' 제거)마다 축별 중앙값으로 모은다.
중심 차 = (d_lo + d_hi)/2, 크기 차 = d_hi − d_lo.

defect(결함 점수): 0이면 모든 유닛이 맞음. 진단 루프의 개선 판정에 쓴다.
- 도면 오류(조립 불가 등) 100, missing·extra 1, mismatch (1−IoU) + min(1, dc/50) + min(1, ds/50)
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from eqtwin.geom.build import Assembly, GeomError
from eqtwin.ir.drawing_ir import DrawingIR
from eqtwin.spec.schema import EquipmentSpec
from eqtwin.verify.compare import VIEW_AXES, SheetInput, SheetResult, _axis, compare_sheet

REPORT_VERSION = "diag-report-1.0"
AXES = "XYZ"


@dataclass
class VerifyRun:
    results: List[SheetResult]
    report: dict
    defect: float
    ok: bool


@dataclass
class SheetSrc:
    ir: DrawingIR
    si: SheetInput


def base_id(key: str) -> str:
    return key.split("@")[0]


def view_axes(si: SheetInput, view) -> Tuple[str, str]:
    if si.origin and view.view_id in si.origin.axis_map:
        am = si.origin.axis_map[view.view_id]
        return am.u, am.v
    return VIEW_AXES[view.kind]


def _fill(poly) -> Optional[float]:
    if poly is None or poly.is_empty:
        return None
    x0, y0, x1, y1 = poly.bounds
    a = (x1 - x0) * (y1 - y0)
    return round(poly.area / a, 4) if a > 0 else None


def _axis_deltas(d, p, u_ax: str, v_ax: str, scale: float) -> Dict[str, Tuple[float, float]]:
    """{설비 축: (d_lo, d_hi)} 설비 mm. 도면 − 모델."""
    out = {}
    a, b = d.bounds, p.bounds
    for (lo_i, hi_i), ax in (((0, 2), u_ax), ((1, 3), v_ax)):
        i, sgn = _axis(ax)
        dl = (a[lo_i] - b[lo_i]) * scale
        dh = (a[hi_i] - b[hi_i]) * scale
        if sgn > 0:
            out[AXES[i]] = (dl, dh)
        else:
            out[AXES[i]] = (-dh, -dl)
    return out


def unit_penalty(status: str, iou: float, dc: float, ds: float) -> float:
    if status == "ok":
        return 0.0
    if status in ("missing", "extra"):
        return 1.0
    return (1.0 - iou) + min(1.0, dc / 50.0) + min(1.0, ds / 50.0)


def verify_run(spec: EquipmentSpec, sheets: Sequence[SheetSrc]) -> VerifyRun:
    """명세 1개를 도면 묶음 전체와 대조하고 대조 보고를 만든다."""
    results: List[SheetResult] = []
    flags: List[dict] = []
    per_unit: Dict[str, Dict[str, list]] = {}
    present_ok: Dict[str, List[str]] = {}
    status_by_unit: Dict[str, set] = {}
    missing_where: Dict[str, List[str]] = {}
    extra_where: Dict[str, List[str]] = {}
    defect = 0.0
    for src in sheets:
        si = src.si
        try:
            asm = Assembly(spec, si.root_unit)
            r = compare_sheet(asm, src.ir, si, keep_geom=True)
        except (GeomError, KeyError, ValueError, TypeError) as e:
            r = SheetResult(si.sheet_no, si.root_unit, error=f"{type(e).__name__}: {e}")
        results.append(r)
        if r.error:
            defect += 100.0
            continue
        views = {v.view_id: v for v in si.views}
        for vr in r.views:
            vi = views[vr.view]
            u_ax, v_ax = view_axes(si, vi)
            scale = float(si.view_scales.get(vr.view, 1.0)) or 1.0
            geom = getattr(vr, "geom", {})
            for ur in vr.units:
                bid = base_id(ur.key)
                status_by_unit.setdefault(bid, set()).add(ur.status)
                defect += unit_penalty(ur.status, ur.iou, ur.dc_mm, ur.dsize_mm)
                if ur.status == "ok":
                    present_ok.setdefault(bid, [])
                    if si.sheet_no not in present_ok[bid]:
                        present_ok[bid].append(si.sheet_no)
                    continue
                d, p = geom.get(ur.key, (None, None))
                f = {"sheet": si.sheet_no, "view": vr.view, "view_kind": vi.kind, "axes": [u_ax, v_ax],
                     "key": ur.key, "status": ur.status, "iou": ur.iou, "dc_mm": ur.dc_mm, "dsize_mm": ur.dsize_mm}
                if ur.status == "missing":
                    missing_where.setdefault(bid, [])
                    if si.sheet_no not in missing_where[bid]:
                        missing_where[bid].append(si.sheet_no)
                    if d is not None and not d.is_empty:
                        x0, y0, x1, y1 = d.bounds
                        f["draw_size_mm"] = [round((x1 - x0) * scale, 3), round((y1 - y0) * scale, 3)]
                        f["fill_draw"] = _fill(d)
                elif ur.status == "extra":
                    extra_where.setdefault(bid, [])
                    if si.sheet_no not in extra_where[bid]:
                        extra_where[bid].append(si.sheet_no)
                elif d is not None and p is not None and not d.is_empty and not p.is_empty:
                    dd = _axis_deltas(d, p, u_ax, v_ax, scale)
                    f["d_lo"] = {k: round(v[0], 3) for k, v in dd.items()}
                    f["d_hi"] = {k: round(v[1], 3) for k, v in dd.items()}
                    f["fill_draw"], f["fill_proj"] = _fill(d), _fill(p)
                    pu = per_unit.setdefault(bid, {"lo": {}, "hi": {}, "fill": []})
                    w = vr.aligned_by == "S17"      # 설비 원점으로 정렬된 뷰(GA)를 우선한다
                    for k, (lo, hi) in dd.items():
                        pu["lo"].setdefault(k, []).append((w, lo))
                        pu["hi"].setdefault(k, []).append((w, hi))
                    axis_perp = ({"X", "Y", "Z"} - {u_ax[-1], v_ax[-1]}).pop()
                    pu["fill"].append((axis_perp, f["fill_draw"], f["fill_proj"]))
                flags.append(f)
    # 전체 조립 기준 모델 경계(설비 좌표, 관절 home)
    bounds: Dict[str, Tuple[list, list]] = {}
    try:
        full = Assembly(spec)
        for k in full.order:
            bid = base_id(k)
            lo, hi = full.world_mesh(k).bounds
            if bid in bounds:
                bounds[bid] = (np.minimum(bounds[bid][0], lo).tolist(), np.maximum(bounds[bid][1], hi).tolist())
            else:
                bounds[bid] = (lo.tolist(), hi.tolist())
    except (GeomError, KeyError, ValueError):
        pass
    def _med(obs):
        pref = [v for w, v in obs if w]
        return round(statistics.median(pref or [v for _, v in obs]), 3)

    units = {}
    for bid, pu in per_unit.items():
        lo = {k: _med(v) for k, v in pu["lo"].items()}
        hi = {k: _med(v) for k, v in pu["hi"].items()}
        e = {"d_lo": lo, "d_hi": hi,
             "d_center": {k: round((lo[k] + hi[k]) / 2, 3) for k in lo},
             "d_size": {k: round(hi[k] - lo[k], 3) for k in lo},
             "fill": [list(t) for t in pu["fill"]]}
        if bid in bounds:
            b0, b1 = bounds[bid]
            e["model_lo"] = [round(x, 3) for x in b0]
            e["model_hi"] = [round(x, 3) for x in b1]
            ext = {AXES[i]: b1[i] - b0[i] for i in range(3)}
            e["ratio"] = {k: round((ext[k] + e["d_size"][k]) / ext[k], 4) for k in lo if ext.get(k, 0) > 1e-9}
        units[bid] = e
    ok = all(r.ok for r in results) and bool(results)
    report = {
        "version": REPORT_VERSION, "ok": ok, "defect": round(defect, 6),
        "sheets": [{"sheet": r.sheet_no, "root_unit": r.root_unit, "ok": r.ok,
                    "min_view_iou": round(r.min_view_iou, 6) if not r.error else None, "error": r.error}
                   for r in results],
        "flags": flags, "units": units,
        "missing_in": missing_where, "extra_in": extra_where, "ok_in": present_ok,
        "spec_units": [u.id for u in spec.units],
    }
    return VerifyRun(results, report, round(defect, 6), ok)


def compact(report: dict, max_flags: int = 60) -> dict:
    """LLM 문맥용: flags 수를 줄이고(심한 것부터) 나머지는 그대로."""
    r = dict(report)
    fl = sorted(report["flags"], key=lambda f: (f["status"] == "mismatch", f.get("iou", 0.0)))
    r["flags"] = fl[:max_flags]
    r["flags_total"] = len(report["flags"])
    return r
