import cadquery as cq


def build(dwg):
    r = cq.Workplane("XY").box(200, 40, 30, centered=False)
    groove = cq.Workplane("XY", origin=(0, 12, 20)).box(200, 16, 10, centered=False)
    r = r.cut(groove)
    return r.faces("<Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0)).pushPoints(
        [(30, -20), (100, -20), (170, -20)]).cboreHole(6.6, 11, 6.5)
