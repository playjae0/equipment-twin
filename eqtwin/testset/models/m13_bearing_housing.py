import cadquery as cq


def build(dwg):
    h = cq.Workplane("XY").box(100, 60, 60, centered=False)
    bore = cq.Workplane("XZ", origin=(0, 0, 0)).center(50, 32).circle(20).extrude(-60)
    cb = cq.Workplane("XZ", origin=(0, 0, 0)).center(50, 32).circle(26).extrude(-8)
    h = h.cut(bore).cut(cb)
    return h.cut(cq.Workplane("XY").pushPoints([(12, 30), (88, 30)]).circle(5.5).extrude(12))
