"""난이도별 도면 변형 설정.

d0: 표준 레이어명, 유닛별 블록, 사각형은 닫힌 폴리라인, 뷰 이름(영문)
d1: 레이어명 변형(한글·약어), 블록 전개(모델 공간에 직접), 사각형을 선 4개로 분할하고 일부 변을 다시 둘로 나눔,
    뷰 이름 한글 또는 생략, 뷰 간격 변동
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Optional

ROLES = ("visible", "center", "dimension", "text", "border", "other")

LAYER_D0 = {"visible": "OUTLINE", "center": "CENTER", "dimension": "DIM",
            "text": "TEXT", "border": "BORDER", "other": "BALLOON"}
LAYER_D1 = {"visible": ["0", "VISIBLE", "외형선", "OUT-LINE"],
            "center": ["CL", "중심선", "CENTERLINE"],
            "dimension": ["DIMS", "치수", "DIM-1"],
            "text": ["TXT", "문자", "NOTE"],
            "border": ["FRAME", "도곽", "TITLE-BLK"],
            "other": ["BAL", "풍선", "BALLOON-1"]}
HIDDEN_D0 = "HIDDEN"
HIDDEN_D1 = ["HID", "숨은선", "HIDDEN-1"]
VIEW_LABEL_D0 = {"front": "FRONT VIEW", "top": "TOP VIEW", "side_right": "RIGHT SIDE VIEW"}
VIEW_LABEL_D1 = {"front": "정면도", "top": "평면도", "side_right": "우측면도"}


@dataclass
class Style:
    difficulty: str
    layers: Dict[str, str]
    use_blocks: bool
    rect_as_lines: bool
    split_prob: float
    view_labels: Dict[str, Optional[str]] = field(default_factory=dict)
    gap: float = 300.0
    text_h: float = 25.0


def style_for(difficulty: str, rng: random.Random) -> Style:
    if difficulty == "d0":
        return Style("d0", dict(LAYER_D0), use_blocks=True, rect_as_lines=False, split_prob=0.0,
                     view_labels=dict(VIEW_LABEL_D0), gap=300.0, text_h=25.0)
    if difficulty == "d1":
        layers = {r: rng.choice(LAYER_D1[r]) for r in ROLES}
        omit = rng.random() < 0.5
        labels = {k: (None if omit else v) for k, v in VIEW_LABEL_D1.items()}
        return Style("d1", layers, use_blocks=False, rect_as_lines=True, split_prob=0.3,
                     view_labels=labels, gap=float(rng.choice([250, 300, 350, 400, 450])),
                     text_h=float(rng.choice([20, 25, 30])))
    raise ValueError(f"지원하지 않는 난이도: {difficulty} (d0, d1)")


def hidden_layer(style: Style) -> str:
    """숨은선 레이어 이름. 숨은선을 그리는 도면(M3)에서만 쓰므로 Style 난수 순서를 바꾸지 않게 따로 정한다."""
    if style.difficulty == "d0":
        return HIDDEN_D0
    return HIDDEN_D1[sum(map(ord, style.layers["visible"] + style.layers["center"])) % len(HIDDEN_D1)]
