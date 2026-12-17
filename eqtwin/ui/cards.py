"""제안 카드 문장(R12). 사람 확인 큐의 잠정 답(LLM·규칙 제안)을 한두 줄로 읽히게 바꾼다.

화면은 이 문장과 [제안대로 저장]·[답 직접 쓰기]·[나중에 하기]를 보여 준다. JSON 편집은 [답 직접 쓰기]를 눌렀을 때만 연다.
"""
from __future__ import annotations

import json
from typing import Any, Optional

MAX_CHARS = 220

KIND_KO = {"front": "정면", "top": "평면", "side_left": "왼쪽 측면", "side_right": "오른쪽 측면", "rear": "배면",
           "bottom": "저면", "detail": "상세", "section": "단면", "iso": "등각", "unknown": "모름"}
VERDICT_KO = {"auto": "자동 가능", "needs_region": "영역 지정 필요", "hard": "3D화 어려움"}


def _clip(s: str) -> str:
    return s if len(s) <= MAX_CHARS else s[:MAX_CHARS - 1] + "…"


def _scalar(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, (list, tuple)) and all(isinstance(x, (int, float)) for x in v) and len(v) <= 4:
        return "(" + ", ".join(f"{x:g}" for x in v) + ")"
    if isinstance(v, (dict, list)):
        return f"{len(v)}개"
    return str(v)


def summarize(site: str, out: Optional[dict]) -> str:
    """잠정 답 → 한국어 한두 줄. 답이 없으면 빈 문자열."""
    if not out:
        return ""
    try:
        if site == "S02":
            vs = out.get("views") or []
            return _clip(f"뷰 {len(vs)}개: " + ", ".join(f"{v.get('view_id')} {KIND_KO.get(v.get('kind'), v.get('kind'))}"
                                                     for v in vs))
        if site == "S07":
            us = out.get("units") or []
            parts = [f"{u['unit_key'].split('@')[0]}({sum(len(x) for x in (u.get('view_entities') or {}).values())}개 요소)"
                     for u in us]
            un = len(out.get("unassigned") or [])
            return _clip(f"유닛 {len(us)}개: " + ", ".join(parts) + (f" · 어디에도 안 든 요소 {un}개" if un else ""))
        if site == "S26":
            v = VERDICT_KO.get(out.get("verdict"), out.get("verdict"))
            rs = "; ".join(out.get("reasons") or [])
            return _clip(f"{v}" + (f" — {rs}" if rs else "") + (f" · 범위 {len(out.get('regions') or [])}개"
                                                                if out.get("regions") else ""))
        if site == "S08":
            return _clip(f"이름 '{out.get('name')}', 기능 {out.get('function_class')}")
        if site == "S20":
            ax = out.get("axis")
            return _clip(f"관절 {out.get('type')}" + (f", 축 {_scalar(ax)}" if ax else ""))
        if site == "S21":
            return _clip(f"행정 {_scalar(out.get('range'))}, 원점 {_scalar(out.get('home'))}")
        parts = [f"{k} {_scalar(v)}" for k, v in out.items() if v not in (None, "", [], {})]
        return _clip(", ".join(parts) if parts else json.dumps(out, ensure_ascii=False)[:MAX_CHARS])
    except Exception:  # noqa: BLE001  문장 만들기 실패가 화면을 막지 않게
        return _clip(json.dumps(out, ensure_ascii=False, default=str))
