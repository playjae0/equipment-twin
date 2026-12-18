import cadquery as cq


def build(dwg):
    p = cq.Workplane("XY").box(100, 70, 3, centered=False)
    t1 = cq.Workplane("XY", origin=(-15, 25, 0)).box(15, 20, 3, centered=False)
    t2 = cq.Workplane("XY", origin=(100, 25, 0)).box(15, 20, 3, centered=False)
    p = p.union(t1).union(t2)
    p = p.cut(cq.Workplane("XY").pushPoints([(-7.5, 35), (107.5, 35)]).circle(3).extrude(3))
    return p.cut(cq.Workplane("XY", origin=(30, 20, 0)).box(40, 30, 3, centered=False).edges("|Z").fillet(4))
