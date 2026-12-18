import cadquery as cq


def build(dwg):
    base = cq.Workplane("XY").box(80, 50, 3, centered=False)
    wall = cq.Workplane("XY").box(80, 3, 40, centered=False)
    b = base.union(wall)
    b = b.faces(">Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0)).pushPoints([(20, 30), (60, 30)]).hole(8)
    slot = cq.Workplane("XZ", origin=(0, 0, 0)).center(40, 25).slot2D(24, 8).extrude(-3)
    return b.cut(slot)
