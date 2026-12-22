import cadquery as cq


def build(dwg):
    return dwg.extrude_profile("front", "L1")
