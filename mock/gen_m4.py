"""M4 단품 도면(R17): 부품 하나만 그린 도면. 풍선·부품표·반복이 없다(단품 도면이 원래 그렇다).

seed % 4 로 종류를 고른다.
0 칼날(blade)     prism Z, 얇은 판 + 비스듬한 날 끝 + 구멍 2, 뷰 2(정면·평면)
1 블록(block)     prism X, 계단 단면, 뷰 3
2 축(shaft)       lathe X, 계단 3단, 뷰 2(정면·우측면)
3 브래킷(bracket) hull, 측면 L + 정면 구멍 2, 뷰 3
표제란 제목은 PART·DETAIL 같은 열쇠말을 넣지 않는다(실도면 칼날 도면과 같은 조건). 칼날은 한글 제목도 섞는다.
"""
from __future__ import annotations

import random

from eqtwin.geom.parts import circle_poly
from eqtwin.spec.schema import Equipment, EquipmentSpec, Shape, Unit

from .common import Design, PartInfo, SheetDef, r10

KINDS = ("blade", "block", "shaft", "bracket")


def _r(pts):
    return [[round(float(a), 3), round(float(b), 3)] for a, b in pts]


def kind_of(seed: int) -> str:
    return KINDS[seed % len(KINDS)]


def build(seed: int) -> Design:
    rng = random.Random(f"m4-{seed}")
    kind = kind_of(seed)
    eq_id = f"M4-{seed:04d}"
    if kind == "blade":
        L = r10(rng.uniform(180, 320))
        W = r10(rng.uniform(40, 70))
        T = float(rng.choice([3, 4, 5, 6]))
        tip = r10(W * rng.uniform(0.8, 1.4))
        hr = float(rng.choice([4, 5]))
        outer = [(0, 0), (L, 0), (L - tip, W), (0, W)]
        holes = [circle_poly(x, W / 2, hr) for x in (W * 0.5, W * 0.5 + r10(L * 0.25))]
        shape = Shape(kind="prism", params={"axis": "Z", "length": T, "outer": _r(outer),
                                            "holes": [_r(h) for h in holes]})
        title = "칼날" if (seed // 4) % 2 == 0 else "CUTTER BLADE"
        name, views = "CUTTER BLADE", ["front", "top"]
    elif kind == "block":
        L = r10(rng.uniform(80, 160))
        W = r10(rng.uniform(60, 100))
        H = r10(rng.uniform(50, 90))
        sw = r10(W * rng.uniform(0.35, 0.55))
        sh = r10(H * rng.uniform(0.35, 0.55))
        outer = [(0, 0), (W, 0), (W, H - sh), (W - sw, H - sh), (W - sw, H), (0, H)]
        shape = Shape(kind="prism", params={"axis": "X", "length": L, "outer": _r(outer), "holes": []})
        title, name, views = "MOUNTING BLOCK", "MOUNTING BLOCK", ["front", "top", "side_right"]
    elif kind == "shaft":
        r1 = float(rng.choice([10, 12, 15]))
        r2 = r1 + float(rng.choice([5, 8, 10]))
        a = r10(rng.uniform(30, 60))
        b = a + r10(rng.uniform(100, 200))
        Lx = b + r10(rng.uniform(30, 60))
        prof = [(0, r1), (a, r1), (a, r2), (b, r2), (b, r1), (Lx, r1)]
        shape = Shape(kind="lathe", params={"axis": "X", "length": Lx, "profile": _r(prof)})
        title, name, views = "DRIVE SHAFT", "DRIVE SHAFT", ["front", "side_right"]
    else:
        bl = r10(rng.uniform(70, 110))
        bd = r10(rng.uniform(50, 70))
        bh = r10(rng.uniform(70, 100))
        tk = float(rng.choice([8, 10, 12]))
        br = float(rng.choice([5, 6.5]))
        zh = round(tk + (bh - tk) * 0.6, 1)
        yf = round((tk + bd) / 2, 1)
        vws = {
            "side_right": {"outer": _r([(0, 0), (bd, 0), (bd, tk), (tk, tk), (tk, bh), (0, bh)]), "holes": []},
            "front": {"outer": _r([(0, 0), (bl, 0), (bl, bh), (0, bh)]),
                      "holes": [_r(circle_poly(bl * 0.25, zh, br)), _r(circle_poly(bl * 0.75, zh, br))]},
            "top": {"outer": _r([(0, 0), (bl, 0), (bl, bd), (0, bd)]),
                    "holes": [_r(circle_poly(bl * 0.25, yf, br)), _r(circle_poly(bl * 0.75, yf, br))]},
        }
        shape = Shape(kind="hull", params={"size": [bl, bd, bh], "views": vws})
        title, name, views = "SENSOR BRACKET", "SENSOR BRACKET", ["front", "top", "side_right"]
    u = Unit(id="U01", name=name, function_class="other", shape=shape, bom_items=["1"])
    no = f"{eq_id}-001"
    spec = EquipmentSpec(equipment=Equipment(id=eq_id, name=name, drawing_refs=[no]), units=[u])
    parts = {"U01": PartInfo(item="1", part_no=f"{eq_id}-P01", name=name, material="SS400")}
    sheets = [SheetDef(no, title, "part", None, views)]
    return Design(kind="m4", seed=seed, spec=spec, parts=parts, sheets=sheets, scale_text="1:1")
