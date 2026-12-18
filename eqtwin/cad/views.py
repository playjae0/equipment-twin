"""3각법 뷰 좌표계(계획서 09 4.3). 모델 축: X 오른쪽, Y 안쪽(깊이), Z 위.

뷰마다 `toward`(눈 쪽 방향)와 `xdir`(도면 가로축)을 둔다. 도면 세로축 = toward × xdir.
HLR 투영의 2D 좌표, 시험 세트 도면 배치, LLM 코드의 `dwg.view(name)` 평면이 모두 이 표를 쓴다.
"""
from __future__ import annotations

import math
from typing import Dict, Tuple

Vec = Tuple[float, float, float]

S3 = 1 / math.sqrt(3)
S2 = 1 / math.sqrt(2)

# name: (toward, xdir)
VIEWS: Dict[str, Tuple[Vec, Vec]] = {
    "front": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    "top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "left": ((-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
    "bottom": ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "back": ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),
    "iso": ((S3, -S3, S3), (S2, S2, 0.0)),
}
ORTHO = ("front", "top", "right", "left", "bottom", "back")   # 형상 대조에 쓰는 뷰
REFERENCE = ("section", "detail", "iso")                       # 참고 뷰: LLM 그림 입력으로만
VIEW_NAMES = ORTHO + REFERENCE

# 3각법 배치: 정면도 기준 상대 위치(열, 행). 위가 +행.
LAYOUT = {"front": (0, 0), "top": (0, 1), "right": (1, 0), "left": (-1, 0), "bottom": (0, -1), "back": (2, 0)}


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def ydir(name: str) -> Vec:
    t, x = VIEWS[name]
    return cross(t, x)


def project_point(name: str, p: Vec) -> Tuple[float, float]:
    """3D 점 → 뷰 2D(원점 이동 없음)."""
    _, x = VIEWS[name]
    y = ydir(name)
    return (p[0] * x[0] + p[1] * x[1] + p[2] * x[2], p[0] * y[0] + p[1] * y[1] + p[2] * y[2])


def view_extent(name: str, size: Vec) -> Tuple[float, float]:
    """외곽 상자 크기(Dx, Dy, Dz) → 그 뷰에서의 (가로, 세로)."""
    dx, dy, dz = size
    return {"front": (dx, dz), "back": (dx, dz), "top": (dx, dy), "bottom": (dx, dy),
            "right": (dy, dz), "left": (dy, dz)}[name]


def local_to_world(name: str, u: float, v: float, size: Vec, depth: float = 0.0) -> Vec:
    """뷰 2D(외곽 상자 왼쪽 아래 = 0,0) + 가까운 면에서 안쪽으로 depth → 3D 점(외곽 상자 최소점 = 원점)."""
    dx, dy, dz = size
    if name == "front":
        return (u, depth, v)
    if name == "back":
        return (dx - u, dy - depth, v)
    if name == "top":
        return (u, v, dz - depth)
    if name == "bottom":
        return (u, dy - v, depth)
    if name == "right":
        return (dx - depth, u, v)
    if name == "left":
        return (depth, dy - u, v)
    raise KeyError(name)
