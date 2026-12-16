"""자리별 채점 함수. (출력 모델 인스턴스, 정답 dict) → 0~1 점수. R5에서 자리별로 세분화한다."""
from __future__ import annotations

import math
from typing import Any, Iterable


def _plain(x: Any) -> Any:
    return x.model_dump() if hasattr(x, "model_dump") else x


def exact(out, truth) -> float:
    """전체 일치 1, 불일치 0."""
    return 1.0 if _plain(out) == truth else 0.0


def field_ratio(out, truth) -> float:
    """정답에 있는 필드 중 일치한 비율."""
    o = _plain(out)
    keys = [k for k, v in truth.items() if v is not None]
    if not keys:
        return 1.0
    return sum(1 for k in keys if o.get(k) == truth[k]) / len(keys)


def set_f1(pred: Iterable, true: Iterable) -> float:
    p, t = set(pred), set(true)
    if not p and not t:
        return 1.0
    tp = len(p & t)
    if tp == 0:
        return 0.0
    prec, rec = tp / len(p), tp / len(t)
    return 2 * prec * rec / (prec + rec)


def list_f1(key: str):
    """출력의 리스트 필드 `key`를 항목 단위로 비교하는 F1 채점기."""
    def _score(out, truth) -> float:
        o = _plain(out)
        to_t = lambda xs: [tuple(sorted((k, str(v)) for k, v in x.items())) for x in xs]
        return set_f1(to_t(o.get(key, [])), to_t(truth.get(key, [])))
    return _score


def joint(out, truth) -> float:
    o = _plain(out)
    if o.get("type") != truth.get("type"):
        return 0.0
    if o.get("type") == "fixed":
        return 1.0
    a, b = o.get("axis"), truth.get("axis")
    if not a or not b:
        return 0.0
    cos = sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))
    return 1.0 if cos >= 0.99 else 0.0


def stroke(out, truth) -> float:
    o = _plain(out)
    lo, hi = o["range"]
    tlo, thi = truth["range"]
    tl = max(thi - tlo, 1e-9)
    return 1.0 if abs((hi - lo) - tl) / tl <= 0.05 else 0.0


def position(out, truth, tol_mm: float = 5.0) -> float:
    o = _plain(out)
    d = math.dist(o["pos"], truth["pos"])
    return 1.0 if d <= tol_mm else 0.0
