import cadquery as cq


def build(dwg):
    p = cq.Workplane("XY").box(120, 80, 15, centered=False)
    pocket = cq.Workplane("XY", origin=(15, 15, 7)).box(50, 30, 8, centered=False).edges("|Z").fillet(5)
    p = p.cut(pocket)
    slot = cq.Workplane("XY").center(92, 40).slot2D(30, 10, 90).extrude(15)
    return p.cut(slot)
