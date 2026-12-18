import cadquery as cq


def build(dwg):
    t = 4
    pts = [(0, 0), (40, 0), (40, 56), (80, 56), (80, 60), (36, 60), (36, 4), (0, 4)]
    return cq.Workplane("XZ").polyline(pts).close().extrude(-120)
