"""응답 글자에서 JSON 하나·파이썬 코드 블록 하나를 꺼낸다."""
from __future__ import annotations

import json
import re
from typing import Any, List, Optional, Tuple

_FENCE = re.compile(r"```(?:json)?\s*\n(.*?)```", re.S)


def fenced_blocks(text: str) -> List[Tuple[str, str]]:
    """``` 울타리 블록을 차례로 (언어, 본문). 줄 맨 앞의 ```로 열고 닫는다(블록 여러 개가 이어져도 섞이지 않음)."""
    out, lang, buf = [], None, []
    for line in (text or "").splitlines():
        st = line.strip()
        if lang is None:
            if st.startswith("```"):
                lang = st[3:].strip().lower()
                buf = []
        elif st.startswith("```"):
            out.append((lang, "\n".join(buf) + "\n"))
            lang = None
        else:
            buf.append(line)
    return out


def _last_object(text: str) -> Optional[str]:
    end = text.rfind("}")
    while end >= 0:
        depth = 0
        for i in range(end, -1, -1):
            ch = text[i]
            if ch == "}":
                depth += 1
            elif ch == "{":
                depth -= 1
                if depth == 0:
                    return text[i:end + 1]
        end = text.rfind("}", 0, end)
    return None


def extract_json(text: str) -> Tuple[Optional[Any], Optional[str]]:
    """```json 블록이 있으면 마지막 블록, 없으면 마지막 {...}."""
    blocks = [b for b in _FENCE.findall(text or "") if b.strip().startswith(("{", "["))]
    cand = blocks[-1] if blocks else _last_object(text or "")
    if cand is None:
        return None, "응답에 JSON이 없음"
    try:
        return json.loads(cand), None
    except json.JSONDecodeError as e:
        return None, f"JSON 해석 실패: {e.msg} (줄 {e.lineno}, 칸 {e.colno})"


def extract_code(text: str) -> Tuple[Optional[str], Optional[str]]:
    """```python 블록 중 def build가 있는 마지막 블록. 블록이 없고 글 전체에 def build가 있으면 글 전체."""
    blocks = [b for lang, b in fenced_blocks(text) if lang in ("", "python", "py") and "def build" in b]
    if blocks:
        return blocks[-1], None
    if "def build" in (text or "") and "```" not in text:
        return text, None
    return None, "응답에 def build(dwg)가 든 코드 블록이 없음"
