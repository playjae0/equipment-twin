"""형상 채점(R14~): D3(M3 부품 이송 모듈) 유닛별로 S13 형상이 정답 형상과 얼마나 같은지 잰다.

두 가지로 잰다.
- single: 앞 자리(S01~S12)를 정답 레이블로 고정하고 S13 규칙만 돌린 형상(형상 판단 자체의 실력)
- e2e: 전체 통로(규칙 + fixture S08·S20)가 만든 명세의 형상(앞 자리 오류 포함)

유닛별 지표
- kind_ok: 형상 종류 일치(box·cylinder·prism·lathe·hull)
- vol_iou: 부피 IoU (경계 상자 최소 모서리를 맞춘 뒤 64³ 격자 표본)
- sil_iou: 뷰별 투영 IoU의 최소값. 기준 = 도면에 그린 실제 윤곽(정답 실루엣, 구멍 포함), 비교 = 예측 mesh 투영
- holes_ok: 관통 구멍 수 일치
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from eqtwin.geom import parts as P
from eqtwin.geom.build import GeomError, unit_mesh
from eqtwin.spec.schema import Shape, Unit
from eqtwin.verify.compare import project_mesh

D3_ROOT = Path(__file__).resolve().parent / "out_d3"
TARGETS = {"kind_acc": 0.95, "vol_iou_median": 0.98, "vol_iou_min": 0.90, "sil_iou_min": 0.98, "holes_acc": 0.95}


def _mesh_of(shape: dict):
    return unit_mesh(Unit(id="X", name="X", shape=Shape.model_validate(shape)))


def silhouette_iou(pred: dict, truth: dict) -> Dict[str, float]:
    """뷰별 IoU. 둘 다 경계 상자 최소 모서리를 원점으로 맞춘다."""
    m = _mesh_of(pred)
    m.apply_translation(-m.bounds[0])
    tl, _ = P.shape_bounds(truth)
    out = {}
    for v, poly in P.view_silhouettes(truth).items():
        ui, vi, _ = P.VIEWS[v]
        t = __import__("shapely").affinity.translate(poly, -tl[ui], -tl[vi])
        pm = project_mesh(m, "XYZ"[ui], "XYZ"[vi])
        u = pm.union(t).area
        out[v] = round(pm.intersection(t).area / u, 5) if u > 0 else 0.0
    return out


def shape_metrics(pred: Optional[dict], truth: dict) -> dict:
    if pred is None:
        return {"kind_ok": False, "vol_iou": 0.0, "sil_iou": 0.0, "holes_ok": False, "pred_kind": None,
                "truth_kind": truth["kind"], "error": "형상 없음"}
    try:
        vol = P.volume_iou(pred, truth)
        sil = silhouette_iou(pred, truth)
        err = None
    except (GeomError, P.PartError, KeyError, ValueError) as e:
        vol, sil, err = 0.0, {}, f"{type(e).__name__}: {e}"
    return {"kind_ok": pred["kind"] == truth["kind"], "vol_iou": round(vol, 4),
            "sil_iou": min(sil.values()) if sil else 0.0, "sil_views": sil,
            "holes_ok": P.hole_count(pred) == P.hole_count(truth),
            "pred_kind": pred["kind"], "truth_kind": truth["kind"], "error": err}


def summarize(rows: List[dict]) -> dict:
    if not rows:
        return {"units": 0}
    vols = [r["vol_iou"] for r in rows]
    sils = [r["sil_iou"] for r in rows]
    by_kind: Dict[str, List[float]] = {}
    for r in rows:
        by_kind.setdefault(r["truth_kind"], []).append(r["vol_iou"])
    out = {"units": len(rows),
           "kind_acc": round(sum(r["kind_ok"] for r in rows) / len(rows), 4),
           "vol_iou_median": round(statistics.median(vols), 4), "vol_iou_min": round(min(vols), 4),
           "vol_iou_mean": round(sum(vols) / len(vols), 4),
           "sil_iou_median": round(statistics.median(sils), 4), "sil_iou_min": round(min(sils), 4),
           "holes_acc": round(sum(r["holes_ok"] for r in rows) / len(rows), 4),
           "by_kind": {k: {"n": len(v), "vol_iou_median": round(statistics.median(v), 4),
                           "vol_iou_min": round(min(v), 4)} for k, v in sorted(by_kind.items())}}
    out["met"] = {k: out[k] >= t - 1e-9 for k, t in TARGETS.items()}
    return out


def single(bundle: Path, runner=None) -> List[dict]:
    from eqtwin.pipeline import context as C
    from mock.eval_sites import load_bundle, make_runner, run_one
    runner = runner or make_runner()
    lab, b = load_bundle(bundle)
    board = C.Board.from_labels(lab["sites"])
    rows = []
    for scope, truth in sorted(lab["sites"]["S13"].items()):
        uid = scope.split(":", 1)[1]
        pred, _, err = run_one(runner, "S13", scope, C.ctx_s13(b, board, uid))
        r = shape_metrics(pred["shape"] if pred else None, truth["shape"])
        r.update(bundle=bundle.name, unit=uid)
        rows.append(r)
    return rows


def e2e(bundle: Path) -> List[dict]:
    from eqtwin.pipeline.run import Pipeline, default_runner
    from mock.eval_sites import fixture_for_llm_sites
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    res = Pipeline(default_runner(fixture_for_llm_sites(lab))).run([bundle / sh["file"] for sh in lab["sheets"]])
    pred = {u.id: u.shape.model_dump() for u in res.spec.units} if res.spec is not None else {}
    rows = []
    for scope, truth in sorted(lab["sites"]["S13"].items()):
        uid = scope.split(":", 1)[1]
        r = shape_metrics(pred.get(uid), truth["shape"])
        r.update(bundle=bundle.name, unit=uid)
        rows.append(r)
    return rows


def ensure_d3(root: Path = D3_ROOT) -> List[Path]:
    from mock.build import D3_SEEDS, DIFFICULTIES, bundle_name, write_bundle
    out = []
    for d in DIFFICULTIES:
        for s in D3_SEEDS:
            p = root / bundle_name("m3", d, s)
            out.append(p if (p / "labels.json").exists() else write_bundle(root, "m3", d, s))
    return out


def run(root: Path = D3_ROOT, do_e2e: bool = True, limit: int = 0) -> dict:
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    t0 = time.time()
    bundles = ensure_d3(root)
    if limit:
        bundles = bundles[:limit]
    from mock.eval_sites import make_runner
    runner = make_runner()
    s_rows: List[dict] = []
    e_rows: List[dict] = []
    for b in bundles:
        s_rows += single(b, runner)
        if do_e2e:
            e_rows += e2e(b)
    rep = {"bundles": len(bundles), "single": summarize(s_rows),
           "single_failures": [r for r in s_rows if not r["kind_ok"] or r["vol_iou"] < 0.98][:30],
           "seconds": round(time.time() - t0, 1)}
    if do_e2e:
        rep["e2e"] = summarize(e_rows)
        rep["e2e_by_difficulty"] = {d: summarize([r for r in e_rows if f"_{d}_" in r["bundle"]])
                                    for d in sorted({r["bundle"].split("_")[1] for r in e_rows})}
        rep["e2e_failures"] = [r for r in e_rows if not r["kind_ok"] or r["vol_iou"] < 0.98][:30]
    return rep


def lines(rep: dict) -> List[str]:
    out = [f"D3 묶음 {rep['bundles']}개, {rep['seconds']}초"]
    for key in ("single", "e2e"):
        s = rep.get(key)
        if not s:
            continue
        out.append(f"[{key}] 유닛 {s['units']}  종류 정답 {s.get('kind_acc')}  부피 IoU 중앙 {s.get('vol_iou_median')}"
                   f" 최소 {s.get('vol_iou_min')}  투영 IoU 중앙 {s.get('sil_iou_median')} 최소 {s.get('sil_iou_min')}"
                   f"  구멍 {s.get('holes_acc')}")
        for k, v in (s.get("by_kind") or {}).items():
            out.append(f"    {k:9s} n={v['n']:3d} 부피 IoU 중앙 {v['vol_iou_median']} 최소 {v['vol_iou_min']}")
    for d, s in (rep.get("e2e_by_difficulty") or {}).items():
        out.append(f"[e2e {d}] 유닛 {s['units']}  종류 정답 {s.get('kind_acc')}  부피 IoU 중앙 {s.get('vol_iou_median')}"
                   f" 최소 {s.get('vol_iou_min')}")
    return out


if __name__ == "__main__":
    import sys
    rep = run(do_e2e="--no-e2e" not in sys.argv)
    for ln in lines(rep):
        print(ln)
    if len(sys.argv) > 1 and sys.argv[1].endswith(".json"):
        Path(sys.argv[1]).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
