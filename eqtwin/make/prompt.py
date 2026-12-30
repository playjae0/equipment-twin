"""지시문(prompt.md)을 읽고 빈칸을 채운다."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
LEAD = "너는 자동화 설비를 설계하는 기계 엔지니어다."


def sections() -> dict:
    parts = re.split(r"(?m)^=== (\w+)\n", (HERE / "prompt.md").read_text(encoding="utf-8").replace("\r\n", "\n"))
    return {parts[i]: parts[i + 1].strip("\n") for i in range(1, len(parts), 2)}


def materials() -> dict:
    return json.loads((HERE / "materials.json").read_text(encoding="utf-8"))


def _pick(text: str, measured: bool) -> str:
    """사진을 재었는지에 따라 쓸 줄만 남긴다. 재지 않았으면 기본 지시문 그대로다."""
    use, drop = ("@측정 ", "@기본 ") if measured else ("@기본 ", "@측정 ")
    return "\n".join(l.removeprefix(use) for l in text.split("\n") if not l.startswith(drop))


def _fill(text: str, /, **values: str) -> str:
    out = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], text)
    return out.strip()


def plan_prompt(sources: str, pairs: bool = True, measured: bool = False) -> Tuple[str, str]:
    """(system, user). 명세 5.9의 1번. pairs면 5.2의 짝 표를 넣는다."""
    s = sections()
    text = _fill(_pick(s["plan"], measured), sources=sources, pairs=(s["pairs"] + "\n\n") if pairs else "")
    assert text.startswith(LEAD)
    return LEAD, text[len(LEAD):].strip()


def measure_prompt(sources: str, sizes: List[Tuple[int, int]]) -> Tuple[str, str]:
    """(system, user). 그림에서 모서리와 점의 자리를 찍게 한다."""
    return LEAD, _fill(sections()["measure"], sources=sources, count=str(len(sizes)),
                       sizes=", ".join(f"{i}번 {w}×{h}" for i, (w, h) in enumerate(sizes, 1)))


def code_prompt(sources: str, plan: dict) -> Tuple[str, str]:
    """(system, user). 명세 5.9의 2번."""
    mats = ", ".join(f"{k}({v['name']})" for k, v in materials().items())
    seen = plan.get("measured") or ""                   # 그림에서 잰 것은 자료와 함께 준다
    text = _pick(sections()["code"], bool(plan.get("measured_by")))
    plan = {k: v for k, v in plan.items() if k not in ("measured", "measured_by", "guess")}
    return LEAD, _fill(text, plan=json.dumps(plan, ensure_ascii=False, indent=1), sources=sources + (f"\n{seen}" if seen else ""),
                       materials=mats)


def exec_fix_prompt(sources: str, plan: dict, code: str, error: str) -> Tuple[str, str]:
    system, user = code_prompt(sources, plan)
    return system, (f"{user}\n\n[네가 쓴 코드]\n```python\n{code}\n```\n\n[실행 오류]\n{error}\n\n"
                    "원인을 고친 코드 전체를 다시 준다.")


def look_fix_prompt(sources: str, plan: dict, code: str, report: str, names: List[str]) -> Tuple[str, str]:
    system, user = code_prompt(sources, plan)
    return system, (f"{user}\n\n[네가 쓴 코드]\n```python\n{code}\n```\n\n[실행 결과]\n{report}\n\n"
                    f"첨부 그림의 뒤쪽 {len(names)}장({', '.join(names)})은 실행한 3D다. 자료와 비교해 빠진 부품, 위치·크기가 다른 부품, "
                    "떠 있거나 파고든 부품, 단순해 보이는 부품을 고친 코드 전체를 다시 준다.")


def part_fix_prompt(text: str, sources: str, names: List[str], functions: str, helpers: str, target: List[dict],
                    picked: List[str], around: List[dict], plan: List[dict]) -> Tuple[str, str]:
    """(system, user). 사람이 말한 부품이 든 함수만 다시 받는다(명세 5.4)."""
    row = lambda rows: "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) or "없음"      # noqa: E731
    mats = ", ".join(f"{k}({v['name']})" for k, v in materials().items())
    return LEAD, _fill(_pick(sections()["part_fix"], "color=" in functions), text=text, sources=sources, functions=functions, helpers=helpers,
                       target=row(target), picked=", ".join(picked), around=row(around), plan=row(plan), materials=mats,
                       pictures=f"첨부 그림의 뒤쪽 {len(names)}장은 지금 3D다: 전체, 고칠 부품을 가까이서 본 두 방향" if names else "지금 3D의 그림은 없다")


def talk_prompt(machine: str, parts: List[dict], picked: List[str], text: str, said: List[dict], sources: str,
                n_pics: int, dims: List[dict] = ()) -> Tuple[str, str]:
    """(system, user). 사람의 말이 물음인지 고치라는 것인지 알아듣는다(명세 6.1)."""
    return LEAD, _fill(sections()["talk"], machine=machine or "모름", picked=", ".join(picked) or "없음", text=text, sources=sources,
                       dims="\n".join(json.dumps({k: d[k] for k in ("name", "label", "unit", "value")}, ensure_ascii=False) for d in dims) or "없음",
                       parts="\n".join(json.dumps(r, ensure_ascii=False) for r in parts),
                       said="\n".join(f"{'사용자' if m.get('who') == 'me' else '너'}: {m.get('t')}" for m in said) or "없음",
                       pictures=f"첨부 그림의 뒤쪽 {n_pics}장은 지금 3D다" if n_pics else "지금 3D의 그림은 없다")


def name_dims_prompt(code: str) -> Tuple[str, str]:
    """(system, user). 모양은 그대로 두고 주된 치수에 이름을 붙인다."""
    return LEAD, _fill(sections()["name_dims"], code=code)
