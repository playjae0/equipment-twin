import cadquery as cq


def build(dwg):
    fl = dwg.extrude_profile("front", "L1", depth=8)
    fl = fl.union(dwg.extrude_profile("front", "L1", depth=8, start=72))
    tube = dwg.view("front").workplane(8).center(35, 35).circle(20).extrude(-64)
    b = fl.union(tube)
    b = dwg.hole_at(b, "front", "C3")
    for c in ("C1", "C2", "C5", "C6"):
        b = dwg.hole_at(b, "front", c, depth=8)
        b = dwg.hole_at(b, "front", c, depth=8, start=72)
    return b
