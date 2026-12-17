"""조립 3D 미리보기 PNG. R16부터 3D는 소프트웨어 렌더러(eqtwin/geom/raster.py)로 작업대 WebGL 뷰어와 같은 모습
(불투명·조명·유닛 색·모서리 선·바닥)을 그린다. 대조 겹침 그림(render_overlay)은 matplotlib."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import eqtwin.io.render  # noqa: E402,F401  (한글 글꼴 목록·경고 설정 공유)
from eqtwin.geom.build import Assembly  # noqa: E402


def render_assembly(asm: Assembly, out: Path, highlight: Iterable[str] = (), elev=None, azim=None,
                    px=1200, title: str = "", view: str = "iso") -> Path:
    """조립 → PNG. view = iso·front·top·side_right. elev·azim(도)을 주면 그 방향(위 각도·방위)으로."""
    from eqtwin.geom.raster import Camera, Renderer, assembly_items
    cam = Camera.named(view)
    if elev is not None:
        cam.pitch = float(np.radians(elev))
    if azim is not None:
        cam.yaw = float(np.radians(azim))
    w, h = int(px), int(px * 0.75)
    img = Renderer(assembly_items(asm, highlight), w, h, cam).render()
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not title:
        import matplotlib.image as mpimg
        mpimg.imsave(out, img)
        return out
    fig = plt.figure(figsize=(w / 100, h / 100 + 0.35), dpi=100)
    ax = fig.add_axes([0, 0, 1, h / (h + 35)])
    ax.imshow(img)
    ax.set_axis_off()
    fig.suptitle(title, fontsize=10, y=0.995)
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
