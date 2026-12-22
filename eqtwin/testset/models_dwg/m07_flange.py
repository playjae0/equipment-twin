import cadquery as cq


def build(dwg):
    f = dwg.extrude_profile("top", "L4", depth=15, start=25)
    f = f.union(dwg.extrude_profile("top", "L5", depth=25))
    f = dwg.hole_at(f, "top", "C4")
    for c in ("C1", "C2", "C3", "C7", "C8", "C9"):
        f = dwg.hole_at(f, "top", c, depth=15, start=25)
    return f
