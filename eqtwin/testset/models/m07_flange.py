import math
import cadquery as cq


def build(dwg):
    f = cq.Workplane("XY").circle(60).extrude(15)
    f = f.union(cq.Workplane("XY", origin=(0, 0, 15)).circle(30).extrude(25))
    f = f.cut(cq.Workplane("XY").circle(15).extrude(40))
    pts = [(45 * math.cos(math.radians(a)), 45 * math.sin(math.radians(a))) for a in range(0, 360, 60)]
    return f.cut(cq.Workplane("XY").pushPoints(pts).circle(5).extrude(15))
