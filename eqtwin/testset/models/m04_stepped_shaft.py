import cadquery as cq


def build(dwg):
    s = cq.Workplane("YZ").circle(15).extrude(40)
    s = s.union(cq.Workplane("YZ", origin=(40, 0, 0)).circle(10).extrude(50))
    s = s.union(cq.Workplane("YZ", origin=(90, 0, 0)).circle(8).extrude(30))
    s = s.faces("<X").edges().chamfer(1).faces(">X").edges().chamfer(1)
    key = cq.Workplane("XY", origin=(55, -2.5, 7)).box(20, 5, 4, centered=False)
    return s.cut(key)
