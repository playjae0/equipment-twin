import cadquery as cq


def build(dwg):
    p = dwg.extrude_profile("top", "L2")
    p = dwg.cut_profile(p, "top", "L3", depth=8)
    return dwg.cut_profile(p, "top", "L4")
