"""D2(지저분한 폴더) 채점: 도면 고르기·처리 가능성(S26)·범위 → 통로 결과. 계획서 docs/plan/04 4장.

- 선택: 파일별 고름/뺌이 정답(prep_labels.json files[].use)과 같은 비율
- 판정: S26 verdict 정답률
- 범위: 정답 crop이 있는 파일에서 제안 crop의 IoU ≥ 0.99 비율
- 통로: 제안 prep으로 돌린 명세가 생기고 유닛 수가 정답 명세와 같은 묶음 수, 자기 대조 통과 도면 비율,
  유닛 위치 오차(D1 묶음과 같아야 함). 비교용으로 prep 없이(폴더 전부) 돌린 결과도 센다.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List

from eqtwin.pipeline.prep import iou, sources_from_prep
from eqtwin.pipeline.survey import survey

from .eval_sites import fixture_for_llm_sites


def _pipeline(bundle: Path, sources) -> dict:
    from eqtwin.pipeline.run import Pipeline, default_runner
    from mock.eval_verify import truth_spec
    from mock.model import instances
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    res = Pipeline(default_runner(fixture_for_llm_sites(lab))).run(sources)
    s = res.summary()
    truth = truth_spec(bundle)
    errs, missing = {}, []
    if res.spec is not None:
        try:
            pi = {i.key: i for i in instances(res.spec)}
        except Exception:  # noqa: BLE001
            pi = {}
        for t in instances(truth):
            p = pi.get(t.key)
            if p is None:
                missing.append(t.key)
                continue
            errs[t.key] = max(abs(a - b) for a, b in zip(p.origin, t.origin))
    return {"error": s["error"], "units": s["units"], "truth_units": len(truth.units),
            "units_ok": s["error"] is None and s["units"] == len(truth.units),
            "verify_ok": s["verify_ok"], "verify_sheets": s["verify_sheets"],
            "pos_err_max": round(max(errs.values()), 3) if errs else None, "pos_missing": len(missing),
            "human_queue": s["human_queue"], "sheets": s["sheets"]}


def eval_bundle(bundle: Path, baseline: bool = True) -> dict:
    pl = json.loads((bundle / "prep_labels.json").read_text(encoding="utf-8"))
    sv = survey(bundle)
    sel = ver = 0
    crop_n = crop_ok = 0
    rows = []
    for f in sv["files"]:
        t = pl["files"].get(f["file"])
        if t is None:
            continue
        s_ok = bool(f.get("selected")) == bool(t["use"])
        v_ok = f.get("verdict") == t["feasibility"]
        sel += s_ok
        ver += v_ok
        c_iou = None
        if t.get("crop") is not None:
            crop_n += 1
            cs = f.get("crops") or []
            c_iou = round(max((iou(c, t["crop"]) for c in cs), default=0.0), 4)
            crop_ok += c_iou >= 0.99
        rows.append({"file": f["file"], "selected": f.get("selected"), "use": t["use"], "verdict": f.get("verdict"),
                     "truth": t["feasibility"], "crop_iou": c_iou})
    out = {"bundle": bundle.name, "files": len(rows), "select_ok": sel, "verdict_ok": ver,
           "crop_n": crop_n, "crop_ok": crop_ok, "group_ok": sv["proposed_group"] == pl["group"],
           "queue": len(sv["queue"]), "rows": rows}
    out["with_prep"] = _pipeline(bundle, sources_from_prep(bundle, sv["prep"]))
    if baseline:
        out["no_prep"] = _pipeline(bundle, sorted(bundle.glob("*.dxf")))
    return out


def eval_all(root: Path, baseline: bool = True) -> dict:
    t0 = time.time()
    dirs = sorted(p for p in Path(root).iterdir() if (p / "prep_labels.json").exists())
    rows = [eval_bundle(d, baseline) for d in dirs]

    def tot(k):
        return sum(r[k] for r in rows)

    def pipe(key: str) -> dict:
        rr = [r[key] for r in rows if key in r]
        pe = [r["pos_err_max"] for r in rr if r["pos_err_max"] is not None]
        return {"bundles": len(rr), "spec": sum(1 for r in rr if r["error"] is None and r["units"] > 0),
                "units_ok": sum(1 for r in rr if r["units_ok"]),
                "verify_ok": sum(r["verify_ok"] for r in rr), "verify_sheets": sum(r["verify_sheets"] for r in rr),
                "pos_err_max": max(pe) if pe else None, "pos_missing": sum(r["pos_missing"] for r in rr),
                "human_queue": sum(r["human_queue"] for r in rr)}

    rep = {"bundles": len(rows), "files": tot("files"), "select_ok": tot("select_ok"), "verdict_ok": tot("verdict_ok"),
           "crop_n": tot("crop_n"), "crop_ok": tot("crop_ok"), "group_ok": sum(1 for r in rows if r["group_ok"]),
           "queue": tot("queue"), "with_prep": pipe("with_prep"), "no_prep": pipe("no_prep") if baseline else None,
           "seconds": round(time.time() - t0, 1), "rows": rows}
    return rep


def passed(rep: dict) -> Dict[str, bool]:
    f = max(rep["files"], 1)
    w = rep["with_prep"]
    return {
        "선택 ≥ 90%": rep["select_ok"] / f >= 0.9,
        "판정 ≥ 90%": rep["verdict_ok"] / f >= 0.9,
        "범위 IoU ≥ 0.99 전부": rep["crop_ok"] == rep["crop_n"] > 0,
        "명세 생성 전부": w["spec"] == rep["bundles"] > 0,
        "유닛 수 = 정답 전부": w["units_ok"] == rep["bundles"],
        "자기 대조 ≥ 95%": w["verify_sheets"] > 0 and w["verify_ok"] / w["verify_sheets"] >= 0.95,
    }


def lines(rep: dict) -> List[str]:
    f = max(rep["files"], 1)
    w = rep["with_prep"]
    out = [f"D2 묶음 {rep['bundles']}, 도면 {rep['files']}: 선택 {rep['select_ok']}/{f} ({100 * rep['select_ok'] / f:.1f}%), "
           f"판정(S26) {rep['verdict_ok']}/{f} ({100 * rep['verdict_ok'] / f:.1f}%), "
           f"범위 IoU≥0.99 {rep['crop_ok']}/{rep['crop_n']}, 묶음 제안 {rep['group_ok']}/{rep['bundles']}, "
           f"사람 확인 {rep['queue']}",
           f"prep 적용 통로: 명세 {w['spec']}/{w['bundles']}, 유닛 수 정답 {w['units_ok']}/{w['bundles']}, "
           f"자기 대조 {w['verify_ok']}/{w['verify_sheets']}, 위치 오차 최대 {w['pos_err_max']} mm, "
           f"누락 인스턴스 {w['pos_missing']}"]
    if rep.get("no_prep"):
        n = rep["no_prep"]
        out.append(f"비교 — prep 없이(폴더 전부): 명세 {n['spec']}/{n['bundles']}, 유닛 수 정답 {n['units_ok']}/{n['bundles']}, "
                   f"자기 대조 {n['verify_ok']}/{n['verify_sheets']}, 누락 인스턴스 {n['pos_missing']}")
    out.append(f"{rep['seconds']} s")
    return out
