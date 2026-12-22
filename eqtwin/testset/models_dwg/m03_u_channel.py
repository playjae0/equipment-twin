import cadquery as cq


def build(dwg):
    return dwg.extrude_profile("left", "L6")
