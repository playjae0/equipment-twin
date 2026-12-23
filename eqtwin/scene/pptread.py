"""PPT 입구(계획서 11 3절, 실험): 슬라이드 도형 XML → 도형 목록(mm, 슬라이드 좌상단 원점, 아래로 +) + 그 목록으로 그린 그림.

python-pptx 없이 표준 라이브러리(zipfile·ElementTree)로 읽는다. 첫 슬라이드만 본다(여러 장이면 경고).
"""
from __future__ import annotations

import io
import math
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import List, Optional

EMU = 36000.0           # 1 mm = 36000 EMU
NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
A, P = "{%s}" % NS["a"], "{%s}" % NS["p"]
PPT_MAX_MB = 50


class PptError(ValueError):
    pass


def _mm(v) -> float:
    return round(float(v) / EMU, 2)


def _slides(z: zipfile.ZipFile) -> List[str]:
    names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    return sorted(names, key=lambda n: int(re.findall(r"\d+", n)[-1]))


def _dash(sp) -> str:
    d = sp.find(f"./{P}spPr/{A}ln/{A}prstDash")
    return d.get("val") if d is not None else "solid"


def _fill(sp) -> Optional[str]:
    c = sp.find(f"./{P}spPr/{A}solidFill/{A}srgbClr")
    return c.get("val") if c is not None else None


def _text(sp) -> str:
    return "\n".join("".join(t.text or "" for t in para.iter(f"{A}t")) for para in sp.iter(f"{A}p")).strip()


def _xfrm(el, tag="spPr"):
    x = el.find(f"./{P}{tag}/{A}xfrm")
    if x is None:
        x = el.find(f"./{P}grpSpPr/{A}xfrm")
    if x is None:
        return None
    off, ext = x.find(f"{A}off"), x.find(f"{A}ext")
    if off is None or ext is None:
        return None
    return {"x": float(off.get("x", 0)), "y": float(off.get("y", 0)), "w": float(ext.get("cx", 0)),
            "h": float(ext.get("cy", 0)), "rot": float(x.get("rot", 0)) / 60000.0,
            "fh": x.get("flipH") == "1", "fv": x.get("flipV") == "1", "el": x}


def _shape(el, tr, out: list, warn: list) -> None:
    """도형 하나(EMU 좌표를 그룹 변환 tr로 슬라이드 좌표에 옮긴 뒤 mm)."""
    tag = el.tag.split("}")[1]
    if tag == "grpSp":
        g = _xfrm(el, "grpSpPr")
        sub = tr
        if g is not None:
            ch = g["el"]
            co, ce = ch.find(f"{A}chOff"), ch.find(f"{A}chExt")
            if co is not None and ce is not None and float(ce.get("cx", 0)) > 0 and float(ce.get("cy", 0)) > 0:
                sx, sy = g["w"] / float(ce.get("cx")), g["h"] / float(ce.get("cy"))
                cx0, cy0 = float(co.get("x", 0)), float(co.get("y", 0))
                gx, gy = g["x"], g["y"]
                sub = lambda X, Y, sx=sx, sy=sy, cx0=cx0, cy0=cy0, gx=gx, gy=gy: tr(gx + (X - cx0) * sx, gy + (Y - cy0) * sy)
        for c in el:
            _shape(c, sub, out, warn)
        return
    if tag not in ("sp", "cxnSp", "pic"):
        return
    f = _xfrm(el)
    if f is None:
        return
    x0, y0 = tr(f["x"], f["y"])
    x1, y1 = tr(f["x"] + f["w"], f["y"] + f["h"])
    x, y, w, h = _mm(x0), _mm(y0), _mm(x1 - x0), _mm(y1 - y0)
    cnv = el.find(f".//{P}cNvPr")
    sid = int(cnv.get("id", 0)) if cnv is not None and str(cnv.get("id", "")).isdigit() else len(out) + 1
    d = {"id": sid, "x": x, "y": y, "w": w, "h": h, "rot": round(f["rot"], 2)}
    txbox = el.find(f"./{P}nvSpPr/{P}cNvSpPr")
    txt = _text(el)
    prst = el.find(f"./{P}spPr/{A}prstGeom")
    cust = el.find(f"./{P}spPr/{A}custGeom")
    if tag == "pic":
        d.update(type="picture")
        warn.append("picture_ignored")
    elif tag == "cxnSp" or (prst is not None and prst.get("prst") in ("line", "straightConnector1")):
        ax, bx = (x + w, x) if f["fh"] else (x, x + w)
        ay, by = (y + h, y) if f["fv"] else (y, y + h)
        d = {"id": sid, "type": "line", "p0": [round(ax, 2), round(ay, 2)], "p1": [round(bx, 2), round(by, 2)], "dash": _dash(el)}
    elif txbox is not None and txbox.get("txBox") == "1" and txt:
        d.update(type="text", text=txt)
    elif cust is not None:
        path = cust.find(f".//{A}path")
        pw, ph = float(path.get("w", 0) or 0), float(path.get("h", 0) or 0)
        pts = []
        for pt in path.iter(f"{A}pt"):
            px = x + float(pt.get("x")) / pw * w if pw else x
            py = y + float(pt.get("y")) / ph * h if ph else y
            pts.append([round(px, 2), round(py, 2)])
        d.update(type="polygon", pts=pts, fill=_fill(el), dash=_dash(el))
    else:
        kind = prst.get("prst") if prst is not None else "rect"
        d.update(type="ellipse" if kind in ("ellipse", "flowChartConnector") else "rect", dash=_dash(el), fill=_fill(el))
        if kind not in ("rect", "ellipse", "flowChartConnector", "roundRect", "flowChartProcess"):
            d["prst"] = kind
        if txt:
            d["text"] = txt
    out.append(d)


def read_pptx(data: bytes) -> dict:
    """{slide_mm, shapes, warnings}. PPT가 아니거나 슬라이드가 없으면 PptError(필수 입력이 깨진 경우)."""
    if len(data) > PPT_MAX_MB * 1024 * 1024:
        raise PptError(f"PPT가 너무 큼: {len(data) / 1048576:.0f}MB > {PPT_MAX_MB}MB")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
    except Exception:   # noqa: BLE001 - 무엇이든 PPT가 아니면 같은 안내
        raise PptError("PPT(.pptx) 파일이 아님")
    sz = pres.find(f"{P}sldSz")
    slide_mm = [_mm(sz.get("cx")), _mm(sz.get("cy"))] if sz is not None else [254.0, 190.5]
    names = _slides(z)
    if not names:
        raise PptError("슬라이드가 없음")
    warn = []
    if len(names) > 1:
        warn.append(f"slides_{len(names)}_first_only")
    root = ET.fromstring(z.read(names[0]))
    tree = root.find(f"{P}cSld/{P}spTree")
    out: list = []
    for el in (tree if tree is not None else []):
        _shape(el, lambda X, Y: (X, Y), out, warn)
    if not out:
        warn.append("no_shapes")
    return {"slide_mm": slide_mm, "shapes": out, "warnings": sorted(set(warn))}


FONT_PATHS = ("C:/Windows/Fonts/malgun.ttf", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/System/Library/Fonts/AppleSDGothicNeo.ttc")


def korean_font(size: int):
    """한글이 나오는 글꼴(없으면 (기본 글꼴, False)). 그림 속 이름표가 깨지면 LLM이 못 읽으므로."""
    from PIL import ImageFont
    for fp in FONT_PATHS:
        try:
            return ImageFont.truetype(fp, size), True
        except Exception:   # noqa: BLE001
            continue
    return ImageFont.load_default(), False


def render_png(data: dict, px_per_mm: int = 6) -> bytes:
    """도형 목록 → PNG(LLM에 함께 보이는 보조 그림)."""
    from PIL import Image, ImageDraw
    W, H = (max(1, int(v * px_per_mm)) for v in data["slide_mm"])
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    font, _ = korean_font(14 * px_per_mm // 6)
    S = lambda p: (p[0] * px_per_mm, p[1] * px_per_mm)
    for d in data["shapes"]:
        t = d["type"]
        fill = ("#" + d["fill"]) if d.get("fill") else None
        if t in ("rect", "ellipse"):
            box = [S((d["x"], d["y"])), S((d["x"] + d["w"], d["y"] + d["h"]))]
            (dr.rectangle if t == "rect" else dr.ellipse)(box, outline="black", width=2, fill=fill)
            if d.get("text"):
                dr.text(S((d["x"] + 1, d["y"] + 1)), d["text"], fill="black", font=font)
        elif t == "polygon" and len(d["pts"]) >= 2:
            dr.polygon([S(p) for p in d["pts"]], outline="black", width=2, fill=fill)
        elif t == "line":
            a, b = S(d["p0"]), S(d["p1"])
            if d.get("dash", "solid") != "solid":
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                n = max(1, int(L / 12))
                for i in range(0, n, 2):
                    t0, t1 = i / n, min(1, (i + 1) / n)
                    dr.line([(a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                             (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)], fill="black", width=2)
            else:
                dr.line([a, b], fill="black", width=2)
        elif t == "text":
            dr.text(S((d["x"] + 1, d["y"] + 1)), d["text"], fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
