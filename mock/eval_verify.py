"""R4 대조 측정: mock 정답 명세(또는 오류를 넣은 명세) → 3D → 투영 → mock 도면과 대조.

도면 쪽 판단 자리 결과(S02 뷰, S04 축척, S05 선 역할, S07 유닛 경계, S17 원점)는 정답 레이블을 쓴다.
따라서 여기서 나오는 차이는 형상·조립·투영(R4 범위)과 명세 오류만 반영한다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from eqtwin.geom.build import Assembly, GeomError
from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.ir.drawing_ir import DrawingIR
from eqtwin.sites.io_models import S02Out, S04Out, S05Out, S07Out, S17Out
from eqtwin.spec.schema import EquipmentSpec
from eqtwin.verify.compare import SheetInput, SheetResult, compare_sheet

_IR_CACHE: Dict[str, DrawingIR] = {}


def load_ir(path: Path) -> DrawingIR:
    k = str(path)
    if k not in _IR_CACHE:
        _IR_CACHE[k] = parse_dxf(path).ir
    return _IR_CACHE[k]


def sheet_inputs(bundle: Path) -> List[tuple]:
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    sites = lab["sites"]
    eq = lab["meta"]["equipment_id"]
    s17 = sites.get("S17", {}).get(f"equip:{eq}")
    out = []
    for sh in lab["sheets"]:
        sc = f"sheet:{sh['sheet_no']}"
        si = SheetInput(
            sheet_no=sh["sheet_no"], root_unit=sh["root_unit"],
            views=S02Out.model_validate(sites["S02"][sc]).views,
            view_scales=S04Out.model_validate(sites["S04"][sc]).view_scales,
            units=S07Out.model_validate(sites["S07"][sc]),
            layer_roles=S05Out.model_validate(sites["S05"][sc]),
            origin=S17Out.model_validate(s17) if (s17 and sh["type"] == "ga") else None,
        )
        out.append((bundle / sh["file"], si))
    return out


def verify_spec(spec: EquipmentSpec, bundle: Path) -> List[SheetResult]:
    results = []
    for dxf, si in sheet_inputs(bundle):
        try:
            asm = Assembly(spec, si.root_unit)
        except (GeomError, KeyError) as e:
            r = SheetResult(si.sheet_no, si.root_unit, error=f"{type(e).__name__}: {e}")
            results.append(r)
            continue
        results.append(compare_sheet(asm, load_ir(dxf), si))
    return results


def truth_spec(bundle: Path) -> EquipmentSpec:
    return EquipmentSpec.model_validate_json((bundle / "spec.json").read_text(encoding="utf-8"))


def summarize(results: List[SheetResult]) -> dict:
    ious = [u.iou for r in results for v in r.views for u in v.units if u.status in ("ok", "mismatch")]
    return {
        "sheets": len(results),
        "ok": sum(r.ok for r in results),
        "min_view_iou": min((r.min_view_iou for r in results if r.error is None), default=0.0),
        "min_unit_iou": min(ious, default=0.0),
        "flagged": [(r.sheet_no, u.view, u.key, u.status) for r in results for u in r.flagged],
        "errors": [(r.sheet_no, r.error) for r in results if r.error],
    }


def flagged_units(results: List[SheetResult]) -> set:
    out = set()
    for r in results:
        if r.error:
            out.add("*")
        for u in r.flagged:
            out.add(u.key.split("@")[0])
    return out


def joint_checks(spec: EquipmentSpec) -> List[dict]:
    """명세의 모든 비고정 관절을 범위 끝(없으면 home+100)으로 움직여 하위 유닛 동반 이동을 확인한다."""
    from eqtwin.geom.build import check_joint_follow
    asm = Assembly(spec)
    out = []
    for u in spec.units:
        if u.joint.type == "fixed":
            continue
        q = u.joint.range[1] if u.joint.range else u.joint.home + 100.0
        if q == u.joint.home and u.joint.range:
            q = u.joint.range[0]
        out.append(check_joint_follow(asm, u.id, q))
    return out


def eval_all(root: Path, inject_types: List[str]) -> dict:
    """묶음 전부: 정답 명세 대조 + 관절 확인 + (선택) 오류 주입 대조."""
    from mock.inject import inject
    dirs = sorted(p for p in root.iterdir() if (p / "manifest.json").exists())
    rep = {"bundles": len(dirs), "truth": {"sheets": 0, "sheets_ok": 0, "views": 0, "min_view_iou": 1.0,
                                            "min_unit_iou": 1.0, "false_flags": []},
           "joints": {"checked": 0, "ok": 0, "fail": []},
           "inject": {t: {"n": 0, "detected": 0, "localized": 0, "miss": []} for t in inject_types},
           "per_bundle": {}}
    for d in dirs:
        spec = truth_spec(d)
        res = verify_spec(spec, d)
        s = summarize(res)
        t = rep["truth"]
        t["sheets"] += s["sheets"]
        t["sheets_ok"] += s["ok"]
        t["views"] += sum(len(r.views) for r in res)
        t["min_view_iou"] = min(t["min_view_iou"], s["min_view_iou"])
        t["min_unit_iou"] = min(t["min_unit_iou"], s["min_unit_iou"])
        t["false_flags"] += [(d.name,) + f for f in s["flagged"]] + [(d.name,) + e for e in s["errors"]]
        js = joint_checks(spec)
        rep["joints"]["checked"] += len(js)
        rep["joints"]["ok"] += sum(j["ok"] for j in js)
        rep["joints"]["fail"] += [(d.name, j["unit"]) for j in js if not j["ok"]]
        pb = {"min_view_iou": s["min_view_iou"], "min_unit_iou": s["min_unit_iou"], "joints": len(js)}
        if inject_types:
            lab = json.loads((d / "labels.json").read_text(encoding="utf-8"))
            roots = [x["root_unit"] for x in lab["sheets"] if x["root_unit"]]
            for kind in inject_types:
                sp, rec = inject(spec, kind, lab["meta"]["seed"], roots)
                r2 = verify_spec(sp, d)
                fl = flagged_units(r2)
                det = bool(fl) or any(not r.ok for r in r2)
                e = rep["inject"][kind]
                e["n"] += 1
                e["detected"] += det
                e["localized"] += rec["unit"] in fl
                if not det:
                    e["miss"].append((d.name, rec))
                pb[kind] = {"unit": rec["unit"], "detail": rec["detail"], "detected": det,
                            "flagged": sorted(fl)}
        rep["per_bundle"][d.name] = pb
    return rep
