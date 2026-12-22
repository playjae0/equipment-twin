"""특징 단위 채점(계획서 09 v4 8절 R28, 보고서 기록용·게이트 아님).

정답 모델마다 특징(구멍·장공·모따기·키홈·포켓 등)이 차지하는 탐침 상자를 둔다(외곽 최소점 = 원점 좌표).
상자 안 재료 부피가 정답과 같으면(차이 ≤ 특징 크기의 15%) 그 특징을 재현한 것으로 센다.
"""
from __future__ import annotations

import math
from typing import Dict, List

import cadquery as cq

Box = List[float]


def _bolt(cx, cy, rr, r, z0, z1, n=6, a0=0.0) -> List[Box]:
    out = []
    for k in range(n):
        a = math.radians(a0 + 360.0 * k / n)
        x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
        out.append([x - r, y - r, z0, x + r, y + r, z1])
    return out


FEATURES: Dict[str, List[dict]] = {
    "m01_l_bracket": [{"kind": "hole", "box": [16, 26, 0, 24, 34, 3]}, {"kind": "hole", "box": [56, 26, 0, 64, 34, 3]},
                      {"kind": "slot", "box": [28, 0, 21, 52, 3, 29]}],
    "m03_u_channel": [{"kind": "pocket", "box": [0, 5, 5, 100, 45, 40]}],
    "m04_stepped_shaft": [{"kind": "chamfer", "box": [0, 0, 0, 1, 30, 30]}, {"kind": "chamfer", "box": [119, 7, 7, 120, 23, 23]},
                          {"kind": "keyway", "box": [55, 12.5, 22, 75, 17.5, 26]}],
    "m05_pocket_plate": [{"kind": "pocket", "box": [15, 15, 7, 65, 45, 15]}, {"kind": "slot", "box": [87, 25, 0, 97, 55, 15]}],
    "m06_blind_hole_block": [{"kind": "hole", "box": [10, 15, 15, 20, 25, 30]}, {"kind": "hole", "box": [40, 15, 15, 50, 25, 30]},
                             {"kind": "hole", "box": [27, 0, 12, 33, 40, 18]}],
    "m07_flange": [{"kind": "hole", "box": [45, 45, 0, 75, 75, 40]}] +
                  [{"kind": "hole", "box": b} for b in _bolt(60, 60, 45, 5, 0, 15)],
    "m08_pipe_fitting": [{"kind": "hole", "box": [20, 0, 20, 50, 80, 50]}] +
                        [{"kind": "hole", "box": [x - 4, y0, z - 4, x + 4, y0 + 8, z + 4]}
                         for x, z in ((60, 35), (10, 35), (35, 60), (35, 10)) for y0 in (0, 72)],
    "m09_rib_bracket": [{"kind": "rib", "box": [36, 8, 8, 44, 50, 50]},
                        {"kind": "hole", "box": [10.5, 35.5, 0, 19.5, 44.5, 8]}, {"kind": "hole", "box": [60.5, 35.5, 0, 69.5, 44.5, 8]}],
    "m10_slope_block": [{"kind": "slope", "box": [50, 0, 20, 80, 50, 40]}],
    "m11_step_support": [{"kind": "hole", "box": [10, 20, 0, 20, 30, 60]}, {"kind": "hole", "box": [70, 20, 0, 80, 30, 20]}],
    "m12_guide_rail": [{"kind": "slot", "box": [0, 12, 20, 200, 28, 30]}] +
                      [{"kind": "hole", "box": [x - 3.3, 16.7, 0, x + 3.3, 23.3, 30]} for x in (30, 100, 170)] +
                      [{"kind": "counterbore", "box": [x - 5.5, 14.5, 0, x + 5.5, 25.5, 6.5]} for x in (30, 100, 170)],
    "m13_bearing_housing": [{"kind": "hole", "box": [30, 0, 12, 70, 60, 52]}, {"kind": "counterbore", "box": [24, 0, 6, 76, 8, 58]},
                            {"kind": "hole", "box": [6.5, 24.5, 0, 17.5, 35.5, 12]}, {"kind": "hole", "box": [82.5, 24.5, 0, 93.5, 35.5, 12]}],
    "m14_cone_nozzle": [{"kind": "hole", "box": [16, 16, 0, 24, 24, 60]}],
    "m15_tab_cover": [{"kind": "hole", "box": [4.5, 32, 0, 10.5, 38, 3]}, {"kind": "hole", "box": [119.5, 32, 0, 125.5, 38, 3]},
                      {"kind": "pocket", "box": [45, 20, 0, 85, 50, 3]},
                      {"kind": "tab", "box": [0, 25, 0, 15, 45, 3]}, {"kind": "tab", "box": [115, 25, 0, 130, 45, 3]}],
}


def _in_box(shape, b: Box) -> float:
    box = cq.Solid.makeBox(b[3] - b[0], b[4] - b[1], b[5] - b[2], cq.Vector(b[0], b[1], b[2]))
    try:
        return shape.intersect(box).Volume()
    except Exception:   # noqa: BLE001
        return float("nan")


def feature_recall(model: str, truth, cand) -> dict:
    """정답·후보(둘 다 외곽 최소점 = 원점) → {kind: [맞음, 전체]}, 항목별 표."""
    feats = FEATURES.get(model, [])
    rows, by = [], {}
    for f in feats:
        b = f["box"]
        vb = (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2])
        t, c = _in_box(truth, b), _in_box(cand, b)
        size = max(min(t, vb - t), 1e-6)
        ok = not math.isnan(c) and abs(c - t) <= 0.15 * size
        rows.append({"kind": f["kind"], "ok": ok, "truth": round(t, 3), "model": round(c, 3)})
        k = by.setdefault(f["kind"], [0, 0])
        k[0] += ok
        k[1] += 1
    return {"by_kind": by, "rows": rows}
