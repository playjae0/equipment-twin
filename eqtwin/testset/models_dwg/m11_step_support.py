import cadquery as cq


def build(dwg):
    s = dwg.extrude_profile("front", "L1")
    s = dwg.hole_at(s, "top", "C1")
    return dwg.hole_at(s, "top", "C2")
