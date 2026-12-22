import cadquery as cq


def build(dwg):
    b = dwg.extrude_profile("right", "L9")
    b = b.union(dwg.extrude_profile("right", "L10", depth=8, start=36))
    b = dwg.hole_at(b, "top", "C1")
    return dwg.hole_at(b, "top", "C2")
