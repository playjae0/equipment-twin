"""판단 자리 공통 정의: 자리 정의, 입력, 제안, 호출 기록, resolver 인터페이스."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Literal, Optional, Protocol

from pydantic import BaseModel, Field

ResolverKind = Literal["rule", "llm", "human", "fixture"]
Group = Literal["A", "B", "C", "D", "E", "F"]
Scope = Literal["equipment", "sheet", "view", "unit", "unit_pair", "run"]


class SiteDef(BaseModel):
    id: str                      # "S07"
    number: int                  # 7
    slug: str                    # "unit_boundary"
    name: str                    # 한국어 이름
    group: Group
    scope: Scope
    requires: List[str]          # SiteInput.context에 반드시 있어야 하는 키
    output: str                  # io_models 클래스 이름
    resolvers: List[ResolverKind]
    accept_threshold: float = Field(0.8, ge=0.0, le=1.0)
    validator: Optional[str] = None  # "모듈:함수" 형식, (SiteDef, SiteInput, output) -> list[str] 오류 목록
    scorer: Optional[str] = None     # "모듈:함수" 형식, (output, truth) -> float 0~1
    prompt: Optional[str] = None     # prompts/ 아래 파일 이름
    postprocess: Optional[str] = None  # "모듈:함수", (SiteDef, SiteInput, 출력 dict) -> 출력 dict. 계약 검사 전에 적용(R15)
    human_required: bool = False     # true면 자동 채택 후에도 사람 확인 표시
    aliases: List[str] = Field(default_factory=list)
    stage: Literal["v0", "later"] = "v0"
    description: str = ""


class SiteInput(BaseModel):
    site_id: str
    scope_id: str                # 예: "sheet:M1_ga/view:V1/unit:U03"
    context: Dict[str, Any] = Field(default_factory=dict)


class Proposal(BaseModel):
    output: Dict[str, Any]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: List[str] = Field(default_factory=list)
    note: str = ""


class SiteCall(BaseModel):
    call_id: str
    site_id: str
    scope_id: str
    resolver: ResolverKind
    output: Optional[Dict[str, Any]] = None
    confidence: Optional[float] = None
    evidence: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    accepted: bool = False
    needs_human_check: bool = False
    ts: float = Field(default_factory=time.time)
    note: str = ""


class Resolver(Protocol):
    kind: ResolverKind

    def resolve(self, site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
        """제안을 반환한다. 이 resolver가 답할 수 없으면 None."""
        ...
