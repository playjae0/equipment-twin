import cadquery as cq


def build(dwg):
    s = cq.Workplane("YZ", origin=(0, 15, 15)).circle(15).extrude(40)
    s = s.union(cq.Workplane("YZ", origin=(40, 15, 15)).circle(10).extrude(50))
    s = s.union(cq.Workplane("YZ", origin=(90, 15, 15)).circle(8).extrude(30))
    s = dwg.safe_fillet(s, "<X", 1, chamfer=True)
    s = dwg.safe_fillet(s, ">X", 1, chamfer=True)
    return dwg.cut_profile(s, "top", "L11", depth=8)
