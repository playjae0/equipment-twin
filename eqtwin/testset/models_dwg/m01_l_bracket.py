import cadquery as cq


def build(dwg):
    b = dwg.extrude_profile("right", "L8")
    b = dwg.hole_at(b, "top", "C1")
    b = dwg.hole_at(b, "top", "C2")
    return dwg.cut_profile(b, "front", "L2", depth=3)
