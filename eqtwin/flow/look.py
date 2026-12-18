"""보기 도구(문서 08 5.3): LLM 입력 그림과 목록. LLM은 좌표를 쓰지 않고 그림 위 번호로 고른다(W1·M1).

region_image  전체 도면에 영역 R 상자와 번호(S1)
zoom_image    뷰 영역 하나를 잘라 윤곽 L·원 C·치수 D 번호(S2·S6)
item_table    영역별 L·C·D 목록 글자(좌표 없이 크기·관계만)
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..io.render import render_ir
from .index import Index, Region

REGION_PX = 1600
ZOOM_PX = 1024


def _png(ir, region, px: int, overlay, dim_text: bool = True) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        p = render_ir(ir, Path(d) / "x.png", region=region, px=px, overlay=overlay, dim_text=dim_text)
        return Path(p).read_bytes()


def to_sheet(r: Region, scale: float, p) -> Tuple[float, float]:
    return (p[0] / scale + r.origin[0], p[1] / scale + r.origin[1])


def region_image(ir, idx: Index, px: int = REGION_PX) -> bytes:
    from matplotlib.patches import Rectangle

    def ov(ax, lim):
        fs = max(10, px // 90)
        for r in idx.regions:
            x0, y0, x1, y1 = r.box
            frame = r.kind == "frame"
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, lw=1.0 if frame else 1.8,
                                   ls="--" if frame else "-", color="#c0392b"))
            tx, ty = (x0, y1) if not frame else (x0 + 0.01 * (x1 - x0), y1 - 0.02 * (y1 - y0))
            ax.text(tx, ty, r.id, fontsize=fs, color="#c0392b", weight="bold", ha="left", va="bottom" if not frame else "top",
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 1, "alpha": 0.8})
    return _png(ir, None, px, ov)


def zoom_box(ir, idx: Index, r: Region) -> Tuple[float, float, float, float]:
    """뷰 상자 + 그 뷰에 속한 치수의 정의점(치수선이 상자 밖에 있음)."""
    x0, y0, x1, y1 = r.box
    for k, d in enumerate(idx.dims):
        if d.region != r.id or k >= len(ir.dimensions):
            continue
        for q in ir.dimensions[k].defpoints:
            x0, y0, x1, y1 = min(x0, q[0]), min(y0, q[1]), max(x1, q[0]), max(y1, q[1])
    w, h = x1 - x0, y1 - y0
    m = 0.04 * max(w, h)
    return (x0 - m, y0 - m, x1 + m, y1 + m)


def zoom_image(ir, idx: Index, rid: str, px: int = ZOOM_PX, sub: Optional[List[float]] = None) -> bytes:
    """sub = 확대 요청([x0, y0, x1, y1] 비율, 왼쪽 위 원점)."""
    r = idx.region(rid)
    box = zoom_box(ir, idx, r)
    if sub:
        W, H = box[2] - box[0], box[3] - box[1]
        a, b, c, d = [min(1.0, max(0.0, float(v))) for v in sub]
        box = (box[0] + a * W, box[3] - d * H, box[0] + c * W, box[3] - b * H)
    s = idx.scale

    def ov(ax, lim):
        fs = max(8, px // 85)
        bb = {"facecolor": "white", "edgecolor": "none", "pad": 0.5, "alpha": 0.85}
        for lp in idx.loops:
            if lp.region != r.id:
                continue
            pts = list(lp.poly.exterior.coords)[:-1]
            # 왼쪽 위 꼭짓점 바깥쪽에 번호
            q = max(pts, key=lambda p: p[1] - 0.3 * p[0])
            x, y = to_sheet(r, s, q)
            ax.text(x, y, lp.id, fontsize=fs, color="#1f4fbf", weight="bold", ha="right", va="bottom", bbox=bb)
        for c in idx.circles:
            if c.region != r.id:
                continue
            x, y = to_sheet(r, s, c.center)
            rr = c.r / s
            ax.text(x + 0.72 * rr, y + 0.72 * rr, c.id, fontsize=fs, color="#a0168c", weight="bold",
                    ha="left", va="bottom", bbox=bb)
        for k, d in enumerate(idx.dims):
            if d.region != r.id or k >= len(ir.dimensions):
                continue
            pts = [tuple(q[:2]) for q in ir.dimensions[k].defpoints]
            if not pts:
                continue
            x = sum(p[0] for p in pts) / len(pts)
            y = sum(p[1] for p in pts) / len(pts)
            val = "" if d.value is None else f" {d.value:g}"
            ax.text(x, y, f"{d.id}{val}", fontsize=fs, color="#117a3d", weight="bold", ha="center", va="center",
                    bbox=bb)
    return _png(ir, box, px, ov, dim_text=False)


def _r(v: float) -> str:
    return f"{v:.4g}"


def item_table(idx: Index, regions: Optional[List[str]] = None) -> str:
    """영역별 목록. 좌표는 넣지 않는다."""
    out: List[str] = []
    for r in idx.regions:
        if r.kind != "view" or (regions and r.id not in regions):
            continue
        w, h = idx.view_size(r.view) if r.view else ((r.box[2] - r.box[0]) * idx.scale, (r.box[3] - r.box[1]) * idx.scale)
        out.append(f"## {r.id} ({r.view or '뷰 이름 없음'}, 폭 {_r(w)} × 높이 {_r(h)} mm)")
        ls = [l for l in idx.loops if l.region == r.id]
        if ls:
            out.append("윤곽: " + "; ".join(
                f"{l.id} {_r(l.json()['size'][0])}×{_r(l.json()['size'][1])}"
                + (" 원" if l.is_circle else f" 꼭짓점{l.json()['n_vertices']}") for l in ls))
        cs = [c for c in idx.circles if c.region == r.id]
        if cs:
            groups: Dict[Tuple[float, str], List[str]] = {}
            for c in cs:
                groups.setdefault((round(2 * c.r, 3), c.role), []).append(c.id)
            out.append("원: " + "; ".join(f"{','.join(v)} 지름{_r(k[0])}" + (" 숨은선" if k[1] == "hidden" else "")
                                          for k, v in groups.items()))
            centers = _concentric(cs)
            if centers:
                out.append("같은 중심: " + "; ".join("+".join(g) for g in centers))
        ds = [d for d in idx.dims if d.region == r.id]
        if ds:
            out.append("치수: " + "; ".join(
                f"{d.id} {d.kind} {'' if d.value is None else _r(d.value)}" + (f" (→{d.circle})" if d.circle else "")
                for d in ds))
    orphan = [d for d in idx.dims if d.region is None]
    if orphan:
        out.append("영역 없는 치수: " + "; ".join(f"{d.id} {d.kind} {d.value}" for d in orphan))
    return "\n".join(out)


def _concentric(cs) -> List[List[str]]:
    out, used = [], set()
    for i, a in enumerate(cs):
        if a.id in used:
            continue
        g = [a.id]
        for b in cs[i + 1:]:
            if b.id not in used and abs(a.center[0] - b.center[0]) + abs(a.center[1] - b.center[1]) <= max(0.05, 0.002 * a.r):
                g.append(b.id)
        if len(g) > 1:
            used.update(g)
            out.append(g)
    return out
