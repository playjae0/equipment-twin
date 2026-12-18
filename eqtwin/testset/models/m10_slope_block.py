import cadquery as cq


def build(dwg):
    return cq.Workplane("XZ").polyline([(0, 0), (80, 0), (80, 20), (50, 40), (0, 40)]).close().extrude(-50)
