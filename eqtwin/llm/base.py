"""LLM 호출 데이터 계약(llm-1.0). 클라이언트는 메시지 목록을 받아 글자 응답 하나를 돌려준다.

tool calling·function calling은 쓰지 않는다(사내 API 미확인). 구조화된 답은 응답 글자 안의 JSON·코드 블록으로 받는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

LLM_VERSION = "llm-1.0"


class LLMError(RuntimeError):
    """연결·인증·시간 초과·응답 구조 오류. 형식 오류(JSON 약속 위반)는 오류가 아니라 응답으로 돌려준다."""


@dataclass
class Message:
    role: str                 # system | user | assistant
    text: str
    images: List[bytes] = field(default_factory=list)   # PNG 바이트 (user 메시지만)


@dataclass
class LLMRequest:
    messages: List[Message]
    meta: Dict[str, Any] = field(default_factory=dict)  # site_id, scope_id, attempt — 실제 API로는 보내지 않음

    def key(self) -> str:
        """같은 요청이면 같은 키. 기록·재생(replay)의 열쇠. 이미지는 해시로 넣는다."""
        h = hashlib.sha256()
        h.update(json.dumps({k: self.meta.get(k) for k in ("site_id", "scope_id", "attempt")},
                            ensure_ascii=False, sort_keys=True).encode("utf-8"))
        for m in self.messages:
            h.update(m.role.encode("utf-8") + b"\x00" + m.text.encode("utf-8") + b"\x00")
            for im in m.images:
                h.update(hashlib.sha256(im).digest())
        return h.hexdigest()[:32]

    def text_chars(self) -> int:
        return sum(len(m.text) for m in self.messages)

    def n_images(self) -> int:
        return sum(len(m.images) for m in self.messages)


@dataclass
class LLMResponse:
    text: str
    seconds: float = 0.0
    usage: Dict[str, Any] = field(default_factory=dict)
    model: str = ""
    finish: str = ""         # 서버가 알려 준 끝난 까닭(length = 답이 잘림). 모르면 빈 글자


class LLMClient(Protocol):
    name: str

    def complete(self, req: LLMRequest) -> LLMResponse: ...


def openai_messages(messages: List[Message]) -> List[dict]:
    """OpenAI chat.completions 형식. 이미지가 있으면 content를 text·image_url 조각 목록으로 만든다."""
    out = []
    for m in messages:
        if m.images:
            parts: List[dict] = [{"type": "text", "text": m.text}]
            for im in m.images:
                parts.append({"type": "image_url",
                              "image_url": {"url": "data:image/png;base64," + base64.b64encode(im).decode("ascii")}})
            out.append({"role": m.role, "content": parts})
        else:
            out.append({"role": m.role, "content": m.text})
    return out


def dig(obj: Any, path: str) -> Any:
    """'choices.0.message.content' 같은 점 경로로 값을 꺼낸다."""
    cur = obj
    for p in [x for x in path.split(".") if x]:
        if isinstance(cur, list):
            cur = cur[int(p)]
        elif isinstance(cur, dict):
            cur = cur[p]
        else:
            raise KeyError(path)
    return cur


def fill_template(obj: Any, values: Dict[str, Any]) -> Any:
    """body_template 안의 문자열 "{{name}}"을 values[name]으로 바꾼다(문자열 전체가 자리표시면 값 자체로)."""
    if isinstance(obj, dict):
        return {k: fill_template(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill_template(v, values) for v in obj]
    if isinstance(obj, str):
        for k, v in values.items():
            tok = "{{" + k + "}}"
            if obj == tok:
                return v
            if tok in obj:
                obj = obj.replace(tok, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        return obj
    return obj


def headers_with_key(headers: Dict[str, str], key: Optional[str]) -> Dict[str, str]:
    return {k: (v.replace("{{api_key}}", key or "") if isinstance(v, str) else v) for k, v in headers.items()}


def short(text: Optional[str], n: int = 300) -> str:
    t = text or ""
    return t if len(t) <= n else t[:n] + f"…(+{len(t) - n})"
