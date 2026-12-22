"""DXF 한 장: 그림(PNG)과 범위, 엔티티 요약. 그림은 ezdxf drawing(matplotlib)으로 그린다."""
from __future__ import annotations

import io
from collections import Counter
from pathlib import Path
from typing import Dict, Tuple

import ezdxf
from ezdxf import bbox


def load(path) -> "ezdxf.document.Drawing":
    """일반 읽기가 어떤 이유로든 실패하면 복구 읽기. 복구도 실패하면 그 예외를 그대로 낸다(필수 입력 깨짐)."""
    from ezdxf import recover
    try:
        return ezdxf.readfile(str(path))
    except Exception:   # noqa: BLE001 - 깨진 헤더·없는 클래스 등은 복구 읽기로
        doc, _ = recover.readfile(str(path))
        return doc


def extents(doc) -> Tuple[float, float, float, float]:
    ext = bbox.extents(doc.modelspace(), fast=True)
    if not ext.has_data:
        return 0.0, 0.0, 1.0, 1.0
    return float(ext.extmin.x), float(ext.extmin.y), float(ext.extmax.x), float(ext.extmax.y)


def render_png(doc, px: int = 1600, margin: float = 0.02) -> Tuple[bytes, Tuple[float, float, float, float]]:
    """모형 공간 전체를 흰 바탕 PNG로. 돌려주는 범위(x0, y0, x1, y1)가 그림 네 모서리의 도면 좌표."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, ColorPolicy, Configuration, LinePolicy
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    x0, y0, x1, y1 = extents(doc)
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    m = max(w, h) * margin
    x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
    w, h = x1 - x0, y1 - y0
    if w >= h:
        fw, fh = px, max(1, int(round(px * h / w)))
    else:
        fw, fh = max(1, int(round(px * w / h))), px
    fig = plt.figure(figsize=(fw / 100, fh / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK,
                        line_policy=LinePolicy.ACCURATE)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace(), finalize=False)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("auto")
    ax.axis("off")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100, facecolor="white")
    plt.close(fig)
    return buf.getvalue(), (x0, y0, x1, y1)


def stats(doc) -> Dict[str, Dict[str, int]]:
    """모형 공간 엔티티 수(종류별·레이어별·선 종류별)와 블록 정의 수."""
    msp = doc.modelspace()
    types: Counter = Counter()
    layers: Counter = Counter()
    ltypes: Counter = Counter()
    for e in msp:
        types[e.dxftype()] += 1
        layers[e.dxf.get("layer", "0")] += 1
        lt = e.dxf.get("linetype", "BYLAYER")
        if lt.upper() == "BYLAYER":
            la = doc.layers.get(e.dxf.get("layer", "0")) if doc.layers.has_entry(e.dxf.get("layer", "0")) else None
            lt = la.dxf.get("linetype", "CONTINUOUS") if la is not None else "CONTINUOUS"
        ltypes[lt] += 1
    blocks = sum(1 for b in doc.blocks if not b.name.startswith("*"))
    return {"types": dict(types), "layers": dict(layers), "linetypes": dict(ltypes),
            "total": {"entities": sum(types.values()), "blocks": blocks}}
