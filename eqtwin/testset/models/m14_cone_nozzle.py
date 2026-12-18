import cadquery as cq


def build(dwg):
    prof = [(0, 0), (20, 0), (20, 20), (6, 60), (0, 60)]
    n = cq.Workplane("XZ").polyline(prof).close().revolve(360, (0, 0, 0), (0, 1, 0))
    return n.cut(cq.Workplane("XY").circle(4).extrude(60))
