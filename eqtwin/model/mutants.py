"""정답 모델에서 숫자 한 곳을 바꾼 오답(S5 거부 시험, 계획서 09 8절 R28)."""
from __future__ import annotations

import ast
from pathlib import Path
from typing import List, Tuple


def literals(src: str) -> List[Tuple[int, int, int, float]]:
    """(줄, 시작 열, 끝 열, 값) — 0이 아닌 숫자 상수. 위치 순."""
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if node.value != 0:
                out.append((node.lineno, node.col_offset, node.end_col_offset, float(node.value)))
    return sorted(out)


def mutate(src: str, lit: Tuple[int, int, int, float]) -> str:
    ln, c0, c1, v = lit
    nv = round(v * 1.25, 3) if abs(v) >= 4 else round(v + (1.0 if v > 0 else -1.0), 3)
    lines = src.splitlines(keepends=True)
    s = lines[ln - 1]
    lines[ln - 1] = s[:c0] + repr(nv) + s[c1:]
    return "".join(lines)


def make_mutants(model_path: Path, n: int, run, same) -> List[dict]:
    """숫자 상수를 앞에서부터 고르게 골라 바꾼다. run(code) → 형상 또는 None, same(형상) → 정답과 같은 모양인가.
    실행이 안 되거나 모양이 같은 것은 건너뛴다."""
    src = Path(model_path).read_text(encoding="utf-8")
    lits = literals(src)
    if not lits:
        return []
    order = sorted(range(len(lits)), key=lambda i: ((i * 7) % len(lits), i))
    out = []
    for i in order:
        code = mutate(src, lits[i])
        shp = run(code)
        if shp is None or same(shp):
            continue
        out.append({"line": lits[i][0], "value": lits[i][3], "code": code, "shape": shp})
        if len(out) >= n:
            break
    return out
