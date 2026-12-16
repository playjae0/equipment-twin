"""R7 진단 루프 측정: 정답 명세에 오류 7종을 넣고 루프가 되돌려 놓는지 본다.

묶음: M1·M2 각 seed 5개(m1_d0_s000~004, m2_d0_s000~004) × 오류 7종 = 70건.
도면 쪽 판단 자리 결과는 정답 레이블(R4 eval_verify와 같음). 차이는 명세 오류만 반영된다.

구성
| 이름 | S22·S23 주체 순서 | LLM |
|---|---|---|
| rule | 규칙 → 사람 | 없음 |
| rule_oracle | 규칙 → LLM → 사람 | mock oracle, 오류 0 |
| llm_oracle | LLM → 사람 | mock oracle, 오류 0 |
| rule_mock20 | 규칙 → LLM → 사람 | mock, 오류 20% |
| llm_mock20 | LLM → 사람 | mock, 오류 20% |
| llm_mock50 | LLM → 사람 | mock, 오류 50% (악화 패치를 일부러 많이 만들어 되돌림을 시험) |

oracle: S22 = 넣은 오류 기록(종류·유닛), S23 = 현재 명세 → 정답 명세 차이 패치. 현재 명세가 정답과 같으면 답하지 않는다.

독립 확인(루프 코드와 별도 경로: mock.eval_verify.verify_spec + 패치 재적용)
- 루프 종료: 예외 없이 pass·handoff로 끝나고 반복 ≤ 상한
- 악화 패치 되돌림: 시도한 패치를 처음부터 다시 적용해 결함 점수를 다시 계산, 나빠지거나 같은 패치가 채택된 적이 없어야 함
- 통과 판정 후 기준 미달: pass로 끝난 명세를 다시 대조해 모든 도면 ok
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from eqtwin.diag.loop import run_loop
from eqtwin.diag.patch import PatchError, apply_patch, spec_diff, spec_hash, spec_matches
from eqtwin.diag.report import SheetSrc, unit_penalty
from eqtwin.diag.rules import diag_rules
from eqtwin.geom.build import GeomError
from eqtwin.llm import build_resolver
from eqtwin.llm.clients import MockClient
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from eqtwin.sites.resolvers import RuleResolver
from mock.eval_verify import load_ir, sheet_inputs, truth_spec, verify_spec
from mock.inject import ERROR_TYPES, inject

EVAL_VERSION = "mock-diag-1.0"
DEFAULT_BUNDLES = [f"m{m}_d0_s{s:03d}" for m in (1, 2) for s in range(5)]
CONFIGS = {
    "rule": (["rule"], None),
    "rule_oracle": (["rule", "llm"], 0.0),
    "llm_oracle": (["llm"], 0.0),
    "rule_mock20": (["rule", "llm"], 0.2),
    "llm_mock20": (["llm"], 0.2),
    "llm_mock50": (["llm"], 0.5),
}
CFG = {"llm": {"max_retries": 2, "images": {"enabled": False}}}


class DiagOracle:
    def __init__(self):
        self.truth = None
        self.rec: Optional[dict] = None
        self.ctx: Dict = {}

    def __call__(self, site: str, scope: str):
        from eqtwin.spec.schema import EquipmentSpec
        if self.truth is None or "spec" not in self.ctx:
            return None
        cur = EquipmentSpec.model_validate(self.ctx["spec"])
        if spec_matches(cur, self.truth, tol=1e-6):
            return None
        if site == "S22":
            return {"causes": [{"type": self.rec["type"], "unit": self.rec["unit"], "evidence": ["oracle"]}]}
        if site == "S23":
            ops = spec_diff(cur, self.truth)
            return {"patch": ops, "rationale": "oracle"} if ops else None
        return None


class Tap:
    """LLM resolver 앞에서 문맥을 oracle에 넘긴다(평가 전용)."""
    kind = "llm"

    def __init__(self, inner, oracle: DiagOracle):
        self.inner, self.oracle = inner, oracle

    def resolve(self, site, inp):
        self.oracle.ctx = inp.context
        return self.inner.resolve(site, inp)


def indep_defect(spec, bundle: Path) -> float:
    """루프와 별도 경로(R4 eval_verify)로 결함 점수 계산."""
    d = 0.0
    for r in verify_spec(spec, bundle):
        if r.error:
            d += 100.0
            continue
        for v in r.views:
            for u in v.units:
                d += unit_penalty(u.status, u.iou, u.dc_mm, u.dsize_mm)
    return round(d, 6)


def check_case(res, start_spec, bundle: Path, max_iter: int) -> dict:
    state = start_spec
    bad_accept, worse_total, worse_rolled = [], 0, 0
    for a in res.attempts:
        before = indep_defect(state, bundle)
        try:
            new = apply_patch(state, a.patch)
            after = indep_defect(new, bundle)
        except (PatchError, GeomError, KeyError, ValueError):
            new, after = None, None
        worse = after is None or after >= before - 1e-6
        if worse:
            worse_total += 1
            if a.action == "accepted":
                bad_accept.append(a.iteration)
            else:
                worse_rolled += 1
        if a.action == "accepted" and new is not None:
            state = new
    final_same = spec_hash(state) == spec_hash(res.spec)
    passed_ok = None
    if res.status == "pass":
        passed_ok = all(r.ok for r in verify_spec(res.spec, bundle))
    return {"terminated": res.status in ("pass", "handoff") and res.iterations <= max_iter,
            "worse": worse_total, "worse_rolled": worse_rolled, "bad_accept": bad_accept,
            "replay_same": final_same, "pass_recheck_ok": passed_ok}


def run_config(name: str, root: Path, bundles: Sequence[str], types: Sequence[str], seed: int = 0,
               max_iter: int = 5) -> dict:
    kinds, err = CONFIGS[name]
    reg = SiteRegistry.load()
    resolvers = {"rule": RuleResolver(diag_rules())}
    oracle = DiagOracle()
    if err is not None:
        client = MockClient(oracle, error_rate=err, seed=seed)
        resolvers["llm"] = Tap(build_resolver(CFG, client, reg), oracle)
    items = []
    t0 = time.time()
    for bn in bundles:
        b = root / bn
        lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
        roots = [x["root_unit"] for x in lab["sheets"] if x["root_unit"]]
        srcs = [SheetSrc(load_ir(p), si) for p, si in sheet_inputs(b)]
        truth = truth_spec(b)
        for t in types:
            sp, rec = inject(truth, t, lab["meta"]["seed"], roots)
            oracle.truth, oracle.rec, oracle.ctx = truth, rec, {}
            runner = SiteRunner(reg, resolvers)
            item = {"bundle": bn, "type": t, "unit": rec["unit"], "detail": rec["detail"]}
            try:
                res = run_loop(sp, srcs, runner, max_iter=max_iter, scope=f"run:{bn}/{t}", kinds=kinds)
                chk = check_case(res, sp, b, max_iter)
                item.update(status=res.status, reason=res.reason, iterations=res.iterations,
                            initial_defect=res.initial_defect, final_defect=res.final.defect,
                            truth_match=spec_matches(res.spec, truth), seconds=res.seconds,
                            attempts=[{"it": a.iteration, "s22": a.s22_by, "s23": a.s23_by, "action": a.action,
                                       "before": a.defect_before, "after": a.defect_after,
                                       "causes": [(c["type"], c["unit"]) for c in a.causes][:6]}
                                      for a in res.attempts],
                            queued=res.queued, **chk)
            except Exception as e:      # 루프 종료 기준: 예외도 미종료로 센다
                item.update(status="exception", error=f"{type(e).__name__}: {e}", terminated=False,
                            worse=0, worse_rolled=0, bad_accept=[], replay_same=False, pass_recheck_ok=None)
            items.append(item)
    return {"config": name, "kinds": kinds, "llm_error_rate": err, "items": items,
            "seconds": round(time.time() - t0, 1)}


def summarize(cfg: dict) -> dict:
    it = cfg["items"]
    n = len(it)
    by_type: Dict[str, dict] = {}
    for x in it:
        e = by_type.setdefault(x["type"], {"n": 0, "pass": 0, "truth": 0, "handoff": 0})
        e["n"] += 1
        e["pass"] += x.get("status") == "pass"
        e["truth"] += bool(x.get("truth_match"))
        e["handoff"] += x.get("status") == "handoff"
    worse = sum(x["worse"] for x in it)
    rolled = sum(x["worse_rolled"] for x in it)
    passed = [x for x in it if x.get("status") == "pass"]
    att = [a for x in it for a in x.get("attempts", [])]
    return {
        "config": cfg["config"], "n": n,
        "terminated": sum(bool(x["terminated"]) for x in it),
        "pass": len(passed), "recovery_rate": round(len(passed) / n, 4) if n else 0.0,
        "truth_match": sum(bool(x.get("truth_match")) for x in it),
        "handoff": sum(x.get("status") == "handoff" for x in it),
        "exceptions": [(x["bundle"], x["type"], x.get("error")) for x in it if x.get("status") == "exception"],
        "attempts": len(att), "accepted": sum(a["action"] == "accepted" for a in att),
        "worse_patches": worse, "worse_rolled_back": rolled,
        "worse_rollback_rate": round(rolled / worse, 4) if worse else 1.0,
        "bad_accepts": [(x["bundle"], x["type"], x["bad_accept"]) for x in it if x["bad_accept"]],
        "replay_mismatch": [(x["bundle"], x["type"]) for x in it if not x.get("replay_same", True)],
        "pass_then_fail": [(x["bundle"], x["type"]) for x in passed if x.get("pass_recheck_ok") is False],
        "mean_iterations": round(sum(x.get("iterations", 0) for x in it) / n, 3) if n else 0.0,
        "by_type": by_type,
        "by_resolver": _by_resolver(att),
        "seconds": cfg["seconds"],
    }


def _by_resolver(att: List[dict]) -> dict:
    out: Dict[str, dict] = {}
    for a in att:
        e = out.setdefault(a["s23"] or "-", {"attempts": 0, "accepted": 0})
        e["attempts"] += 1
        e["accepted"] += a["action"] == "accepted"
    return out


def run(root: Path, configs: Sequence[str] = tuple(CONFIGS), bundles: Sequence[str] = DEFAULT_BUNDLES,
        types: Sequence[str] = ERROR_TYPES, seed: int = 0, max_iter: int = 5) -> dict:
    out = {"version": EVAL_VERSION, "bundles": list(bundles), "types": list(types), "max_iter": max_iter,
           "seed": seed, "configs": {}, "summary": {}}
    for c in configs:
        r = run_config(c, root, bundles, types, seed, max_iter)
        out["configs"][c] = r
        out["summary"][c] = summarize(r)
    s = out["summary"]
    all_cfg = list(s.values())
    out["criteria"] = {
        "loop_terminated_100": all(x["terminated"] == x["n"] for x in all_cfg),
        "worse_rollback_100": all(x["worse_rolled_back"] == x["worse_patches"] and not x["bad_accepts"] for x in all_cfg),
        "oracle_recovery_ge_90": all(s[c]["recovery_rate"] >= 0.9 for c in ("rule_oracle", "llm_oracle") if c in s),
        "pass_then_fail_0": all(not x["pass_then_fail"] for x in all_cfg),
        "replay_consistent": all(not x["replay_mismatch"] for x in all_cfg),
    }
    out["ok"] = all(out["criteria"].values())
    return out


# ---- G2: 주체별 전체 통로 ----------------------------------------------------------------
PATH_MODES = ("rule", "llm", "human")


def subject_paths(root: Path, bundles: Optional[Sequence[str]] = None, seed: int = 0) -> dict:
    """전 자리를 한 주체(rule·llm·human)로 채워 전체 통로를 돌리고 끝까지 가는지 본다.

    rule = 기본 통로(규칙 + LLM 자리 S08·S20은 llm), llm = 전 자리 llm → 사람(MockClient oracle, 오류 0),
    human = 전 자리 사람 확인 큐. 측정: 예외 없이 끝남, 명세 생성, 사람 큐 건수, 주체별 채택 수.
    llm 경로의 정답 oracle은 자리 단독 측정(R6)의 범위 이름 기준이라, 통로 안에서 범위 이름이 다른 자리는
    답을 못 찾고 사람 큐로 간다(정확도 측정이 아니라 "끝까지 동작" 확인).
    """
    from mock.eval_llm import CFG, SwitchOracle, oracle_for
    from eqtwin.pipeline.run import Pipeline, default_runner
    names = list(bundles) if bundles else sorted(p.name for p in root.iterdir() if (p / "labels.json").exists())
    reg = SiteRegistry.load()
    sites = [d.id for d in reg.all()]
    out: Dict[str, dict] = {m: {"n": 0, "finished": 0, "spec": 0, "units": 0, "human_queue": 0, "accepted": 0,
                                "by_resolver": {}, "exceptions": []} for m in PATH_MODES}
    t0 = time.time()
    for name in names:
        b = root / name
        lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
        files = [b / sh["file"] for sh in lab["sheets"]]
        for mode in PATH_MODES:
            o = SwitchOracle()
            o.table = oracle_for(b)
            llm = build_resolver(CFG, MockClient(o, error_rate=0.0, seed=seed), reg)
            runner = default_runner(llm=llm)
            if mode == "llm":
                runner.overrides.update({s: ["llm", "human"] for s in sites})
            elif mode == "human":
                runner.overrides.update({s: ["human"] for s in sites})
            e = out[mode]
            e["n"] += 1
            try:
                res = Pipeline(runner).run(files)
            except Exception as ex:  # noqa: BLE001 - 측정: 예외를 기록
                e["exceptions"].append(f"{name}: {type(ex).__name__}: {ex}")
                continue
            sm = res.summary()
            e["finished"] += sm["error"] is None
            e["spec"] += res.spec is not None
            e["units"] += sm["units"]
            e["human_queue"] += sm["human_queue"]
            e["accepted"] += sm["accepted"]
            acc_ids = {oc.call_id for oc in res.outcomes if oc.accepted}
            for c in res.runner.log.calls:
                if c.call_id in acc_ids:
                    k = getattr(c.resolver, "value", str(c.resolver))
                    e["by_resolver"][k] = e["by_resolver"].get(k, 0) + 1
    return {"bundles": names, "modes": out, "seconds": round(time.time() - t0, 1)}
