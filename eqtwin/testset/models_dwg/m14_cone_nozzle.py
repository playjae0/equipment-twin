import cadquery as cq


def build(dwg):
    half = cq.Wire.makePolygon([cq.Vector(20, 0, 0), cq.Vector(40, 0, 0), cq.Vector(40, 20, 0),
                                cq.Vector(26, 60, 0), cq.Vector(20, 60, 0)], close=True)
    n = dwg.revolve_profile("front", half, (20, 0), (20, 60), depth=20)
    return dwg.hole_at(n, "top", "C1")
