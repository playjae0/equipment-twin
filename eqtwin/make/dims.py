"""설비 코드 맨 위의 이름 붙은 숫자(주된 치수)를 읽고 바꾼다. 숫자만 바꾸므로 모델을 부르지 않는다.

형식: 이름 = 숫자  # 한글 이름 (mm)      단위가 "개"이면 정수만 받는다.
"""
from __future__ import annotations

import ast
import io
import re
import tokenize
from typing import Dict, List, Optional, Set

MOST = 40


def _number(v: ast.AST) -> Optional[float]:
    sign = 1
    if isinstance(v, ast.UnaryOp) and isinstance(v.op, ast.USub):
        sign, v = -1, v.operand
    ok = isinstance(v, ast.Constant) and type(v.value) in (int, float)
    return sign * v.value if ok else None


def _names(node: ast.AST) -> Set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _rows(code: str) -> Dict[str, ast.Assign]:
    out: Dict[str, ast.Assign] = {}
    twice = set()
    for n in ast.parse(code).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            i = n.targets[0].id
            twice |= {i} & set(out)
            out[i] = n
    return {i: n for i, n in out.items() if i not in twice and _number(n.value) is not None}


def find(code: str) -> List[dict]:
    """[{name, label, unit, value, fns}]. fns: 이 숫자가 (다른 값을 거쳐서라도) 쓰이는 g_ 함수. 이름을 붙인 줄(# 설명)만 낸다."""
    tree, rows = ast.parse(code), _rows(code)
    notes = {t.start[0]: t.string.lstrip("# ").strip() for t in tokenize.generate_tokens(io.StringIO(code).readline)
             if t.type == tokenize.COMMENT}
    uses: Dict[str, Set[str]] = {}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef):
            uses[n.name] = uses.get(n.name, set()) | _names(n)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                for i in _names(t):
                    uses[i] = uses.get(i, set()) | _names(n.value)

    def reach(i: str) -> Set[str]:
        seen, todo = set(), [i]
        while todo:
            for j in uses.get(todo.pop(), ()):
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        return seen
    span = {f: reach(f) for f in uses if f.startswith("g_")}
    out = []
    for i, n in rows.items():
        note = notes.get(n.lineno, "")
        fns = [f for f, r in span.items() if i in r]
        if not note or not fns:
            continue
        m = re.fullmatch(r"(.+?)\s*\(([^()]{1,6})\)", note)
        out.append({"name": i, "label": (m[1] if m else note)[:40], "unit": m[2] if m else "mm", "value": _number(n.value), "fns": fns})
    return out[:MOST]


def put(code: str, values: Dict[str, float]) -> str:
    """숫자를 바꾼 코드. 없는 이름이나 말이 안 되는 값이면 ValueError."""
    have, rows, lines = {d["name"]: d for d in find(code)}, _rows(code), code.splitlines()
    for i, v in values.items():
        d = have.get(i)
        if d is None:
            raise ValueError("바꿀 수 없는 치수입니다")
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v or abs(v) > 1e6:
            raise ValueError(f"{d['label']}: 숫자를 넣어 주세요")
        if d["value"] > 0 >= v:
            raise ValueError(f"{d['label']}: 0보다 커야 합니다")
        if d["unit"] == "개" and (v != int(v) or v > 1000):
            raise ValueError(f"{d['label']}: 1000 이하의 정수를 넣어 주세요")
        n = rows[i].value
        raw = lines[n.lineno - 1].encode("utf-8")       # ast의 칸 번호는 UTF-8 바이트다
        whole = isinstance(d["value"], int) and v == int(v)
        lines[n.lineno - 1] = (raw[:n.col_offset] + (str(int(v)) if whole else repr(float(v))).encode() + raw[n.end_col_offset:]).decode("utf-8")
    return "\n".join(lines) + "\n"
