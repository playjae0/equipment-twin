"""기본 resolver 구현: fixture(정답 주입), rule(규칙 함수 묶음). llm resolver는 R6에서 추가한다."""
from __future__ import annotations

from typing import Callable, Dict, Optional, Tuple

from .base import Proposal, SiteDef, SiteInput


class FixtureResolver:
    """정답 레이블을 그대로 제안한다. 자리별 단독 채점 시 앞 자리를 고정하는 용도."""
    kind = "fixture"

    def __init__(self, labels: Dict[Tuple[str, str], dict]):
        self.labels = labels  # (site_id, scope_id) → 출력 dict

    def resolve(self, site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
        out = self.labels.get((site.id, inp.scope_id))
        if out is None:
            return None
        return Proposal(output=out, confidence=1.0, note="fixture")


RuleFn = Callable[[SiteDef, SiteInput], Optional[Proposal]]


class RuleResolver:
    """자리 id → 규칙 함수. 등록되지 않은 자리는 None을 반환해 다음 resolver로 넘긴다."""
    kind = "rule"

    def __init__(self, rules: Optional[Dict[str, RuleFn]] = None):
        self.rules: Dict[str, RuleFn] = dict(rules or {})

    def register(self, site_id: str, fn: RuleFn) -> None:
        self.rules[site_id] = fn

    def resolve(self, site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
        fn = self.rules.get(site.id)
        return fn(site, inp) if fn else None
