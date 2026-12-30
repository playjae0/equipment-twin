"""설비 지식(명세 4.1): 사람이 확인해 저장한 한 줄 지식에서 지금 일과 관련된 줄만 골라 모델에 준다.

library/knowledge/의 md, csv, txt에서 읽는다. 화면에서 더한 것은 기억.md에 쌓인다. 비어 있으면 지시문은 전과 똑같다.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import List

MINE = "기억.md"
LINE = 200          # 한 줄의 길이
LINES = 6           # 한 번에 주는 줄 수. 토큰을 아끼려고 명세의 4,000자보다 작게 둔다
COMMON = set("설비 부품 전체 있다 없다 한다 된다 쓴다 둔다 보통 항상 반드시 그림 사진 자료 모양 위치 크기 길이 높이 개수 아래 위에 옆에 사이 다음 경우 때는 그리고 "
             "만든다 붙인다 놓는다 고정 연결 방향".split())
HEAD = ("\n[설비 지식] 사람이 확인해 저장한 것이다. 이 설비에 맞는 줄만 쓴다. 자료와 어긋나면 자료를 따른다. "
        "이것으로 정한 부품은 추론으로 하고 why에 \"설비 지식\"이라고 적는다.\n")


def rows(root: Path) -> List[dict]:
    """모든 줄. mine이면 화면에서 더한 것이라 지울 수 있다."""
    d, out = Path(root), []
    for p in sorted(d.glob("*")) if d.is_dir() else []:
        if p.suffix.lower() not in (".md", ".csv", ".txt"):
            continue
        for ln in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            t = re.sub(r"^\s*(?:[-*]\s+)?", "", ln).strip()
            if t and not t.startswith("#") and not re.fullmatch(r"[|\s:-]+", t):
                out.append({"t": t[:LINE], "src": p.name, "mine": p.name == MINE})
    return out


def _save(root: Path, lines: List[str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / (MINE + ".tmp")
    tmp.write_text("".join(f"- {t}\n" for t in lines), encoding="utf-8")
    tmp.replace(root / MINE)


def add(root: Path, text: str) -> None:
    t = re.sub(r"^[-*#\s]+", "", " ".join(str(text).split()))
    if not 4 <= len(t) <= LINE:
        raise ValueError(f"지식은 4자에서 {LINE}자까지 한 줄로 써 주세요")
    have = [r["t"] for r in rows(root) if r["mine"]]
    if t not in have:
        _save(Path(root), have + [t])


def drop(root: Path, text: str) -> None:
    _save(Path(root), [r["t"] for r in rows(root) if r["mine"] and r["t"] != text])


def _words(t: str) -> List[str]:
    return [w for w in dict.fromkeys(re.findall(r"[가-힣]{2,}|[a-z][a-z0-9]+", t.lower())) if w not in COMMON]


def pick(root: Path, about: str, most: int = LINES, fill: bool = False) -> List[str]:
    """about에 나온 말이 든 줄을 많이 맞는 것부터. 조사가 붙어도 앞부분이 같으면 맞는 것으로 본다.
    fill: 사진만 있어 견줄 말이 없는 첫 단계에서는 남는 자리를 최근에 저장한 줄로 채운다. 맞는지는 모델이 그림을 보고 정한다."""
    return pick_lines([r["t"] for r in rows(root)], about, most, fill)


def pick_lines(all_: List[str], about: str, most: int = LINES, fill: bool = False) -> List[str]:
    """이미 읽은 확인된 문장에 같은 검색 기준을 적용한다."""
    text = " ".join(_words(about))

    def hit(w: str) -> str:
        if not re.match("[가-힣]", w):
            return w if re.search(rf"\b{re.escape(w)}\b", text) else ""
        return next((w[:n] for n in range(len(w), 1, -1) if w[:n] in text and w[:n] not in COMMON), "")
    hits = [{h for w in _words(t) if (h := hit(w))} for t in all_]
    many = {h: sum(h in x for x in hits) for x in hits for h in x}
    score = [sum(len(h) * (1 + math.log(len(all_) / many[h])) for h in x) for x in hits]
    best = sorted((k for k, s in enumerate(score) if s > 0), key=lambda k: -score[k])
    more = [k for k in reversed(range(len(all_))) if k not in best] if fill else []
    return list(dict.fromkeys(all_[k] for k in best + more))[:most]


def text(lines: List[str]) -> str:
    return HEAD + "\n".join(f"- {t}" for t in lines) if lines else ""
