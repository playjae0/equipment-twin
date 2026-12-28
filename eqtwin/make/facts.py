"""넣은 파일을 모델에 줄 글과 그림으로 바꾼다. 지금은 그림과 DXF만 받는다(PDF·PPT는 명세 10.1의 4번)."""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

IMAGE = {".png", ".jpg", ".jpeg", ".bmp"}
EDGE_LAYER = "외형선"


@dataclass
class Sources:
    text: str                                          # 지시문의 [자료]에 들어가는 글
    images: List[bytes] = field(default_factory=list)  # PNG


def load(files: List[Path], note: str = "", width_mm: Optional[float] = None, max_px: int = 2000) -> Sources:
    lines, facts, images = [], [], []
    for f in map(Path, files):
        ext = f.suffix.lower()
        if ext in IMAGE:
            images.append(_png(f, max_px))
            lines.append(f"- {f.name}: 그림(첨부 {len(images)}번)")
        elif ext == ".dxf":
            lines.append(f"- {f.name}: DXF 도면")
            facts.append(dxf_facts(f))
        else:
            raise ValueError(f"아직 읽지 못하는 파일: {f.name}")
    if note:
        lines.append(f"사용자의 설명: {note}")
    lines += facts
    lines.append(f"전체 폭 {width_mm:g} mm" if width_mm else "실제 길이를 모름")
    return Sources("\n".join(lines), images)


def _png(path: Path, max_px: int) -> bytes:
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((max_px, max_px))
        b = io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()


def _n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def dxf_facts(path: Path, max_lines: int = 260) -> str:
    """치수, 글자, 원, 긴 외형선(견본 dxf_text.py). 외형선 층이 없는 도면은 모든 층에서 찾는다."""
    import ezdxf
    msp = ezdxf.readfile(path).modelspace()
    out = [f"## {Path(path).name} (도면 좌표, 단위 mm)"]
    dims = []
    for e in msp.query("DIMENSION"):
        a, b = e.dxf.get("defpoint2"), e.dxf.get("defpoint3")
        value = e.dxf.text if e.dxf.text not in ("", "<>") else _n(float(e.dxf.get("actual_measurement") or
                                                                       e.get_measurement()))
        dims.append(value + (f" [{_n(a.x)},{_n(a.y)} → {_n(b.x)},{_n(b.y)}]" if a is not None and b is not None else ""))
    out.append("치수: " + "; ".join(dims))
    texts = [(e.dxf.text, e.get_placement()[1]) for e in msp.query("TEXT")]
    out.append("글자: " + "; ".join(f"{t} @{_n(p.x)},{_n(p.y)}" for t, p in texts if t.strip()))
    edges = [e for e in msp.query("CIRCLE LINE") if e.dxf.layer == EDGE_LAYER] or list(msp.query("CIRCLE LINE"))
    circles: dict = {}
    for e in edges:
        if e.dxftype() == "CIRCLE":
            circles.setdefault(_n(e.dxf.radius), []).append(f"{_n(e.dxf.center.x)},{_n(e.dxf.center.y)}")
    out.append("원: " + "; ".join(f"R{r} @ {' | '.join(c[:40])}" for r, c in circles.items()))
    lines = sorted((e for e in edges if e.dxftype() == "LINE"), key=lambda e: -(e.dxf.start - e.dxf.end).magnitude)
    if lines:
        out.append("외형선(긴 순): " + "; ".join(
            f"{_n(e.dxf.start.x)},{_n(e.dxf.start.y)}→{_n(e.dxf.end.x)},{_n(e.dxf.end.y)}" for e in lines[:max_lines]))
    return "\n".join(out)
