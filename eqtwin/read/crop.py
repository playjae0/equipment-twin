"""뷰별 형상선 크롭 PNG: 외형선 실선, 숨은선 파선, 중심선 일점쇄선. 치수·문자·해칭은 넣지 않는다."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List

STYLE = {"outline": ("-", 1.0), "hidden": ((0, (4, 3)), 0.8), "center": ((0, (8, 2, 1, 2)), 0.5)}


def _draw(ax, s: dict, ls, lw):
    t = s["type"]
    if t == "line":
        p = s["p"]
        ax.plot([p[0], p[2]], [p[1], p[3]], color="black", linestyle=ls, linewidth=lw)
        return
    cx, cy = s["c"]
    r = s["r"]
    if t == "circle":
        a0, a1 = 0.0, 360.0
    else:
        a0, a1 = s["a0"], s["a1"]
        if not s.get("ccw", True):
            a0, a1 = a1, a0
        while a1 <= a0:
            a1 += 360.0
    n = max(8, int((a1 - a0) / 4))
    xs = [cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)) for k in range(n + 1)]
    ys = [cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / n)) for k in range(n + 1)]
    ax.plot(xs, ys, color="black", linestyle=ls, linewidth=lw)


def view_png(geom: dict, extent, path, px: int = 512) -> str:
    """geom = pre.view_geometry 결과(국소 좌표, 축척 반영 전 실제 크기)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    w, h = max(extent[0], 1e-6), max(extent[1], 1e-6)
    pad = 0.04 * max(w, h)
    k = px / (max(w, h) + 2 * pad)
    fig = plt.figure(figsize=((w + 2 * pad) * k / 100, (h + 2 * pad) * k / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(-pad, w + pad)
    ax.set_ylim(-pad, h + pad)
    ax.set_aspect("equal")
    ax.axis("off")
    for role in ("center", "hidden", "outline"):
        ls, lw = STYLE[role]
        for s in geom["merged"].get(role, []):
            _draw(ax, s, ls, lw)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return str(path)


def write_crops(res: dict, out_dir) -> Dict[str, List[str]]:
    """부품마다 뷰별 PNG. 반환 {부품 키: [파일 경로]}."""
    out = {}
    for p in res["parts"]:
        key = f"{p['sheet']}.{p['part']}"
        files = []
        for n, v in p["views"].items():
            g = p["geom"].get(n)
            if g is None:
                continue
            try:
                files.append(view_png(g, v["extent"], Path(out_dir) / key / f"{n}.png"))
            except Exception:   # noqa: BLE001 - 그림은 보조 입력, 못 그린 뷰는 빠짐
                continue
        out[key] = files
    return out
