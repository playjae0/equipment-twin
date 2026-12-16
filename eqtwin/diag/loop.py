"""진단 루프: 대조 → S24 판정 → S22 원인 → S23 패치 → 적용 → 다시 대조 → 개선이면 채택, 아니면 되돌림.

규칙
- 개선 판정: 결함 점수(defect)가 1e-6 넘게 줄어야 채택. 같거나 늘면 되돌린다(명세는 패치 전 그대로).
- 되돌린 주체(rule·llm)는 그 명세 상태에서 다시 쓰지 않는다(같은 입력에 같은 답을 내므로). 채택이 일어나면 초기화.
- 반복 상한(max_iter, 기본 5)에 닿거나 시도할 주체가 없으면 S24가 handoff(사람 이관)로 끝낸다.
- S22·S23가 채택되지 않으면 그 자리는 사람 확인 큐에 올라가고 루프는 handoff로 끝난다.
- 통과(pass)는 마지막 대조에서 모든 도면이 기준(투영 대조 IoU·중심·크기 허용치)을 만족할 때만.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

from eqtwin.geom.build import GeomError
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.base import SiteInput
from eqtwin.sites.io_models import S24Out
from eqtwin.spec.schema import EquipmentSpec

from .patch import PatchError, apply_patch, dump_ops, spec_hash
from .report import SheetSrc, VerifyRun, compact, verify_run
from .rules import s24_rule

LOOP_VERSION = "diag-loop-1.0"
KINDS = ("rule", "llm")


@dataclass
class Attempt:
    iteration: int
    s22_by: Optional[str]
    s23_by: Optional[str]
    causes: List[dict]
    patch: List[dict]
    spec_before: str
    defect_before: float
    defect_after: Optional[float]
    action: str                     # accepted | rolled_back | apply_error
    error: str = ""


@dataclass
class LoopResult:
    status: str                     # pass | handoff
    reason: str
    iterations: int
    spec: EquipmentSpec
    final: VerifyRun
    initial_defect: float
    history: List[dict] = field(default_factory=list)
    attempts: List[Attempt] = field(default_factory=list)
    queued: List[str] = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> dict:
        return {"version": LOOP_VERSION, "status": self.status, "reason": self.reason,
                "iterations": self.iterations, "initial_defect": self.initial_defect,
                "final_defect": self.final.defect, "ok": self.final.ok,
                "accepted": sum(a.action == "accepted" for a in self.attempts),
                "rolled_back": sum(a.action != "accepted" for a in self.attempts),
                "queued": self.queued, "history": self.history,
                "attempts": [a.__dict__ for a in self.attempts], "seconds": self.seconds}


def _hist(v: VerifyRun, it: int, note: str) -> dict:
    return {"iter": it, "defect": v.defect, "ok": v.ok, "note": note,
            "sheets_ok": sum(r.ok for r in v.results), "sheets": len(v.results)}


def run_loop(spec: EquipmentSpec, sheets: Sequence[SheetSrc], runner: SiteRunner, max_iter: int = 5,
             scope: str = "run:EQ", kinds: Sequence[str] = KINDS,
             verify: Callable[[EquipmentSpec], VerifyRun] = None) -> LoopResult:
    t0 = time.time()
    verify = verify or (lambda s: verify_run(s, sheets))
    cur = spec
    v = verify(cur)
    initial = v.defect
    hist = [_hist(v, 0, "start")]
    attempts: List[Attempt] = []
    queued: List[str] = []
    banned: set = set()
    avail = [k for k in kinds if k in runner.resolvers]
    it = 0
    status, reason = "handoff", ""
    saved = {s: runner.overrides.get(s) for s in ("S22", "S23", "S24")}
    runner.overrides["S24"] = ["rule"]
    try:
        while True:
            order = [k for k in avail if k not in banned]
            exhausted = not order
            inp24 = SiteInput(site_id="S24", scope_id=f"{scope}/iter:{it}", context={
                "metrics_history": hist, "iteration": it, "max_iter": max_iter, "exhausted": exhausted,
                "exhausted_reason": "규칙·LLM 수정안이 모두 되돌려짐" if exhausted else ""})
            if "rule" in runner.resolvers:
                d24 = runner.run(inp24)
                out24 = d24.output if d24.accepted else None
            else:                       # 규칙 resolver 없이 만든 runner에서도 종료 판정은 항상 규칙으로
                out24 = S24Out.model_validate(s24_rule(runner.reg.get("S24"), inp24).output)
            st = out24.status if out24 is not None else "handoff"
            if st != "continue":
                status = "pass" if st == "pass" else "handoff"
                reason = "; ".join(out24.reasons) if out24 is not None else "S24 미채택"
                break
            it += 1
            sc = f"{scope}/iter:{it}"
            for s in ("S22", "S23"):
                runner.overrides[s] = order + ["human"]
            spec_d = cur.model_dump(mode="json")
            d22 = runner.run(SiteInput(site_id="S22", scope_id=sc, context={
                "compare_report": compact(v.report), "spec": spec_d}))
            if not d22.accepted:
                queued.append(d22.queued_key)
                status, reason = "handoff", "S22 원인 진단을 사람 확인으로 넘김"
                break
            causes = [c.model_dump() for c in d22.output.causes]
            d23 = runner.run(SiteInput(site_id="S23", scope_id=sc, context={
                "causes": causes, "spec": spec_d, "compare_report": compact(v.report)}))
            if not d23.accepted:
                queued.append(d23.queued_key)
                status, reason = "handoff", "S23 수정안을 사람 확인으로 넘김"
                break
            by22, by23 = d22.call.resolver, d23.call.resolver
            ops = dump_ops(d23.output.patch)
            att = Attempt(it, by22, by23, causes, ops, spec_hash(cur), v.defect, None, "apply_error")
            try:
                new = apply_patch(cur, d23.output.patch)
                v2 = verify(new)
                att.defect_after = v2.defect
            except (PatchError, GeomError, KeyError, ValueError) as e:
                att.error = f"{type(e).__name__}: {e}"
                new, v2 = None, None
            if v2 is not None and v2.defect < v.defect - 1e-6:
                att.action = "accepted"
                cur, v = new, v2
                banned = set()
                hist.append(_hist(v, it, f"채택 ({by23})"))
            else:
                if v2 is not None:
                    att.action = "rolled_back"
                banned.add(by23)
                if by22 == by23:
                    banned.add(by22)
                hist.append(_hist(v, it, f"되돌림 ({by23})"))
            attempts.append(att)
    finally:
        for s, o in saved.items():
            if o is None:
                runner.overrides.pop(s, None)
            else:
                runner.overrides[s] = o
    return LoopResult(status, reason, it, cur, v, initial, hist, attempts, queued, round(time.time() - t0, 2))
