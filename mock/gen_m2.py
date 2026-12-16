"""M2 컨베이어+스테이션 설비: 컨베이어 베드, 롤러 반복, 스테이션 3개(반복), 스토퍼 실린더(prismatic),
테이블 베이스, 회전 테이블(revolute), 제어함."""
from __future__ import annotations

import random

from eqtwin.spec.schema import (Attach, Equipment, EquipmentSpec, Joint, Repeat, Shape, Unit)

from .common import Design, PartInfo, SheetDef, r10


def build(seed: int) -> Design:
    rng = random.Random(f"m2-{seed}")
    eq_id = f"M2-{seed:04d}"
    L = float(rng.choice(range(2000, 3001, 100)))
    W = r10(rng.uniform(500, 700))
    H = r10(rng.uniform(750, 850))
    rr = float(rng.choice([25, 30, 35]))
    pitch = float(rng.choice([100, 125, 150]))
    n_roll = int((L - 200) // pitch) + 1
    sw = r10(rng.uniform(300, 400))
    sd = r10(rng.uniform(350, 450))
    sh = r10(rng.uniform(900, 1100))
    sp = r10((L - 400 - sw) / 2.0)
    cr = float(rng.choice([16, 20, 25]))
    chh = r10(rng.uniform(100, 140))
    cst = r10(rng.uniform(20, 40))
    R = r10(rng.uniform(150, 250))
    th = r10(rng.uniform(60, 100))

    U = [
        Unit(id="U01", name="CONVEYOR BED", function_class="conveyor",
             shape=Shape(kind="box", params={"size": [L, W, H]})),
        Unit(id="U02", name="ROLLER", function_class="conveyor", parent="U01",
             attach=Attach(pos=(100.0, 30.0, H)),
             shape=Shape(kind="cylinder", params={"radius": rr, "height": W - 60.0, "axis": "Y"}),
             repeat=Repeat(count=n_roll, pitch=(pitch, 0.0, 0.0))),
        Unit(id="U03", name="STATION", function_class="station", parent="U01",
             attach=Attach(pos=(200.0, W + 150.0, 0.0)),
             shape=Shape(kind="box", params={"size": [sw, sd, sh]}),
             repeat=Repeat(count=3, pitch=(sp, 0.0, 0.0))),
        Unit(id="U04", name="STOPPER CYLINDER", function_class="linear_axis", parent="U03",
             attach=Attach(pos=(sw / 2.0, -(150.0 + W / 2.0), H - chh - 40.0)),
             shape=Shape(kind="cylinder", params={"radius": cr, "height": chh, "axis": "Z"}),
             joint=Joint(type="prismatic", axis=(0.0, 0.0, 1.0), range=(0.0, cst), home=0.0)),
        Unit(id="U05", name="TABLE BASE", function_class="frame", parent="U01",
             attach=Attach(pos=(L + 100.0, W / 2.0 - (R + 50.0), 0.0)),
             shape=Shape(kind="box", params={"size": [2 * R + 100.0, 2 * R + 100.0, H - 100.0]})),
        Unit(id="U06", name="ROTARY TABLE", function_class="rotary_axis", parent="U05",
             attach=Attach(pos=(R + 50.0, R + 50.0, H - 100.0)),
             shape=Shape(kind="cylinder", params={"radius": R, "height": th, "axis": "Z"}),
             joint=Joint(type="revolute", axis=(0.0, 0.0, 1.0), range=(-180.0, 180.0), home=0.0)),
        Unit(id="U07", name="CONTROL BOX", function_class="cabinet", parent="U01",
             attach=Attach(pos=(-650.0, 0.0, 0.0)),
             shape=Shape(kind="box", params={"size": [500.0, 300.0, 1200.0]})),
    ]
    for i, u in enumerate(U, start=1):
        u.bom_items = [str(i)]
    ga, a1 = f"{eq_id}-001", f"{eq_id}-002"
    spec = EquipmentSpec(equipment=Equipment(id=eq_id, name="CONVEYOR STATION LINE", drawing_refs=[ga, a1]),
                         units=U)
    mat = {"U01": "SS400", "U02": "STKM", "U03": "SS400", "U05": "SS400", "U07": "SPCC"}
    parts = {u.id: PartInfo(item=str(i), part_no=f"{eq_id}-P{i:02d}", name=u.name, material=mat.get(u.id, ""))
             for i, u in enumerate(U, start=1)}
    parts["U02"].qty = n_roll
    parts["U02"].spec = f"D{int(rr * 2)}x{int(W - 60)}"
    parts["U03"].qty = 3
    parts["U04"].qty = 3
    parts["U04"].spec = f"CYL-{int(cr * 2)}-{int(cst)}"
    parts["U04"].maker = "MAKER-B"
    parts["U04"].standard = True
    parts["U06"].spec = f"RT-{int(R * 2)}"
    parts["U06"].maker = "MAKER-C"
    parts["U06"].standard = True
    sheets = [
        SheetDef(ga, "CONVEYOR STATION GA", "ga", None, ["front", "top", "side_right"], refs={"U03": a1}),
        SheetDef(a1, "STATION ASSY", "assembly", "U03", ["front", "side_right"]),
    ]
    return Design(kind="m2", seed=seed, spec=spec, parts=parts, sheets=sheets)
