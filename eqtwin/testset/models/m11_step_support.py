import cadquery as cq


def build(dwg):
    pts = [(0, 0), (90, 0), (90, 20), (60, 20), (60, 40), (30, 40), (30, 60), (0, 60)]
    s = cq.Workplane("XZ").polyline(pts).close().extrude(-50)
    return s.faces("<Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0)).pushPoints(
        [(15, -25), (75, -25)]).hole(10)
