import cadquery as cq


def build(dwg):
    b = dwg.extrude_profile("top", "L3")
    b = dwg.hole_at(b, "top", "C2", depth=15)
    b = dwg.hole_at(b, "top", "C3", depth=15)
    return dwg.hole_at(b, "front", "C1")
