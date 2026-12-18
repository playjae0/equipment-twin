import cadquery as cq


def build(dwg):
    tube = cq.Workplane("XZ").circle(20).circle(15).extrude(-80)
    holes = [(25, 0), (-25, 0), (0, 25), (0, -25)]
    fl = cq.Workplane("XZ").circle(35).circle(15).extrude(-8).cut(
        cq.Workplane("XZ").pushPoints(holes).circle(4).extrude(-8))
    fl2 = fl.translate((0, 72, 0))
    return tube.union(fl).union(fl2)
