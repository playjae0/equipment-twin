import cadquery as cq


def build(dwg):
    b = cq.Workplane("XY").box(60, 40, 30, centered=False)
    blind = cq.Workplane("XY", origin=(0, 0, 15)).pushPoints([(15, 20), (45, 20)]).circle(5).extrude(15)
    through = cq.Workplane("XZ", origin=(0, 0, 0)).center(30, 15).circle(3).extrude(-40)
    return b.cut(blind).cut(through)
