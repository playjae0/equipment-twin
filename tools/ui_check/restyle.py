"""캡처 HTML의 CSS만 지금 style.css로 바꾼다(화면 흐름은 그대로, CSS만 고친 회차의 재렌더용). python restyle.py <바퀴 폴더>"""
import re
import sys
from pathlib import Path

css = (Path(__file__).resolve().parents[2] / "eqtwin/ui/static/style.css").read_text(encoding="utf-8")
for f in Path(sys.argv[1]).glob("*/*.html"):
    h = f.read_text(encoding="utf-8")
    h = re.sub(r"<style>.*?</style>", lambda m: "<style>\n" + css + "\n</style>", h, count=1, flags=re.S)
    h = h.replace('style="width:100%;height:100%;object-fit:contain"',
                  'style="position:absolute;inset:0;width:100%;height:100%;object-fit:contain"')
    f.write_text(h, encoding="utf-8")
