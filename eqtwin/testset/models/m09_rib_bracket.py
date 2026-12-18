import cadquery as cq


def build(dwg):
    base = cq.Workplane("XY").box(80, 60, 8, centered=False)
    wall = cq.Workplane("XY").box(80, 8, 60, centered=False)
    rib = cq.Workplane("YZ", origin=(36, 0, 0)).polyline([(8, 8), (50, 8), (8, 50)]).close().extrude(8)
    b = base.union(wall).union(rib)
    return b.faces("<Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0)).pushPoints(
        [(15, -40), (65, -40)]).hole(9)
