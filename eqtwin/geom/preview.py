"""조립 3D 미리보기 PNG (matplotlib). 확인·캡처용이며 작업대(R8)는 /api/model 데이터를 자체 WebGL 뷰어(eqtwin/ui/static/viewer.js)로 그린다."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

import eqtwin.io.render  # noqa: E402,F401  (한글 글꼴 목록·경고 설정 공유)
from eqtwin.geom.build import Assembly  # noqa: E402


def render_assembly(asm: Assembly, out: Path, highlight: Iterable[str] = (), elev=22, azim=-60,
                    px=1200, title: str = "") -> Path:
    hl = set(highlight)
    fig = plt.figure(figsize=(px / 100, px / 100 * 0.75), dpi=100)
    ax = fig.add_subplot(projection="3d")
    for key in asm.order:
        m = asm.world_mesh(key)
        uid = asm.nodes[key].unit.id
        on = key in hl or uid in hl
        col = Poly3DCollection(m.vertices[m.faces], linewidths=0.05,
                               facecolor=(0.9, 0.2, 0.2, 0.9) if on else (0.55, 0.65, 0.8, 0.35),
                               edgecolor=(0.2, 0.2, 0.3, 0.15))
        ax.add_collection3d(col)
    lo, hi = asm.bounds()
    span = float((hi - lo).max())
    c = (lo + hi) / 2
    for setter, i in ((ax.set_xlim, 0), (ax.set_ylim, 1), (ax.set_zlim, 2)):
        setter(c[i] - span / 2, c[i] + span / 2)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=elev, azim=azim)
    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.set_zlabel("Z")
    if title:
        ax.set_title(title, fontsize=9)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _save(fig, out)
    return out


def _save(fig, out: Path) -> None:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)   # 한글 글꼴이 없는 환경의 글리프 경고
        fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def render_overlay(view_result, out: Path, px=1400, title: str = "") -> Path:
    """compare_sheet(keep_geom=True) 결과 1개 뷰: 도면 실루엣(회색 채움) + 투영 외곽(파랑), 불일치 유닛 빨강."""
    geom = getattr(view_result, "geom", None) or {}
    fig, ax = plt.subplots(figsize=(px / 100, px / 100 * 0.7), dpi=100)
    bad = {u.key for u in view_result.units if u.status != "ok"}

    def rings(g):
        if g is None or g.is_empty:
            return []
        polys = getattr(g, "geoms", [g])
        out = []
        for p in polys:
            if hasattr(p, "exterior"):
                out.append(np.asarray(p.exterior.coords))
        return out

    for key, (d, p) in sorted(geom.items()):
        for r in rings(d):
            ax.fill(r[:, 0], r[:, 1], color=(0.6, 0.6, 0.6, 0.25), lw=0)
            ax.plot(r[:, 0], r[:, 1], color="0.4", lw=0.6)
        for r in rings(p):
            ax.plot(r[:, 0], r[:, 1], color="red" if key in bad else "tab:blue",
                    lw=1.4 if key in bad else 0.7, ls="--")
    ax.set_aspect("equal")
    ax.set_title(title or f"{view_result.view}  view IoU {view_result.view_iou:.4f}", fontsize=9)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _save(fig, out)
    return out
