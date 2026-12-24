"""R46: 정면과 나란한 단면 뷰가 옆모습 자리를 맡으면 그 윤곽을 L 번호(left·right)로 넘긴다(Y Adjustment Block 유형)."""
from eqtwin.model import prompt as P
from eqtwin.read.pre import section_sides


def _v(kind, box):
    return {"kind": kind, "box": box}


def test_section_right_of_front_is_left_in_first_angle():
    views = {"front": _v("view", [0, 0, 44, 42]), "top": _v("view", [0, -40, 44, -15]),
             "section": _v("section", [80, 0, 105, 42])}
    assert section_sides(views, "first") == {"section": "left"}
    assert section_sides(views, "third") == {"section": "right"}


def test_section_not_side_when_height_differs_or_side_exists():
    base = {"front": _v("view", [0, 0, 44, 42])}
    assert section_sides({**base, "section": _v("section", [80, 0, 105, 30])}, "first") == {}      # 높이 다름
    assert section_sides({**base, "section": _v("section", [80, 50, 105, 92])}, "first") == {}     # 나란하지 않음
    assert section_sides({**base, "left": _v("view", [80, 0, 105, 42]),
                          "section": _v("section", [120, 0, 145, 42])}, "first") == {}            # 옆모습이 이미 있음
    assert section_sides({"top": _v("view", [0, 0, 10, 10]), "section": _v("section", [20, 0, 30, 10])}, "first") == {}


def test_prompt_tells_to_reuse_profiles():
    assert "as" in P.KEEP_VIEW
    assert "n_arcs" in P.GUIDES and "intersect" in P.GUIDES and 'extrude_profile("left"' in P.GUIDES
    b = P.brief({"views": [{"name": "section", "kind": "section", "as": "left", "extent": [25, 42]}],
                 "loops": {"L1": {"view": "left", "kind": "face", "area": 1.0, "n_segs": 9, "n_arcs": 4, "bbox": [0, 0, 1, 1]}}})
    assert b["views"][0]["as"] == "left" and b["loops"]["L1"]["n_arcs"] == 4
