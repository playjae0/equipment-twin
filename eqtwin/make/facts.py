"""넣은 파일을 모델에 줄 글과 그림으로 바꾼다. 지금은 그림과 DXF만 받는다(PDF·PPT는 명세 10.1의 4번)."""
from __future__ import annotations

import io
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

IMAGE = {".png", ".jpg", ".jpeg", ".bmp"}
EDGE_LAYER = "외형선"


@dataclass
class Sources:
    text: str                                          # 지시문의 [자료]에 들어가는 글
    images: List[bytes] = field(default_factory=list)  # PNG


def load(files: List[Path], note: str = "", width_mm: Optional[float] = None, max_px: int = 2000,
         info: Optional[List[dict]] = None, depth_mm: Optional[float] = None, height_mm: Optional[float] = None) -> Sources:
    """info: 파일마다 name(보일 이름), note(설명), marks(그림에 표시한 것, 명세 4.2)."""
    lines, facts, images = [], [], []
    for k, f in enumerate(map(Path, files)):
        ext, more = f.suffix.lower(), (info[k] if info else {})
        name, said = more.get("name") or f.name, f". 설명: {more['note']}" if more.get("note") else ""
        if ext in IMAGE:
            images.append(_png(f, max_px))
            lines.append(f"- {name}: 그림(첨부 {len(images)}번){said}")
            marks = mark_list(name, more.get("marks"))
            if marks:
                images.append(draw_marks(images[-1], marks))
                lines.append(f"  위 그림에 사용자가 표시한 것(첨부 {len(images)}번): {json.dumps(marks, ensure_ascii=False)}")
        elif ext == ".dxf":
            lines.append(f"- {name}: DXF 도면{said}")
            facts.append(dxf_facts(f, name=name))
        else:
            raise ValueError(f"아직 읽지 못하는 파일: {f.name}")
    if note:
        lines.append(f"사용자의 설명: {note}")
    lines += facts
    if depth_mm or height_mm:
        lines.append("설비 전체의 크기: " + ", ".join(f"{n} {v:g} mm" for n, v in (("가로(X)", width_mm), ("폭(Y)", depth_mm), ("높이(Z)", height_mm)) if v))
    else:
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


def mark_list(name: str, mk: Optional[dict]) -> Optional[dict]:
    """화면의 표시 {b: [x, y, 폭, 높이], s: [{k, a, z, o, t}]} → 명세 4.2의 JSON. 표시가 없으면 None."""
    mk = mk or {}
    if not mk.get("b") and not mk.get("s"):
        return None
    out: dict = {"image": name, "marks": []}
    if mk.get("b"):
        x, y, w, h = mk["b"]
        out["target"] = [round(v, 3) for v in (x, y, x + w, y + h)]
    for n, m in enumerate(mk.get("s") or [], 1):
        row = {"n": n, "kind": m["k"]} | ({"from": m["a"], "to": m["z"]} if m.get("z") else {"at": m["a"]})
        out["marks"].append(row | ({"type": m["o"]} if m.get("o") else {}) | {"memo": m.get("t") or ""})
    for row in out["marks"]:
        if row["kind"] == "lnk":            # 선의 양 끝에 가장 가까운 기호의 번호
            others = [o for o in out["marks"] if o["kind"] != "lnk"]
            row["link"] = [min(others, key=lambda o: min(math.dist(end, o[k]) for k in ("at", "from", "to") if k in o))["n"]
                           for end in (row["from"], row["to"])] if others else []
    return out


def draw_marks(png: bytes, marks: dict) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(png)).convert("RGB")
    d, (w, h) = ImageDraw.Draw(im), im.size
    s, blue = max(w, h) / 1000, (29, 91, 191)

    def at(p):
        return p[0] * w, p[1] * h

    def line(a, b, arrow_a=False, arrow_b=False):
        d.line([a, b], fill=blue, width=max(2, round(4 * s)))
        for p, q, on in ((a, b, arrow_a), (b, a, arrow_b)):
            t = math.atan2(q[1] - p[1], q[0] - p[0])
            if on:
                for k in (-.45, .45):
                    d.line([p, (p[0] + 20 * s * math.cos(t + k), p[1] + 20 * s * math.sin(t + k))], fill=blue,
                           width=max(2, round(4 * s)))
    if marks.get("target"):
        x0, y0, x1, y1 = marks["target"]
        d.rectangle([at((x0, y0)), at((x1, y1))], outline=blue, width=max(2, round(4 * s)))
    for m in marks["marks"]:
        p = at(m.get("at") or m["from"])
        if "to" in m:
            line(p, at(m["to"]), m["kind"] == "lin", m["kind"] in ("lin", "rot"))
        r = 14 * s
        d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill="white", outline=blue, width=max(2, round(3 * s)))
        d.text(p, str(m["n"]), fill=blue, anchor="mm", font_size=round(20 * s))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def dxf_facts(path: Path, max_lines: int = 260, name: str = "") -> str:
    """치수, 글자, 원, 긴 외형선(견본 dxf_text.py). 외형선 층이 없는 도면은 모든 층에서 찾는다."""
    import ezdxf
    msp = ezdxf.readfile(path).modelspace()
    out = [f"## {name or Path(path).name} (도면 좌표, 단위 mm)"]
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
