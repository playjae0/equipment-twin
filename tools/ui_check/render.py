"""UI 점검: 정적 HTML → PNG(WeasyPrint → PDF → pdftoppm)와 자동 측정(화면 글자 내부 표기·글자 대비).

python render.py <캡처 폴더> [--widths 1366,1920] [--themes light,dark]
WeasyPrint는 레포 의존성이 아니다(점검 도구 전용, 따로 설치한 venv에서 실행). 결과: <폴더>/png/*.png, metrics.json.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from weasyprint import CSS, HTML
from weasyprint.formatting_structure import boxes

# 브라우저 기본 단추·입력 모양 흉내(사용자 원천 스타일이라 페이지 CSS가 정하면 그쪽이 이김)
UA = ("button, select, input, textarea { color: #000; background: #efefef; border: 1px solid #767676; border-radius: 2px;"
      " font: inherit; width: auto; flex: 0 0 auto; display: inline-block; white-space: nowrap; padding: 1px 6px }"
      " input, textarea { background: #fff; white-space: normal } a { color: #0000ee }"
      " [data-input], [data-select] { display: inline-block; border: 1px solid #767676; background: #fff; padding: 1px 4px;"
      " white-space: nowrap; overflow: hidden; vertical-align: middle; line-height: 1.5; min-width: 4em; min-height: 1.5em }"
      " [data-input] .ph { color: var(--muted, #757575) } [data-select]::after { content: \" \\25BE\" }")
INTERNAL = re.compile(r"\b(MODEL_[A-Z]+|OUT_[A-Z_]+|LLM_UNSET|READ_[A-Z]+|S\d(?:~S\d)?(?= )|S\d{3}\.P\d+(?:\.\d+)?|ok|fail|running|none|"
                      r"third|first|models|box|purchased_\w+|photo_\w+|undefined|null|NaN|None|node_no_tag|tag_no_node|no_tag_table|\w+_missing)\b")


def _attr(attrs, name):
    m = re.search(r'\s%s="([^"]*)"' % name, attrs)
    return m.group(1) if m else None


def _input_span(m):
    attrs = m.group(1)
    if _attr(attrs, "type") in ("file", "hidden", "checkbox", "radio"):
        return m.group(0)
    val, ph = _attr(attrs, "value"), _attr(attrs, "placeholder")
    attrs = re.sub(r'\s(value|placeholder|size|type)="[^"]*"', "", attrs)
    inner = val if val else f'<span class="ph">{ph or ""}</span>'
    return f'<span data-input{attrs}>{inner}</span>'


def _select_span(m):
    opts = re.findall(r"<option([^>]*)>(.*?)</option>", m.group(2), flags=re.S)
    pick = next((t for a, t in opts if re.search(r"\sselected", a)), opts[0][1] if opts else "")
    return f'<span data-select{m.group(1)}>{pick}</span>'


def _css_form_sel(css):
    return re.sub(r"([^{}]+)\{", lambda m: re.sub(r"(?<![\w.#-])(input|select)(?![\w-])", r"[data-\1]", m.group(1)) + "{", css)


def _button_span(m):
    attrs = m.group(1)
    if re.search(r'class="', attrs):
        attrs = re.sub(r'class="', 'class="button ', attrs, count=1)
    else:
        attrs += ' class="button"'
    return f'<span role="button"{attrs}>{m.group(2)}</span>'


def _rgb(c):
    if c is None:
        return None
    try:
        r, g, b, a = (float(c.red), float(c.green), float(c.blue), float(c.alpha))
    except AttributeError:
        r, g, b = [float(v) for v in c.coordinates]
        a = float(c.alpha)
    return (r, g, b, a)


def _lum(c):
    f = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c[:3]]
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _blend(top, under):
    a = top[3]
    return tuple(top[i] * a + under[i] * (1 - a) for i in range(3)) + (1.0,)


def measure(doc) -> dict:
    texts, low = [], []

    def walk(b, bg):
        c = _rgb(b.style["background_color"]) if getattr(b, "style", None) is not None else None
        if c and c[3] > 0:
            bg = _blend(c, bg)
        if isinstance(b, boxes.TextBox):
            t = b.text.strip()
            if t:
                fg = _blend(_rgb(b.style["color"]), bg)
                k = _contrast(fg, bg)
                texts.append(t)
                if k < 4.5:
                    low.append({"text": t[:40], "ratio": round(k, 2)})
        for ch in getattr(b, "children", []) or []:
            walk(ch, bg)

    walk(doc.pages[0]._page_box, (1.0, 1.0, 1.0, 1.0))
    return {"texts": texts, "low_contrast": low}


def main(argv) -> int:
    folder = Path(argv[0])
    widths = [int(w) for w in (argv[argv.index("--widths") + 1] if "--widths" in argv else "1366,1920").split(",")]
    themes = (argv[argv.index("--themes") + 1] if "--themes" in argv else "light,dark").split(",")
    out = folder / "png"
    out.mkdir(exist_ok=True)
    metrics = {}
    for f in sorted(folder.glob("*.html")):
        src = f.read_text(encoding="utf-8")
        # WeasyPrint는 textarea를 한 줄로만 그린다: 브라우저처럼 여러 줄이 보이게 pre로 바꿔 그린다
        src = re.sub(r"<textarea([^>]*)>(.*?)</textarea>",
                     lambda m: f'<pre data-ta{m.group(1)} style="border:1px solid var(--btn-line, #888);padding:4px;margin:0;'
                               f'overflow:hidden;background:var(--input, #fff);font-size:12px">'
                               f'{m.group(2)}</pre>', src, flags=re.S)
        # WeasyPrint는 button 글자를 아래로 잘라 그린다(같은 CSS의 span은 바르게 그림): class "button"을 단 span으로 바꿔 그린다
        src = re.sub(r"<button([^>]*)>(.*?)</button>", _button_span, src, flags=re.S)
        # WeasyPrint는 input·select 상자를 글자보다 낮게 그려 글자 아래가 잘리고, input 값이 상자 밖으로 줄바꿈된다
        # (같은 CSS의 span은 바르게 그림). 보이는 값만 담은 span으로 바꾸고, 페이지 CSS의 input·select 선택자를 그 span에 옮긴다
        src = re.sub(r"<input([^>]*)>", _input_span, src)
        src = re.sub(r"<select([^>]*)>(.*?)</select>", _select_span, src, flags=re.S)
        src = re.sub(r"(<style[^>]*>)(.*?)(</style>)", lambda m: m.group(1) + _css_form_sel(m.group(2)) + m.group(3), src, flags=re.S)
        for th in themes:
            html = src if th == "light" else src.replace("<html", '<html data-theme="dark"', 1)
            for w in widths:
                h = round(w * 9 / 16)
                page = CSS(string=f"@page {{ size: {w}px {h}px; margin: 0 }} html, body {{ height: {h}px; overflow: hidden }}")
                doc = HTML(string=html, base_url=str(f)).render(stylesheets=[CSS(string=UA), page])
                m = measure(doc)
                name = f"{f.stem}.{th}.{w}"
                pdf = out / f"{name}.pdf"
                doc.write_pdf(str(pdf))
                subprocess.run(["pdftoppm", "-png", "-r", "96", "-singlefile", "-f", "1", str(pdf), str(out / name)], check=True)
                pdf.unlink()
                internal = sorted({x.group(0) for t in m["texts"] for x in INTERNAL.finditer(t)})
                metrics[name] = {"internal_terms": internal, "low_contrast": m["low_contrast"][:20],
                                 "low_contrast_n": len(m["low_contrast"]), "text_n": len(m["texts"])}
    (folder / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"shots": len(metrics), "internal_terms": sorted({t for v in metrics.values() for t in v["internal_terms"]}),
                      "low_contrast_shots": sum(1 for v in metrics.values() if v["low_contrast_n"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
