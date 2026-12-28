"""R44: K1(단면 절단 표시 선이 뷰 외곽에 들어감), K2(호 끝점을 선에 맞춰 옮겨 불리언이 비는 것) 합성 재현."""
import ezdxf

from eqtwin.cad.dwgapi import Dwg
from eqtwin.read import sheet as S
from eqtwin.read.entities import read_doc


def _cut_mark_doc(label: str = "A-A", letter: str = "A"):
    d = ezdxf.new()
    m = d.modelspace()
    m.add_circle((50, 50), 12)
    m.add_circle((50, 50), 8)
    m.add_line((50, 35.5), (50, 64.5), dxfattribs={"linetype": "CENTER"})   # 절단 표시는 중심선 연장 위(실도면처럼 겹침)
    d.linetypes.add("CENTER", pattern=[2.0, 1.25, -0.25, 0.25, -0.25])
    for y0, y1 in ((62.4, 64.0), (37.6, 36.0)):
        m.add_line((50, y0), (50, y1))
        m.add_line((50, y1), (53, y1))
        m.add_mtext(letter, dxfattribs={"char_height": 1.75, "insert": (48.5, y1 + (1.5 if y1 > 50 else 0.6))})
    for a, b in (((80, 38), (90, 38)), ((90, 38), (90, 62)), ((90, 62), (80, 62)), ((80, 62), (80, 38))):
        m.add_line(a, b)
    if label:
        m.add_mtext(label, dxfattribs={"char_height": 1.75, "insert": (83, 66)})
    return d


def _view_heights(d):
    ents = read_doc(d)["entities"]
    r = S.read_sheets({"entities": ents})
    return sorted(round(v["extent"][1], 3) for p in r["sheets"][0]["parts"] for v in p["views"].values())


def test_k1_cut_marks_left_out_of_view_extent():
    d = _cut_mark_doc()
    marks = S.find_cut_marks(read_doc(d)["entities"], 1e-3)
    assert [m["letter"] for m in marks] == ["A", "A"] and all(len(m["ids"]) == 2 for m in marks)
    assert _view_heights(d) == [24.0, 24.0]          # 원 뷰 높이 = 지름 24(절단 표시까지 28이 아님)


def test_k1_needs_matching_section_label():
    # 단면 이름이 없거나 다른 글자면 짧은 선을 형상으로 둔다(지우지 않음)
    for d in (_cut_mark_doc(label=""), _cut_mark_doc(label="B-B")):
        assert S.find_cut_marks(read_doc(d)["entities"], 1e-3) == []
        assert max(_view_heights(d)) == 28.0


def test_k1_lines_touching_geometry_are_kept():
    d = ezdxf.new()
    m = d.modelspace()
    for a, b in (((0, 0), (10, 0)), ((10, 0), (10, 10)), ((10, 10), (0, 10)), ((0, 10), (0, 0)), ((10, 10), (12, 10))):
        m.add_line(a, b)
    m.add_mtext("A", dxfattribs={"char_height": 1.75, "insert": (11, 12)})
    m.add_mtext("A-A", dxfattribs={"char_height": 1.75, "insert": (30, 30)})
    assert S.find_cut_marks(read_doc(d)["entities"], 1e-3) == []


def _rounded_rect(w, h, r, gap):
    """둥근 사각 윤곽. 선 끝점을 호 끝점에서 gap만큼 어긋나게(실도면처럼)."""
    g = gap
    return {"view": "front", "segs": [
        {"type": "line", "p": [r + g, 0.0, w - r - g, 0.0]},
        {"type": "arc", "c": [w - r, r], "r": r, "a0": 270.0, "a1": 360.0, "ccw": True},
        {"type": "line", "p": [w, r + g, w, h - r - g]},
        {"type": "arc", "c": [w - r, h - r], "r": r, "a0": 0.0, "a1": 90.0, "ccw": True},
        {"type": "line", "p": [w - r - g, h, r + g, h]},
        {"type": "arc", "c": [r, h - r], "r": r, "a0": 90.0, "a1": 180.0, "ccw": True},
        {"type": "line", "p": [0.0, h - r - g, 0.0, r + g]},
        {"type": "arc", "c": [r, r], "r": r, "a0": 180.0, "a1": 270.0, "ccw": True}]}


def test_k2_intersect_with_rounded_profile_not_empty():
    w = h = 42.0
    dy = 34.0
    right = {"view": "right", "segs": [
        {"type": "line", "p": [0.0, 0.0, dy, 0.0]}, {"type": "line", "p": [dy, 0.0, dy, 9.0]},
        {"type": "line", "p": [dy, 9.0, 5.0, 9.0]}, {"type": "line", "p": [5.0, 9.0, 5.0, h]},
        {"type": "line", "p": [5.0, h, 0.0, h]}, {"type": "line", "p": [0.0, h, 0.0, 0.0]}]}
    dw = Dwg({"size": [w, dy, h], "profiles": {"L1": _rounded_rect(w, h, 5.0, 0.0017), "L2": right}})
    a = dw.extrude_profile("right", "L2")
    f = dw.extrude_profile("front", "L1")
    out = a.intersect(f)
    assert out.solids().vals(), "교차 결과가 비었다"
    v = out.val().Volume()
    assert 0.9 * a.val().Volume() < v < a.val().Volume()   # 둥근 모서리만큼 줄어듦
