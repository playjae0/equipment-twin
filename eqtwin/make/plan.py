"""부품 목록 단계(명세 5.2). 모델의 답은 고치지 않고, 형식이 어긋난 곳만 찾아 알린다."""
from __future__ import annotations

import re
from typing import Callable, List, Optional, Tuple

from ..llm.answers import extract_json
from . import measure, prompt
from .ask import ask
from .facts import Sources

CONF = ("높음", "보통", "낮음")
MAX_ASK = 3


def problems(plan) -> List[str]:
    """어긋난 곳의 목록. 빈 목록이면 약속한 형식이다."""
    if not isinstance(plan, dict) or not isinstance(plan.get("parts"), list) or not plan["parts"]:
        return ["parts 목록이 없음"]
    out, rows = [], plan["parts"]
    if not plan.get("machine"):
        out.append("machine이 비어 있음")
    if not all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in rows):
        return out + ["id가 없는 부품이 있음"]
    ids = [p["id"] for p in rows]
    out += [f"id 중복: {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for p in rows:
        i = p["id"]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", i):
            out.append(f"{i}: id는 영문·숫자·_만 씀")
        q = p.get("qty")
        if q is not None and (isinstance(q, bool) or not isinstance(q, int) or q < 1):
            out.append(f"{i}: 수량이 1 이상의 정수나 null이 아님")
        if not isinstance(p.get("seen"), bool):
            out.append(f"{i}: seen이 true·false가 아님")
        if p.get("conf") not in CONF:
            out.append(f"{i}: conf가 높음·보통·낮음이 아님")
        if not p.get("why"):
            out.append(f"{i}: 근거(why)가 없음")
        a = p.get("ask")
        if a and not (isinstance(a, dict) and a.get("q") and isinstance(a.get("a"), list)):
            out.append(f"{i}: ask가 물음(q)과 고를 답(a)으로 나뉘지 않음")
    out += [f"{i}: links의 {t}가 목록에 없음" for i, t in unknown_links(plan)]
    n = sum(1 for p in rows if p.get("ask"))
    if n > MAX_ASK:
        out.append(f"물음이 {n}개(최대 {MAX_ASK}개)")
    return out


def unknown_links(plan: dict) -> List[Tuple[str, str]]:
    ids = {p["id"] for p in plan["parts"]}
    return [(p["id"], t) for p in plan["parts"] for t in map(str, p.get("links") or []) if t not in ids]


def make_plan(caller, src: Sources, pairs: bool = True, retry: int = 1, measuring: bool = False,
              tell: Callable[[str], None] = lambda t: None) -> Tuple[Optional[dict], List[str]]:
    """부품 목록과 남은 문제. JSON을 못 읽거나 links의 부품이 목록에 없으면 retry번까지 다시 받는다.
    measuring: 그림이 있으면 먼저 비율과 개수를 재고(모델 1번) 목록의 measured에 남긴다. 코드를 쓸 때도 쓴다."""
    seen, record = "", None
    if measuring and src.images:
        tell("사진에서 크기와 개수를 재는 중")
        seen, record = measure.run(lambda *a: ask(caller, "measure", *a, more=1), src)
        tell("부품 목록을 만드는 중")
    system, user = prompt.plan_prompt(src.text + seen, pairs, bool(record))
    extra = ""
    for k in range(retry + 1):
        answer = ask(caller, "plan", system, user + extra, src.images, format_retry=k, more=4 if retry else 0)
        plan, err = extract_json(answer)
        bad = [err] if err else problems(plan)
        if err or bad == ["parts 목록이 없음"] or "id가 없는 부품이 있음" in bad:
            plan, extra = None, f"\n\n[앞 답의 문제]\n{'; '.join(bad)}\nJSON만 다시 답한다."
        elif unknown_links(plan):
            names = sorted({t for _, t in unknown_links(plan)})
            extra = (f"\n\n[네가 앞에 쓴 목록]\n{answer}\n\n[앞 답의 문제]\nlinks에 쓴 {', '.join(names)}가 목록에 없다. "
                     "필요한 부품이면 목록에 더하고, 아니면 links를 고쳐 JSON 전체를 다시 답한다.")
        else:
            break
    if isinstance(plan, dict) and record:
        plan |= {"measured": seen.strip(), "measured_by": record}
    return plan, bad


def table(plan: dict) -> str:
    """목록을 표(마크다운)로."""
    def cell(v) -> str:
        return str(v).replace("|", "/").replace("\n", " ")

    def motion(m) -> str:
        if not isinstance(m, dict):
            return cell(m or "")
        return cell(", ".join(f"{k} {m[k]}" for k in ("type", "axis", "through", "driver", "by") if m.get(k)))

    def asked(a) -> str:
        if not isinstance(a, dict):
            return cell(a or "")
        return cell(f"{a.get('q', '')} ({' / '.join(map(str, a.get('a') or []))})")
    out = ["| ID | 이름 | 수량 | 구분 | 확신 | 근거 | 움직임 | 물음 |", "|---|---|---|---|---|---|---|---|"]
    for p in plan["parts"]:
        qty = "모름" if p.get("qty") is None else p["qty"]
        name = f"{p.get('name', '')}{' [묶음]' if p.get('group') else ''}"
        out.append(f"| {cell(p['id'])} | {cell(name)} | {qty} | {'보임' if p.get('seen') else '추론'} | "
                   f"{cell(p.get('conf', ''))} | {cell(p.get('why', ''))} | {motion(p.get('motion'))} | {asked(p.get('ask'))} |")
    return "\n".join(out)
