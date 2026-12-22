import cadquery as cq


def build(dwg):
    r = dwg.extrude_profile("right", "L9")
    for c in ("C1", "C2", "C3"):
        r = dwg.hole_at(r, "top", c)
    for c in ("C4", "C5", "C6"):
        r = dwg.hole_at(r, "top", c, depth=6.5, start=23.5)
    return r
