"""판단 자리 실행 정책.

resolver를 정의된 순서로 시도하고, 출력 계약(pydantic)·자리 검증 함수·임계값을 모두 통과한
첫 제안을 채택한다. 어느 것도 채택되지 않으면 human 큐에 올린다. 모든 시도는 SiteCall로 기록된다.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from pydantic import ValidationError

from .base import Proposal, ResolverKind, SiteCall, SiteDef, SiteInput
from .registry import SiteRegistry


class CallLog:
    def __init__(self, path: Optional[Path] = None):
        self.path = path
        self.calls: List[SiteCall] = []
        self._seq = itertools.count(1)

    def new_id(self, site_id: str) -> str:
        return f"{site_id}#{next(self._seq):05d}"

    def add(self, call: SiteCall) -> None:
        self.calls.append(call)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(call.model_dump_json() + "\n")


class HumanQueue:
    """작업대 화면에서 사람이 채울 항목. R8에서 화면과 연결한다."""

    def __init__(self):
        self.items: Dict[str, SiteInput] = {}
        self.answers: Dict[str, Dict] = {}

    def push(self, inp: SiteInput) -> str:
        key = f"{inp.site_id}|{inp.scope_id}"
        self.items[key] = inp
        return key

    def answer(self, key: str, output: Dict) -> None:
        self.answers[key] = output


class Decision:
    def __init__(self, accepted: bool, output, call: Optional[SiteCall], queued_key: Optional[str] = None):
        self.accepted = accepted
        self.output = output          # 출력 모델 인스턴스 또는 None
        self.call = call
        self.queued_key = queued_key


class SiteRunner:
    def __init__(self, registry: SiteRegistry, resolvers: Dict[ResolverKind, object],
                 log: Optional[CallLog] = None, human_queue: Optional[HumanQueue] = None,
                 overrides: Optional[Dict[str, Sequence[ResolverKind]]] = None):
        self.reg = registry
        self.resolvers = resolvers
        self.log = log or CallLog()
        self.queue = human_queue or HumanQueue()
        self.overrides = dict(overrides or {})

    def order(self, site: SiteDef) -> Sequence[ResolverKind]:
        return self.overrides.get(site.id, site.resolvers)

    def check(self, site: SiteDef, inp: SiteInput, prop: Proposal):
        """출력 계약과 자리 검증 함수를 적용한다. (모델 인스턴스 또는 None, 오류 목록)"""
        model = self.reg.output_model(site.id)
        post = self.reg.postprocess(site.id)
        if post is not None:
            try:
                prop.output = post(site, inp, dict(prop.output))
            except ValueError as e:
                return None, [f"postprocess: {e}"]
        try:
            out = model.model_validate(prop.output)
        except ValidationError as e:
            return None, [f"schema: {err['loc']} {err['msg']}" for err in e.errors()]
        fn = self.reg.validator(site.id)
        errs = list(fn(site, inp, out)) if fn else []
        return (out if not errs else None), errs

    def run(self, inp: SiteInput) -> Decision:
        site = self.reg.get(inp.site_id)
        missing = [k for k in site.requires if k not in inp.context]
        if missing:
            raise KeyError(f"{site.id} 입력 누락: {missing}")
        last_call = None
        for kind in self.order(site):
            if kind == "human":
                key = f"{inp.site_id}|{inp.scope_id}"
                if key in self.queue.answers:
                    prop = Proposal(output=self.queue.answers[key], confidence=1.0, note="human")
                else:
                    qkey = self.queue.push(inp)
                    call = SiteCall(call_id=self.log.new_id(site.id), site_id=site.id, scope_id=inp.scope_id,
                                    resolver="human", note="queued")
                    self.log.add(call)
                    return Decision(False, None, call, queued_key=qkey)
            else:
                res = self.resolvers.get(kind)
                if res is None:
                    continue
                prop = res.resolve(site, inp)
                if prop is None:
                    continue
            out, errs = self.check(site, inp, prop)
            threshold = 0.0 if kind in ("human", "fixture") else site.accept_threshold
            accepted = out is not None and prop.confidence >= threshold
            call = SiteCall(call_id=self.log.new_id(site.id), site_id=site.id, scope_id=inp.scope_id,
                            resolver=kind, output=prop.output, confidence=prop.confidence,
                            evidence=prop.evidence, errors=errs, accepted=accepted,
                            needs_human_check=accepted and site.human_required and kind != "human",
                            note=prop.note)
            self.log.add(call)
            last_call = call
            if accepted:
                return Decision(True, out, call)
        qkey = self.queue.push(inp)
        return Decision(False, None, last_call, queued_key=qkey)


def dump_calls(calls: List[SiteCall]) -> str:
    return "\n".join(json.dumps(c.model_dump(), ensure_ascii=False) for c in calls)
