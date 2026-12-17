"""M3 부품 이송 모듈: 상자로는 안 되는 부품만 모은 가짜 설비(R14, 형상 개선 시험용).

U01 베이스 플레이트   prism Z, 모서리 구멍 4
U02 리니어 레일       prism X, 계단 단면
U03 캐리지            prism X, 아래 홈(ㄷ자 단면), X 이송 관절
U04 슬라이드 테이블   hull, 정면 단차 + 평면 모서리 홈
U05 L 브래킷          hull, 측면 L + 정면 구멍 2 + 평면(플랜지) 구멍 2
U06 서보 모터         lathe X, 계단 3단
U07 롤러              lathe Y, 축 끝 2단
U08 거싯 ×2           prism X, 삼각형(기운 변), 반복
U09 센서              cylinder Z (회귀: 원기둥)
U10 커버              box (회귀: 상자)
"""
from __future__ import annotations

import random

from eqtwin.geom.parts import circle_poly
from eqtwin.spec.schema import Attach, Equipment, EquipmentSpec, Joint, Repeat, Shape, Unit

from .common import Design, PartInfo, SheetDef, r10


def _r(pts):
    return [[round(float(a), 3), round(float(b), 3)] for a, b in pts]


def build(seed: int) -> Design:
    rng = random.Random(f"m3-{seed}")
    eq_id = f"M3-{seed:04d}"
    L = r10(rng.uniform(900, 1300))
    W = r10(rng.uniform(500, 700))
    T = float(rng.choice([20, 25, 30]))
    hr = float(rng.choice([9, 11]))
    hi = 40.0
    # 레일
    rw = float(rng.choice([20, 25, 30]))
    rh = float(rng.choice([24, 28, 32]))
    h1 = float(round(rh * 0.4))
    st = 4.0
    x0, x1 = 230.0, L - 180.0
    Lr = x1 - x0
    rail = [(0, 0), (rw, 0), (rw, h1), (rw - st, h1), (rw - st, rh), (st, rh), (st, h1), (0, h1)]
    # 캐리지 (ㄷ자 단면, 홈이 레일을 감쌈)
    cl = r10(rng.uniform(120, 180))
    wing = float(rng.choice([25, 30, 35]))
    cw = rw + 2 * wing
    ch = float(rng.choice([36, 40, 44]))
    sa, sb = wing - 2, wing + rw + 2
    sh = rh - h1 - 2
    carriage = [(0, 0), (sa, 0), (sa, sh), (sb, sh), (sb, 0), (cw, 0), (cw, ch), (0, ch)]
    # 슬라이드 테이블
    tl = cl + r10(rng.uniform(40, 80))
    tw = cw + r10(rng.uniform(50, 80))
    th1 = float(rng.choice([15, 18, 20]))
    th = th1 + float(rng.choice([12, 15, 20]))
    xb = r10(tl * rng.uniform(0.5, 0.7))
    nx, ny = r10(tl * 0.25), r10(tw * 0.3)
    table_views = {
        "front": {"outer": _r([(0, 0), (tl, 0), (tl, th1), (xb, th1), (xb, th), (0, th)]), "holes": []},
        "top": {"outer": _r([(0, 0), (tl - nx, 0), (tl - nx, ny), (tl, ny), (tl, tw), (0, tw)]), "holes": []},
    }
    # L 브래킷
    bl = r10(rng.uniform(70, 100))
    bd = r10(rng.uniform(50, 70))
    bh = r10(rng.uniform(70, 100))
    tk = float(rng.choice([8, 10, 12]))
    br = float(rng.choice([5, 6.5]))
    zh = round(tk + (bh - tk) * 0.6, 1)
    yf = round((tk + bd) / 2, 1)
    bracket_views = {
        "side_right": {"outer": _r([(0, 0), (bd, 0), (bd, tk), (tk, tk), (tk, bh), (0, bh)]), "holes": []},
        "front": {"outer": _r([(0, 0), (bl, 0), (bl, bh), (0, bh)]),
                  "holes": [_r(circle_poly(bl * 0.25, zh, br)), _r(circle_poly(bl * 0.75, zh, br))]},
        "top": {"outer": _r([(0, 0), (bl, 0), (bl, bd), (0, bd)]),
                "holes": [_r(circle_poly(bl * 0.25, yf, br)), _r(circle_poly(bl * 0.75, yf, br))]},
    }
    # 서보 모터 (X축)
    mr = float(rng.choice([40, 45, 50]))
    mc = mr - float(rng.choice([10, 15]))
    ms = float(rng.choice([10, 12, 14]))
    mlb = r10(rng.uniform(110, 140))
    motor = [(0, mc), (20, mc), (20, mr), (20 + mlb, mr), (20 + mlb, ms), (50 + mlb, ms)]
    # 롤러 (Y축)
    rr = float(rng.choice([30, 35, 40]))
    rs, es = 10.0, 20.0
    lr = r10(rng.uniform(160, 240))
    roller = [(0, rs), (es, rs), (es, rr), (es + lr, rr), (es + lr, rs), (2 * es + lr, rs)]
    # 거싯
    ga = r10(rng.uniform(60, 90))
    gb = r10(rng.uniform(80, 120))
    gt = 10.0
    ct = 10.0
    cover_h = r10(rng.uniform(200, 300))

    U = [
        Unit(id="U01", name="BASE PLATE", function_class="frame",
             shape=Shape(kind="prism", params={
                 "axis": "Z", "length": T, "outer": _r([(0, 0), (L, 0), (L, W), (0, W)]),
                 "holes": [_r(circle_poly(x, y, hr)) for x, y in ((hi, hi), (L - hi, hi), (L - hi, W - hi), (hi, W - hi))]})),
        Unit(id="U02", name="LINEAR RAIL", function_class="frame", parent="U01",
             attach=Attach(pos=(x0, W / 2 - rw / 2, T)),
             shape=Shape(kind="prism", params={"axis": "X", "length": Lr, "outer": _r(rail), "holes": []})),
        Unit(id="U03", name="CARRIAGE", function_class="linear_axis", parent="U02",
             attach=Attach(pos=(40.0, -wing, h1 + 2)),
             shape=Shape(kind="prism", params={"axis": "X", "length": cl, "outer": _r(carriage), "holes": []}),
             joint=Joint(type="prismatic", axis=(1.0, 0.0, 0.0), range=(0.0, Lr - cl - 80.0), home=0.0)),
        Unit(id="U04", name="SLIDE TABLE", function_class="station", parent="U03",
             attach=Attach(pos=(-(tl - cl) / 2, -(tw - cw) / 2, ch)),
             shape=Shape(kind="hull", params={"size": [tl, tw, th], "views": table_views})),
        Unit(id="U05", name="L BRACKET", function_class="frame", parent="U04",
             attach=Attach(pos=(10.0, tw - bd - 10.0, th)),
             shape=Shape(kind="hull", params={"size": [bl, bd, bh], "views": bracket_views})),
        Unit(id="U06", name="SERVO MOTOR", function_class="other", parent="U01",
             attach=Attach(pos=(30.0, W / 2 - mr, T)),
             shape=Shape(kind="lathe", params={"axis": "X", "length": 50 + mlb, "profile": _r(motor)})),
        Unit(id="U07", name="ROLLER", function_class="conveyor", parent="U01",
             attach=Attach(pos=(L - 40 - 2 * rr, (W - (2 * es + lr)) / 2, T)),
             shape=Shape(kind="lathe", params={"axis": "Y", "length": 2 * es + lr, "profile": _r(roller)})),
        Unit(id="U08", name="GUSSET", function_class="frame", parent="U01",
             attach=Attach(pos=(100.0, W - ct - ga, T)),
             shape=Shape(kind="prism", params={"axis": "X", "length": gt,
                                               "outer": _r([(0, 0), (ga, 0), (ga, gb)]), "holes": []}),
             repeat=Repeat(count=2, pitch=(L - 200.0 - gt, 0.0, 0.0))),
        Unit(id="U09", name="PROXIMITY SENSOR", function_class="other", parent="U01",
             attach=Attach(pos=(L / 2, 60.0, T)),
             shape=Shape(kind="cylinder", params={"radius": 12.0, "height": 60.0, "axis": "Z"})),
        Unit(id="U10", name="REAR COVER", function_class="cover", parent="U01",
             attach=Attach(pos=(50.0, W - ct, T)),
             shape=Shape(kind="box", params={"size": [L - 100.0, ct, cover_h]})),
    ]
    for i, u in enumerate(U, start=1):
        u.bom_items = [str(i)]
    ga_no, a1 = f"{eq_id}-001", f"{eq_id}-002"
    spec = EquipmentSpec(equipment=Equipment(id=eq_id, name="PART TRANSFER MODULE", drawing_refs=[ga_no, a1]),
                         units=U)
    mat = {"U01": "SS400", "U02": "SUJ2", "U03": "SUJ2", "U04": "AL6061", "U05": "SS400", "U07": "SUS304",
           "U08": "SS400", "U10": "SPCC"}
    parts = {u.id: PartInfo(item=str(i), part_no=f"{eq_id}-P{i:02d}", name=u.name, material=mat.get(u.id, ""))
             for i, u in enumerate(U, start=1)}
    parts["U08"].qty = 2
    parts["U06"].spec = f"SV-{int(mr * 2)}"
    parts["U06"].maker = "MAKER-M"
    parts["U06"].standard = True
    parts["U09"].spec = "PRX-M24"
    parts["U09"].maker = "MAKER-S"
    parts["U09"].standard = True
    sheets = [
        SheetDef(ga_no, "PART TRANSFER GA", "ga", None, ["front", "top", "side_right"], refs={"U03": a1}),
        SheetDef(a1, "CARRIAGE ASSY", "assembly", "U03", ["front", "top", "side_right"]),
    ]
    return Design(kind="m3", seed=seed, spec=spec, parts=parts, sheets=sheets)
