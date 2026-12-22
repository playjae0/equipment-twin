"""투영 차이 겹쳐 보기(작업대): 도면 선(회색) 위에 모델 투영(파랑), 도면에만 있는 선(빨강), 모델에만 있는 선(주황)."""
from __future__ import annotations

import math
from typing import List

from ..read import geom as RG
from .verify import ROLES, coverage, model_views

COLORS = {"drawing": "#9aa0a6", "model": "#1a73e8", "missing": "#d93025", "extra": "#f29900"}


def _path(s: dict) -> str:
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        return f"M{x0:.3f} {y0:.3f} L{x1:.3f} {y1:.3f}"
    cx, cy = s["c"]
    r = s["r"]
    if s["type"] == "circle":
        return (f"M{cx + r:.3f} {cy:.3f} A{r:.3f} {r:.3f} 0 1 1 {cx - r:.3f} {cy:.3f} "
                f"A{r:.3f} {r:.3f} 0 1 1 {cx + r:.3f} {cy:.3f}")
    a0, a1 = RG.arc_point(s, s["a0"]), RG.arc_point(s, s["a1"])
    span = (s["a1"] - s["a0"]) % 360.0 or 360.0
    return f"M{a0[0]:.3f} {a0[1]:.3f} A{r:.3f} {r:.3f} 0 {1 if span > 180 else 0} 1 {a1[0]:.3f} {a1[1]:.3f}"


# 겹쳐 보기 그림 제목에 쓰는 뷰 이름(화면 표시용)
VIEW_KO = {"front": "정면", "top": "평면", "left": "좌측면", "right": "우측면", "side_right": "우측면", "bottom": "저면", "back": "배면"}


def overlay_svg(part: dict, shape, view: str, px: int = 960, legend: bool = True) -> str:
    """part: 읽기 결과 부품, shape: 모델(외곽 최소점 = 원점). 좌표는 뷰 국소(mm), 위가 +y."""
    dm = part["geom"][view]["merged"]
    mv = model_views(shape, [view])[view]
    ext = next((v["extent"] for v in part["summary"]["views"] if v["name"] == view), mv["extent"])
    tol = max(0.05, 0.002 * max(ext or [1]))
    layers: List[tuple] = []
    nm = ne = 0
    for r in ROLES:
        d, c = dm.get(r, []), mv["merged"].get(r, [])
        dash = ' stroke-dasharray="3 2"' if r == "hidden" else ""
        layers += [(COLORS["drawing"], s, dash, 1.6) for s in d]
        layers += [(COLORS["model"], s, dash, 0.8) for s in c]
        _, _, miss = coverage(d, c + (mv.get("tangent", []) if r == "outline" else []), tol)
        _, _, extra = coverage(c, d, tol)
        nm += len(miss)
        ne += len(extra)
        layers += [(COLORS["missing"], x["seg"], dash, 2.2) for x in miss]
        layers += [(COLORS["extra"], x["seg"], dash, 2.2) for x in extra]
    w = max(ext[0], mv["extent"][0], 1.0)
    h = max(ext[1], mv["extent"][1], 1.0)
    pad = 0.05 * max(w, h)
    k = px / (w + 2 * pad)
    sw = 1.0 / k
    body = "".join(f'<path d="{_path(s)}" stroke="{col}" stroke-width="{lw * sw:.4f}" fill="none"{dash}/>'
                   for col, s, dash, lw in layers)
    fs = max(24, int(px * 0.04))  # 화면에서 줄여 보여도 읽히게 그림 폭에 비례
    legend = (f'<text x="8" y="{int(fs * 1.2)}" font-size="{fs}" fill="#333">{VIEW_KO.get(view, view)} · 빨강(도면에만) {nm} · '
              f'주황(모델에만) {ne}</text>')
    if not legend:   # 작업대 화면은 그림 아래 글자로 같은 내용을 보인다(좁은 뷰에서 그림 속 글자가 너무 작아짐)
        legend, fs = "", 0
    H = int(math.ceil((h + 2 * pad) * k)) + int(fs * 1.6)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{px}" height="{H}" viewBox="0 0 {px} {H}">{legend}'
            f'<g transform="translate(0,{H}) scale({k:.5f},{-k:.5f}) translate({pad:.3f},{pad:.3f})">{body}</g></svg>')
