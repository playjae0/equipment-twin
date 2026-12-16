"""R5 자리별 단독 채점: 앞 자리는 정답 레이블(fixture)로 고정하고, 대상 자리만 규칙 resolver로 푼다.

자리 출력과 정답의 비교는 eqtwin.score.site_scorers의 자리별 채점 함수(허용 오차 포함)를 쓴다.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from eqtwin.pipeline import context as C
from eqtwin.score import site_scorers as SS
from eqtwin.sites.base import SiteInput
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from eqtwin.sites.resolvers import RuleResolver
from eqtwin.sites.rules import default_rules
from mock.eval_verify import load_ir

RULE_SITES = ["S01", "S02", "S03", "S04", "S05", "S06", "S07", "S09", "S10", "S11", "S12",
              "S13", "S14", "S15", "S16", "S17", "S18", "S19", "S21"]

# 5장 목표(정답률 기준). 위치(S18)는 별도 허용 오차로 판정한 뒤 정답률.
TARGETS = {"S01": 0.95, "S02": 0.95, "S03": 0.90, "S04": 1.00, "S05": 0.95, "S06": 0.95, "S07": 0.90,
           "S09": 0.95, "S10": 0.90, "S11": 0.90, "S12": 0.95, "S13": 0.90, "S14": 0.90, "S15": 0.90,
           "S16": 0.95, "S17": 1.00, "S18": 0.95, "S19": 0.90, "S21": 0.95}


def make_runner(reg: Optional[SiteRegistry] = None) -> SiteRunner:
    reg = reg or SiteRegistry.load()
    return SiteRunner(reg, {"rule": RuleResolver(default_rules())},
                      overrides={s: ["rule"] for s in RULE_SITES})


def load_bundle(bundle: Path) -> Tuple[dict, C.Bundle]:
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    sheets = [C.SheetData(bundle / sh["file"], load_ir(bundle / sh["file"])) for sh in lab["sheets"]]
    return lab, C.Bundle(sheets)


def _score(site: str, pred: Optional[dict], truth: dict, ctx: dict, lab: dict, scope: str) -> float:
    if pred is None:
        return 0.0
    if site == "S03":
        units = lab["sites"]["S07"][scope]["units"]
        tb = {(v, u["unit_key"]): bb for u in units for v, bb in u["view_bbox"].items()}
        gb = {x["gid"]: x["bbox"] for lst in ctx["view_groups"].values() for x in lst}
        return SS.pairs_bbox(pred, truth, pred_bbox=gb, truth_bbox=tb)
    if site == "S18":
        tol = 5.0 if lab["meta"]["difficulty"] == "d0" else 10.0
        return SS.position_tol(tol)(pred, truth)
    return SS.by_site(site)(pred, truth)


def run_one(runner: SiteRunner, site: str, scope: str, ctx: Optional[dict]):
    if ctx is None:
        return None, False, "입력 없음"
    try:
        d = runner.run(SiteInput(site_id=site, scope_id=scope, context=ctx))
    except KeyError as e:
        return None, False, f"입력 누락 {e}"
    call = d.call
    out = call.output if call is not None else None
    if out is not None:
        model = runner.reg.output_model(site)
        try:
            out = model.model_validate(out).model_dump(mode="json")
        except Exception:
            pass
    return out, d.accepted, ""


def single_site(bundle: Path, runner: Optional[SiteRunner] = None, sites: Optional[List[str]] = None) -> Dict[str, List[dict]]:
    runner = runner or make_runner()
    lab, b = load_bundle(bundle)
    board = C.Board.from_labels(lab["sites"])
    res: Dict[str, List[dict]] = {}

    def add(site, scope, ctx):
        truth = lab["sites"].get(site, {}).get(scope)
        if truth is None:
            return
        pred, acc, err = run_one(runner, site, scope, ctx)
        sc = _score(site, pred, truth, ctx or {}, lab, scope)
        res.setdefault(site, []).append({"bundle": bundle.name, "scope": scope, "score": sc, "accepted": acc,
                                         "error": err, "pred": pred if sc < 1.0 else None,
                                         "truth": truth if sc < 1.0 else None})

    sel = set(sites or RULE_SITES)
    for sd in b.sheets:
        sc = sd.scope
        for site, fn in (("S05", C.ctx_s05), ("S02", C.ctx_s02), ("S01", C.ctx_s01), ("S06", C.ctx_s06),
                         ("S04", C.ctx_s04), ("S03", C.ctx_s03), ("S09", C.ctx_s09), ("S10", C.ctx_s10),
                         ("S12", C.ctx_s12)):
            if site in sel:
                add(site, sc, fn(sd, board))
        if "S07" in sel:
            add("S07", sc, C.ctx_s07(sd, board, use_pairs=False))
    eq = b.eq_scope
    if "S11" in sel:
        add("S11", eq, C.ctx_s11(b, board))
    if "S17" in sel:
        add("S17", eq, C.ctx_s17(b, board))
    for uid in C.unit_ids(b, board):
        us = f"unit:{uid}"
        for site, fn in (("S13", C.ctx_s13), ("S14", C.ctx_s14), ("S15", C.ctx_s15), ("S16", C.ctx_s16),
                         ("S08", C.ctx_s08), ("S20", C.ctx_s20),
                         ("S18", C.ctx_s18), ("S19", C.ctx_s19), ("S21", C.ctx_s21)):
            if site in sel:
                add(site, us, fn(b, board, uid))
    return res


def table(results: Dict[str, List[dict]]) -> List[dict]:
    rows = []
    for site in RULE_SITES:
        items = results.get(site, [])
        if not items:
            continue
        acc = sum(i["score"] for i in items) / len(items)
        rows.append({"site": site, "n": len(items), "accuracy": round(acc, 4),
                     "accepted": round(sum(i["accepted"] for i in items) / len(items), 4),
                     "target": TARGETS[site], "met": acc >= TARGETS[site] - 1e-9})
    return rows


def run_all(root: Path, sites: Optional[List[str]] = None) -> dict:
    runner = make_runner()
    merged: Dict[str, List[dict]] = {}
    t0 = time.time()
    by_diff: Dict[str, Dict[str, List[dict]]] = {}
    for bundle in sorted(p for p in root.iterdir() if (p / "labels.json").exists()):
        r = single_site(bundle, runner, sites)
        diff = bundle.name.split("_")[1]
        for k, v in r.items():
            merged.setdefault(k, []).extend(v)
            by_diff.setdefault(diff, {}).setdefault(k, []).extend(v)
    return {"table": table(merged), "by_difficulty": {d: table(r) for d, r in by_diff.items()},
            "failures": {k: [i for i in v if i["score"] < 1.0][:10] for k, v in merged.items()},
            "seconds": round(time.time() - t0, 1)}


# ---- 전체 통로(e2e) 채점 ---------------------------------------------------------------
def fixture_for_llm_sites(lab: dict) -> Dict[Tuple[str, str], dict]:
    """R5에서 LLM 자리(S08 이름·기능, S20 관절 종류)만 정답 fixture로 둔다."""
    out = {}
    for s in ("S08", "S20"):
        for sc, v in lab["sites"].get(s, {}).items():
            out[(s, sc)] = v
    return out


def e2e(bundle: Path) -> dict:
    from eqtwin.pipeline.run import Pipeline, default_runner
    from mock.eval_verify import truth_spec
    from mock.model import instances

    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    runner = default_runner(fixture_for_llm_sites(lab))
    res = Pipeline(runner).run([bundle / sh["file"] for sh in lab["sheets"]])
    out = {"bundle": bundle.name, "summary": res.summary()}
    # 자리별 통로 정답률(정답 레이블 범위 기준, 앞 자리 오류가 누적된 값)
    sites: Dict[str, List[float]] = {}
    for site in RULE_SITES:
        for scope, truth in lab["sites"].get(site, {}).items():
            pred = res.board.get(site, scope)
            if site == "S03":
                sc = 1.0 if pred is not None else 0.0
                sd = res.bundle.sheet(scope.split(":", 1)[1])
                if pred is not None and sd is not None:
                    groups, _ = C.view_groups(sd, res.board)
                    sc = _score(site, pred, truth, {"view_groups": groups}, lab, scope)
            else:
                sc = _score(site, pred, truth, {}, lab, scope)
            sites.setdefault(site, []).append(sc)
    out["sites"] = {k: round(sum(v) / len(v), 4) for k, v in sites.items()}
    # 유닛 위치 오차: 정답 명세와 통로 명세의 인스턴스 원점(설비 좌표) 비교
    errs, missing = {}, []
    if res.spec is not None:
        try:
            pi = {i.key: i for i in instances(res.spec)}
        except Exception as e:
            pi = {}
            out["instance_error"] = f"{type(e).__name__}: {e}"
        for t in instances(truth_spec(bundle)):
            p = pi.get(t.key)
            if p is None:
                missing.append(t.key)
                continue
            errs[t.key] = round(max(abs(a - b) for a, b in zip(p.origin, t.origin)), 3)
    out["pos_err_max"] = max(errs.values()) if errs else None
    out["pos_missing"] = missing
    out["pos_bad"] = {k: v for k, v in errs.items() if v > 5.0}
    return out


def run_e2e(root: Path) -> dict:
    t0 = time.time()
    rows = [e2e(b) for b in sorted(p for p in root.iterdir() if (p / "labels.json").exists())]
    site_acc: Dict[str, List[float]] = {}
    for r in rows:
        for k, v in r["sites"].items():
            site_acc.setdefault(k, []).append(v)
    d0 = [r["pos_err_max"] for r in rows if "_d0_" in r["bundle"] and r["pos_err_max"] is not None]
    d1 = [r["pos_err_max"] for r in rows if "_d1_" in r["bundle"] and r["pos_err_max"] is not None]
    return {
        "bundles": len(rows),
        "completed": sum(1 for r in rows if r["summary"]["error"] is None and r["summary"]["units"] > 0),
        "spec_valid": sum(1 for r in rows if not r["summary"]["validation_errors"]),
        "verify_ok_sheets": sum(r["summary"]["verify_ok"] for r in rows),
        "verify_sheets": sum(r["summary"]["verify_sheets"] for r in rows),
        "pos_err_max_d0": max(d0) if d0 else None, "pos_err_max_d1": max(d1) if d1 else None,
        "pos_missing": sum(len(r["pos_missing"]) for r in rows),
        "site_accuracy": {k: round(sum(v) / len(v), 4) for k, v in sorted(site_acc.items())},
        "human_queue": sum(r["summary"]["human_queue"] for r in rows),
        "provisional": sum(r["summary"]["provisional"] for r in rows),
        "seconds": round(time.time() - t0, 1),
        "rows": rows,
    }
