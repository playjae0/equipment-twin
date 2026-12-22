import cadquery as cq


def build(dwg):
    p = dwg.extrude_profile("top", "L5")
    p = dwg.hole_at(p, "top", "C1")
    p = dwg.hole_at(p, "top", "C2")
    return dwg.cut_profile(p, "top", "L6")
