"""배치도(layout) mock 도면 1장(R18 성능 점검·R19 에이전트 시험용).

공장 바닥 평면: 기둥 격자선(A·B·C… / 1·2·3… 기호), 설비 외곽 사각형 여러 개(설비 번호·이름 글자),
통로 표시, 도곽·표제란. 설비 자체의 형상은 그리지 않는다(배치도는 설비 위치만 준다).

정답(truth): sheet_type = layout, 설비 칸(tag, bbox 도면 좌표, rot 0/90)
같은 seed면 같은 바이트(ezdxf 고정 메타·실수 정규화).
"""
from __future__ import annotations

import io
import random
from typing import Dict, List, Tuple

import ezdxf

from .build import _fix_class_order, _normalize_floats

NAMES = ["GANTRY TRANSFER", "CONVEYOR LINE", "PRESS STATION", "WINDING M/C", "STACKER", "INSPECTION",
         "BUFFER", "PACKING"]


def layout_sheet(seed: int) -> Tuple[str, Dict]:
    """(DXF 글자, 정답) 돌려준다. 정답 bbox는 도면 좌표(mm)."""
    rng = random.Random(f"layout-{seed}")
    nx, ny = rng.choice([4, 5, 6]), rng.choice([3, 4])
    pitch = float(rng.choice([6000, 8000]))
    w, h = (nx - 1) * pitch, (ny - 1) * pitch
    m = pitch * 0.6
    old = ezdxf.options.write_fixed_meta_data_for_testing
    ezdxf.options.write_fixed_meta_data_for_testing = True
    try:
        doc = ezdxf.new("R2018")
        msp = doc.modelspace()
        for name in ("GRID", "EQUIP", "TXT", "FRAME", "AISLE"):
            doc.layers.add(name)
        # 기둥 격자선 + 기호
        r = pitch * 0.06
        for i in range(nx):
            x = i * pitch
            msp.add_line((x, -m * 0.5), (x, h + m * 0.5), dxfattribs={"layer": "GRID"})
            msp.add_circle((x, h + m * 0.5 + r), r, dxfattribs={"layer": "GRID"})
            msp.add_text(chr(65 + i), height=r, dxfattribs={"layer": "TXT"}).set_placement((x - r * 0.35, h + m * 0.5 + r * 0.6))
        for j in range(ny):
            y = j * pitch
            msp.add_line((-m * 0.5, y), (w + m * 0.5, y), dxfattribs={"layer": "GRID"})
            msp.add_circle((-m * 0.5 - r, y), r, dxfattribs={"layer": "GRID"})
            msp.add_text(str(j + 1), height=r, dxfattribs={"layer": "TXT"}).set_placement((-m * 0.5 - r * 1.3, y - r * 0.4))
        # 통로(가로 한 줄)
        ay = pitch * rng.randint(1, ny - 2) if ny > 2 else pitch * 0.5
        aw = pitch * 0.35
        for yy in (ay - aw / 2, ay + aw / 2):
            msp.add_line((0, yy), (w, yy), dxfattribs={"layer": "AISLE", "linetype": "CONTINUOUS"})
        msp.add_text("AISLE", height=r * 0.8, dxfattribs={"layer": "TXT"}).set_placement((pitch * 0.2, ay - r * 0.3))
        # 설비 칸: 통로 위·아래 칸에 겹치지 않게 놓는다
        n_eq = rng.randint(3, min(6, (nx - 1) * 2))
        names = rng.sample(NAMES, n_eq)
        cells = [(i, side) for i in range(nx - 1) for side in (-1, 1)]
        rng.shuffle(cells)
        equips: List[Dict] = []
        for k, (ci, side) in enumerate(cells[:n_eq]):
            ex = r10(rng.uniform(0.35, 0.7) * pitch)
            ey = r10(rng.uniform(0.25, 0.45) * pitch)
            rot = rng.choice([0, 90])
            if rot == 90:
                ex, ey = ey, ex
            cx = ci * pitch + pitch / 2
            cy = ay + side * (aw / 2 + ey / 2 + pitch * 0.08)
            x0, y0, x1, y1 = cx - ex / 2, cy - ey / 2, cx + ex / 2, cy + ey / 2
            msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": "EQUIP"})
            tag = f"EQ-{101 + k}"
            th = min(ex, ey) * 0.12
            msp.add_text(tag, height=th, dxfattribs={"layer": "TXT"}).set_placement((x0 + th, y1 - th * 1.6))
            msp.add_text(names[k], height=th * 0.7, dxfattribs={"layer": "TXT"}).set_placement((x0 + th, y1 - th * 3.0))
            equips.append({"tag": tag, "name": names[k], "bbox": [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)],
                           "rot": rot})
        # 도곽·표제란
        fx0, fy0, fx1, fy1 = -m * 1.4, -m * 1.2, w + m * 1.4, h + m * 1.6
        msp.add_lwpolyline([(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)], close=True, dxfattribs={"layer": "FRAME"})
        tb = pitch * 0.12
        for i, s in enumerate(["PLANT LAYOUT", f"LAYOUT-{seed:04d}", "SCALE 1:200"]):
            msp.add_text(s, height=tb * (1.0 if i == 0 else 0.7), dxfattribs={"layer": "TXT"}).set_placement(
                (fx1 - pitch * 1.6, fy0 + tb * (3.2 - i * 1.2)))
        _fix_class_order(doc)
        buf = io.StringIO()
        doc.write(buf)
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = old
    truth = {"sheet_type": "layout", "drawing_no": f"LAYOUT-{seed:04d}", "grid": {"nx": nx, "ny": ny, "pitch": pitch},
             "equipment": equips}
    return _normalize_floats(buf.getvalue()), truth


def r10(v: float) -> float:
    return float(round(v / 10.0) * 10)
