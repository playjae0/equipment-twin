"""DrawingIR → PNG. 뷰 영역만 잘라 그릴 수 있어 LLM 이미지 입력(R6)과 작업대 화면(R8)에 쓴다.

DXF 대신 IR을 그리므로 파서가 회수한 것만 보인다(회수 누락이 그림에서 드러남).
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional, Set, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.patches import Arc, Circle  # noqa: E402

from eqtwin.ir.drawing_ir import BBox2, DrawingIR  # noqa: E402

# 한글 글꼴: 회사 PC(Windows)는 맑은 고딕, Linux는 나눔·Noto가 있으면 사용. 없으면 DejaVu(한글은 네모)
plt.rcParams["font.family"] = ["Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR", "AppleGothic",
                                "WenQuanYi Zen Hei", "DejaVu Sans"]
import logging  # noqa: E402
import warnings  # noqa: E402

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

from .dxf_parser import _segments  # noqa: E402


def _overlaps(b: Optional[BBox2], r: Optional[BBox2]) -> bool:
    if b is None or r is None:
        return True
    return not (b[2] < r[0] or b[0] > r[2] or b[3] < r[1] or b[1] > r[3])


def render_ir(ir: DrawingIR, out, region: Optional[BBox2] = None, margin: float = 0.05,
              px: int = 1600, highlight: Iterable[str] = (), show_text: bool = True, overlay=None,
              dim_text: bool = True) -> Path:
    """region(도면 좌표)이 있으면 그 영역만. highlight 엔티티 id는 빨간색."""
    hl: Set[str] = set(highlight)
    ext = region or ir.sheet.extents or (0.0, 0.0, 1.0, 1.0)
    w, h = max(ext[2] - ext[0], 1e-6), max(ext[3] - ext[1], 1e-6)
    mx, my = w * margin, h * margin
    lim: Tuple[float, float, float, float] = (ext[0] - mx, ext[1] - my, ext[2] + mx, ext[3] + my)
    aspect = (lim[3] - lim[1]) / (lim[2] - lim[0])
    fig = plt.figure(figsize=(px / 100, max(px * aspect, 100) / 100), dpi=100)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(lim[0], lim[2])
    ax.set_ylim(lim[1], lim[3])
    ax.set_aspect("equal")
    ax.axis("off")
    segs, segs_hl = [], []
    for e in ir.entities:
        if not _overlaps(e.bbox, lim):
            continue
        target = segs_hl if e.id in hl else segs
        color = "red" if e.id in hl else "black"
        g = e.geom
        if e.kind in ("LINE", "LWPOLYLINE", "POLYLINE"):
            target += _segments(e)
        elif e.kind in ("SPLINE", "ELLIPSE", "SOLID", "HATCH") and g.get("points"):
            pts = [tuple(p) for p in g["points"]]
            target += list(zip(pts, pts[1:]))
        elif e.kind == "CIRCLE":
            ax.add_patch(Circle(g["center"], g["radius"], fill=False, lw=0.6, color=color))
        elif e.kind == "ARC":
            r = g["radius"]
            ax.add_patch(Arc(g["center"], 2 * r, 2 * r, theta1=g["start_angle"], theta2=g["end_angle"],
                             lw=0.6, color=color))
    ax.add_collection(LineCollection(segs, linewidths=0.6, colors="black"))
    if segs_hl:
        ax.add_collection(LineCollection(segs_hl, linewidths=1.2, colors="red"))
    dsegs = []
    for d in ir.dimensions:
        pts = [tuple(p) for p in d.defpoints]
        if not pts or not _overlaps((min(p[0] for p in pts), min(p[1] for p in pts),
                                     max(p[0] for p in pts), max(p[1] for p in pts)), lim):
            continue
        dsegs += list(zip(pts, pts[1:]))
        if show_text and dim_text and d.measurement is not None:
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            ax.text(cx, cy, f"{d.measurement:g}", fontsize=7, color="green", ha="center", va="center")
    ax.add_collection(LineCollection(dsegs, linewidths=0.4, colors="green"))
    if show_text:
        for t in ir.texts:
            x, y = t.insert
            if lim[0] <= x <= lim[2] and lim[1] <= y <= lim[3]:
                ax.text(x, y, t.text, fontsize=6, color="blue", rotation=t.rotation)
    if overlay is not None:
        overlay(ax, lim)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        fig.savefig(out, dpi=100, facecolor="white")
    plt.close(fig)
    return out
