import cadquery as cq


def build(dwg):
    h = dwg.extrude_profile("front", "L1")
    h = dwg.hole_at(h, "front", "C1")
    h = dwg.hole_at(h, "front", "C2", depth=8)
    h = dwg.hole_at(h, "top", "C3", depth=12, start=48)
    return dwg.hole_at(h, "top", "C4", depth=12, start=48)
