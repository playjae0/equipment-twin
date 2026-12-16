"""mock 도면을 PNG로 그려 눈으로 확인한다(문서 캡처용). 사용: python -m mock.render <묶음 폴더> <출력 폴더>"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
from ezdxf.addons.drawing import matplotlib as dxf_mpl


def render_bundle_png(bundle: Path, out: Path, dpi: int = 110) -> list:
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for f in sorted(Path(bundle).glob("*.dxf")):
        target = out / f"{Path(bundle).name}_{f.stem}.png"
        dxf_mpl.qsave(ezdxf.readfile(f).modelspace(), str(target), bg="#FFFFFF", dpi=dpi)
        made.append(target)
    return made


if __name__ == "__main__":
    for p in render_bundle_png(Path(sys.argv[1]), Path(sys.argv[2])):
        print(p)
