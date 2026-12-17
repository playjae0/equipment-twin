"""JSON 약속 규약(protocol-1.0)과 llm resolver.

요청: system(공통 규칙) + user(자리 프롬프트 파일 + 입력 JSON + 출력 JSON schema [+ 도면 그림]).
응답: 글 끝에 ```json 블록 1개, {"output": <출력 계약>, "confidence": 0~1, "evidence": [근거]}.
답할 근거가 없으면 output을 null로 둔다(답 보류 → 사람 확인 큐).
형식·계약·검증 실패 시 오류 내용을 붙여 최대 max_retries회 다시 묻는다.
"""
from __future__ import annotations

import dataclasses
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from ..config import ROOT
from ..sites.base import Proposal, SiteDef, SiteInput
from .base import LLMError, LLMRequest, Message, short

PROTOCOL_VERSION = "protocol-1.0"
PROMPTS_DIR = ROOT / "prompts"
SYSTEM_PROMPT = "_system_v1.md"
RETRY_PROMPT = "_retry_v1.md"


# ---- 입력 직렬화 ------------------------------------------------------------------------------
def ir_summary(ir) -> dict:
    layers = sorted({e.layer for e in ir.entities})
    return {"note": "도면 전체는 첨부 그림으로 제공", "entities": len(ir.entities), "dimensions": len(ir.dimensions),
            "texts": len(ir.texts), "tables": len(ir.tables), "leaders": len(ir.leaders), "layers": layers[:50],
            "extents": list(ir.sheet.extents) if ir.sheet.extents else None}


def _plain(o: Any, max_items: int) -> Any:
    if isinstance(o, BaseModel):
        o = o.model_dump(mode="json")
    elif dataclasses.is_dataclass(o) and not isinstance(o, type):
        o = dataclasses.asdict(o)
    if isinstance(o, dict):
        return {str(k): _plain(v, max_items) for k, v in o.items()}
    if isinstance(o, (list, tuple, set, frozenset)):
        seq = sorted(o, key=str) if isinstance(o, (set, frozenset)) else list(o)
        out = [_plain(v, max_items) for v in seq[:max_items]]
        if len(seq) > max_items:
            out.append(f"…(총 {len(seq)}개 중 {max_items}개만 표시)")
        return out
    if isinstance(o, float):
        return round(o, 3)
    if o is None or isinstance(o, (str, int, bool)):
        return o
    return str(o)


def serialize_context(ctx: Dict[str, Any], max_chars: int = 60000) -> str:
    """판단 자리 입력을 LLM에 보낼 JSON 글자로. DrawingIR은 요약으로 바꾸고(그림은 따로 첨부), 긴 목록은 자른다."""
    hide = set(ctx.get("llm_hide") or ()) | {"llm_hide"}
    base = {k: (ir_summary(v) if k == "ir" else v) for k, v in ctx.items() if k not in hide}
    for n in (200, 80, 30, 10):
        text = json.dumps(_plain(base, n), ensure_ascii=False, separators=(",", ":"))
        if len(text) <= max_chars:
            return text
    return text[:max_chars] + "…(잘림)"


class SheetImages:
    """context의 DrawingIR을 PNG로 그려 첨부한다. 같은 도면은 한 번만 그린다."""

    def __init__(self, px: int = 1600, sites: Optional[List[str]] = None):
        self.px = px
        self.sites = set(sites) if sites else None
        self._cache: Dict[int, Tuple[Any, bytes]] = {}

    def __call__(self, site_id: str, ctx: Dict[str, Any]) -> List[bytes]:
        ir = ctx.get("ir")
        if ir is None or (self.sites is not None and site_id not in self.sites):
            return []
        k = id(ir)
        if k not in self._cache or self._cache[k][0] is not ir:
            from ..io.render import render_ir
            with tempfile.TemporaryDirectory() as d:
                p = render_ir(ir, Path(d) / "sheet.png", px=self.px)
                self._cache[k] = (ir, Path(p).read_bytes())
            if len(self._cache) > 16:
                self._cache.pop(next(iter(self._cache)))
        return [self._cache[k][1]]


# ---- 응답 해석 --------------------------------------------------------------------------------
_FENCE = re.compile(r"```(?:json|JSON)?\s*\n(.*?)```", re.S)


def _last_object(text: str) -> Optional[str]:
    """글 안 마지막 최상위 {...} 덩어리(문자열 안 괄호는 무시)."""
    end = text.rfind("}")
    while end >= 0:
        depth, i, in_str, esc = 0, end, False, False
        while i >= 0:
            c = text[i]
            if in_str:
                if c == '"' and not (i > 0 and text[i - 1] == "\\"):
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "}":
                depth += 1
            elif c == "{":
                depth -= 1
                if depth == 0:
                    return text[i:end + 1]
            i -= 1
        end = text.rfind("}", 0, end)
    return None


def extract_json(text: str) -> Tuple[Optional[Any], Optional[str]]:
    """응답 글에서 JSON 하나를 꺼낸다. ```json 블록이 있으면 마지막 블록, 없으면 마지막 {...}."""
    blocks = _FENCE.findall(text or "")
    cand = blocks[-1] if blocks else _last_object(text or "")
    if cand is None:
        return None, "응답에 JSON 블록이 없음"
    try:
        return json.loads(cand), None
    except json.JSONDecodeError as e:
        return None, f"JSON 해석 실패: {e.msg} (줄 {e.lineno}, 칸 {e.colno})"


def parse_envelope(obj: Any) -> Tuple[Optional[dict], float, List[str], Optional[str], bool]:
    """(output, confidence, evidence, 오류, 답 보류 여부)."""
    if not isinstance(obj, dict):
        return None, 0.0, [], "최상위가 JSON 객체가 아님", False
    if "output" not in obj:
        return None, 0.0, [], '"output" 키가 없음 ({"output": ..., "confidence": ..., "evidence": [...]} 형식)', False
    ev = obj.get("evidence") or []
    ev = [str(x) for x in ev] if isinstance(ev, list) else [str(ev)]
    try:
        conf = max(0.0, min(1.0, float(obj.get("confidence", 0.5))))
    except (TypeError, ValueError):
        return None, 0.0, ev, '"confidence"가 0~1 숫자가 아님', False
    out = obj["output"]
    if out is None:
        return None, conf, ev, None, True
    if not isinstance(out, dict):
        return None, conf, ev, '"output"이 JSON 객체가 아님', False
    return out, conf, ev, None, False


# ---- llm resolver ---------------------------------------------------------------------------
def load_prompt(name: str, prompts_dir: Path = PROMPTS_DIR) -> str:
    return (Path(prompts_dir) / name).read_text(encoding="utf-8")


def render_prompt(tpl: str, values: Dict[str, str]) -> str:
    for k, v in values.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    return tpl


class LLMResolver:
    """판단 자리 하나를 LLM에 묻는다. 출력 계약·자리 검증 함수까지 통과해야 제안으로 돌려준다.

    trace: 호출마다 {site, scope, attempts, outcome, kinds, errors}. outcome = ok | abstain | format_fail |
    contract_fail | client_error. 채택 여부(신뢰도 임계값)는 SiteRunner가 정한다.
    """
    kind = "llm"

    def __init__(self, client, registry, prompts_dir: Path = PROMPTS_DIR, max_retries: int = 2,
                 images=None, context_max_chars: int = 60000):
        self.client = client
        self.reg = registry
        self.dir = Path(prompts_dir)
        self.max_retries = max_retries
        self.images = images
        self.max_chars = context_max_chars
        self.system = load_prompt(SYSTEM_PROMPT, self.dir)
        self.retry_tpl = load_prompt(RETRY_PROMPT, self.dir)
        self.trace: List[dict] = []

    def _check(self, site: SiteDef, inp: SiteInput, out: dict) -> List[str]:
        model = self.reg.output_model(site.id)
        post = self.reg.postprocess(site.id)
        if post is not None:
            try:
                out = post(site, inp, dict(out))
            except ValueError as e:
                return [f"후처리 실패: {e}"]
        try:
            parsed = model.model_validate(out)
        except ValidationError as e:
            return [f"출력 계약 위반: {'.'.join(map(str, err['loc']))} {err['msg']}" for err in e.errors()][:10]
        fn = self.reg.validator(site.id)
        return [f"검증 실패: {x}" for x in fn(site, inp, parsed)] if fn else []

    def build(self, site: SiteDef, inp: SiteInput) -> List[Message]:
        model = self.reg.output_model(site.id)
        values = {"site_id": site.id, "site_name": site.name, "description": site.description,
                  "scope_id": inp.scope_id, "threshold": f"{site.accept_threshold:.2f}",
                  "context": serialize_context(inp.context, self.max_chars),
                  "schema": json.dumps(model.model_json_schema(), ensure_ascii=False, separators=(",", ":"))}
        user = render_prompt(load_prompt(site.prompt, self.dir), values)
        imgs = self.images(site.id, inp.context) if self.images else []
        return [Message("system", render_prompt(self.system, values)), Message("user", user, imgs)]

    def resolve(self, site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
        if not site.prompt or self.client is None:
            return None
        msgs = self.build(site, inp)
        tr = {"site": site.id, "scope": inp.scope_id, "attempts": 0, "outcome": None, "kinds": [], "errors": []}
        self.trace.append(tr)
        last_out: Optional[dict] = None
        last_ev: List[str] = []
        for attempt in range(self.max_retries + 1):
            tr["attempts"] = attempt + 1
            req = LLMRequest(list(msgs), meta={"site_id": site.id, "scope_id": inp.scope_id, "attempt": attempt})
            try:
                res = self.client.complete(req)
            except LLMError as e:
                tr["outcome"] = "client_error"
                tr["errors"].append(short(str(e), 200))
                return Proposal(output={}, confidence=0.0, evidence=[f"LLM 호출 실패: {short(str(e), 200)}"],
                                note="llm client_error")
            if "mock_kind" in res.usage:
                tr["kinds"].append(res.usage["mock_kind"])
            obj, err = extract_json(res.text)
            out = conf = None
            ev: List[str] = []
            abstain = False
            if err is None:
                out, conf, ev, err, abstain = parse_envelope(obj)
            if abstain:
                tr["outcome"] = "abstain"
                return None
            if err is None:
                errs = self._check(site, inp, out)
                if not errs:
                    tr["outcome"] = "ok"
                    return Proposal(output=out, confidence=conf, evidence=ev,
                                    note=f"llm attempts={attempt + 1}")
                err = "; ".join(errs)
                last_out, last_ev = out, ev
                stage = "contract_fail"
            else:
                stage = "format_fail"
            tr["outcome"] = stage
            tr["errors"].append(short(err, 300))
            msgs = msgs + [Message("assistant", res.text),
                           Message("user", render_prompt(self.retry_tpl, {"error": err}))]
        return Proposal(output=last_out or {}, confidence=0.0, evidence=last_ev + [f"재요청 {self.max_retries}회 후에도 실패"],
                        note=f"llm {tr['outcome']}")
