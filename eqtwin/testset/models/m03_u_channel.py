import cadquery as cq


def build(dwg):
    outer = cq.Workplane("XY").box(100, 50, 40, centered=False)
    inner = cq.Workplane("XY", origin=(0, 5, 5)).box(100, 40, 35, centered=False)
    return outer.cut(inner)
