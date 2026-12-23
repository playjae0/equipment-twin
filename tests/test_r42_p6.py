"""R42 (계획서 11 P6, 축소판): 비교 실험에서 찾은 우리 쪽 결함 회귀 시험.

장면 → CAD 초기 조건의 외곽이 윤곽 압출의 호(bulge)를 빼고 꼭짓점만으로 잡혀, 둥근 모서리 판(실도면 CR-10 옆판)이
도면보다 작게 넘어갔다(265 → 255). 외곽은 솔리드 외곽으로 잰다.
"""
from eqtwin.scene import cad_link as CL
from eqtwin.scene.build import extrude_solid


def test_init_outline_counts_arcs():
    pts = [[5, 0, 0], [255, 0, 0.4142136], [260, 5, 0], [260, 255, 0.4142136], [255, 260, 0], [5, 260, 0.4142136],
           [0, 255, 0], [0, 5, 0.4142136]]          # 모서리 R5 네 개(bulge = tan(90°/4))
    for plane, want in (("XY", [260, 260, 4]), ("XZ", [260, 4, 260]), ("YZ", [4, 260, 260])):
        n = {"shape": {"type": "extrude", "plane": plane, "points": pts, "h": 4}, "grade": "inferred", "scale_source": "drawing_dims"}
        assert CL.init_of(n)["외곽_mm"] == [float(v) for v in want]
    # 바깥으로 부푼 호(위쪽 반원): 꼭짓점 범위(40)보다 큼
    bulged = {"type": "extrude", "plane": "XY", "points": [[0, 0, 0], [100, 0, 0], [100, 40, 1], [0, 40, 0]], "h": 5}
    got = CL.init_of({"shape": bulged})["외곽_mm"]
    bb = extrude_solid(bulged).BoundingBox()
    assert got == [round(bb.xlen, 3), round(bb.ylen, 3), round(bb.zlen, 3)] and got[1] > 40
