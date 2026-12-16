"""M1 직교 로봇 이송 설비: 베이스 프레임, X 갠트리(prismatic), Y 캐리지, Z 수직축, 그리퍼, 커버, 제어함."""
from __future__ import annotations

import random

from eqtwin.spec.schema import (Attach, Equipment, EquipmentSpec, Joint, Shape, Unit)

from .common import Design, PartInfo, SheetDef, r10


def build(seed: int) -> Design:
    rng = random.Random(f"m1-{seed}")
    eq_id = f"M1-{seed:04d}"
    L = r10(rng.uniform(1600, 2400))
    W = r10(rng.uniform(800, 1200))
    H = r10(rng.uniform(700, 900))
    leg_h = r10(rng.uniform(700, 900))
    gbw = r10(rng.uniform(150, 200))          # 갠트리 빔 폭(X)
    beam_h = 120.0
    cw, cd, ch = 220.0, 200.0, 160.0           # 캐리지
    zl = r10(rng.uniform(500, 600))            # Z축 길이
    gr = float(rng.choice([35, 40, 45, 50, 55]))   # 그리퍼 반지름
    gh = r10(rng.uniform(80, 120))
    zs = r10(min(300.0, (leg_h + beam_h + ch - zl - gh) * 0.6))
    cover_h = r10(rng.uniform(300, 500))
    cab_h = r10(rng.uniform(1600, 1800))

    U = []
    U.append(Unit(id="U01", name="BASE FRAME", function_class="frame",
                  shape=Shape(kind="box", params={"size": [L, W, H]})))
    U.append(Unit(id="U02", name="X GANTRY BEAM", function_class="linear_axis", parent="U01",
                  attach=Attach(pos=(0.0, 0.0, H + leg_h)),
                  shape=Shape(kind="box", params={"size": [gbw, W, beam_h]}),
                  joint=Joint(type="prismatic", axis=(1.0, 0.0, 0.0), range=(0.0, L - gbw), home=0.0)))
    U.append(Unit(id="U03", name="GANTRY LEG L", function_class="frame", parent="U02",
                  attach=Attach(pos=(0.0, 0.0, -leg_h)),
                  shape=Shape(kind="box", params={"size": [gbw, 80.0, leg_h]})))
    U.append(Unit(id="U04", name="GANTRY LEG R", function_class="frame", parent="U02",
                  attach=Attach(pos=(0.0, W - 80.0, -leg_h)),
                  shape=Shape(kind="box", params={"size": [gbw, 80.0, leg_h]})))
    U.append(Unit(id="U05", name="Y CARRIAGE", function_class="linear_axis", parent="U02",
                  attach=Attach(pos=(-(cw - gbw) / 2.0, 0.0, beam_h)),
                  shape=Shape(kind="box", params={"size": [cw, cd, ch]}),
                  joint=Joint(type="prismatic", axis=(0.0, 1.0, 0.0), range=(0.0, W - cd - 100.0), home=0.0)))
    U.append(Unit(id="U06", name="Z AXIS", function_class="linear_axis", parent="U05",
                  attach=Attach(pos=((cw - 100.0) / 2.0, cd, ch - zl)),
                  shape=Shape(kind="box", params={"size": [100.0, 100.0, zl]}),
                  joint=Joint(type="prismatic", axis=(0.0, 0.0, 1.0), range=(-zs, 0.0), home=0.0)))
    U.append(Unit(id="U07", name="GRIPPER", function_class="gripper", parent="U06",
                  attach=Attach(pos=(50.0, 50.0, -gh)),
                  shape=Shape(kind="cylinder", params={"radius": gr, "height": gh, "axis": "Z"})))
    U.append(Unit(id="U08", name="SAFETY COVER", function_class="cover", parent="U01",
                  attach=Attach(pos=(0.0, W, H)),
                  shape=Shape(kind="box", params={"size": [L, 20.0, cover_h]})))
    U.append(Unit(id="U09", name="CONTROL CABINET", function_class="cabinet", parent="U01",
                  attach=Attach(pos=(L + 150.0, 0.0, 0.0)),
                  shape=Shape(kind="box", params={"size": [600.0, 400.0, cab_h]})))
    for i, u in enumerate(U, start=1):
        u.bom_items = [str(i)]

    ga, a1, a2 = f"{eq_id}-001", f"{eq_id}-002", f"{eq_id}-003"
    spec = EquipmentSpec(equipment=Equipment(id=eq_id, name="GANTRY TRANSFER UNIT", drawing_refs=[ga, a1, a2]),
                         units=U)
    mat = {"U01": "SS400", "U02": "AL6061", "U03": "SS400", "U04": "SS400", "U05": "AL6061",
           "U06": "AL6061", "U08": "PC", "U09": "SPCC"}
    parts = {}
    for i, u in enumerate(U, start=1):
        parts[u.id] = PartInfo(item=str(i), part_no=f"{eq_id}-P{i:02d}", name=u.name, material=mat.get(u.id, ""))
    parts["U07"].spec = f"GRP-{int(gr * 2)}"
    parts["U07"].maker = "MAKER-A"
    parts["U07"].standard = True
    parts["U09"].spec = "600x400x%d" % cab_h
    sheets = [
        SheetDef(ga, "GANTRY TRANSFER GA", "ga", None, ["front", "top", "side_right"], refs={"U02": a1, "U06": a2}),
        SheetDef(a1, "X GANTRY ASSY", "assembly", "U02", ["front", "side_right"], refs={"U06": a2}),
        SheetDef(a2, "Z AXIS ASSY", "assembly", "U06", ["front", "side_right"]),
    ]
    return Design(kind="m1", seed=seed, spec=spec, parts=parts, sheets=sheets)
