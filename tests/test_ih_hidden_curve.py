"""사내: 구멍끼리 만나는 곡선이 보이는 원과 겹치면 숨은선으로 세지 않는다. 겹치지 않는 숨은 곡선은 남긴다."""
import math

import cadquery as cq

from eqtwin.cad.hlr import clean, project_clean


def _crossing(blind: bool):
    """Y 방향 큰 구멍(반지름 3)에 X 방향 작은 구멍(반지름 1.5)이 만나는 블록. blind면 큰 구멍이 앞면에 안 보인다."""
    s = cq.Workplane("XY").box(10, 20, 20, centered=False)
    big = cq.Solid.makeCylinder(3, 18 if blind else 20, cq.Vector(5, 2 if blind else 0, 15), cq.Vector(0, 1, 0))
    small = cq.Solid.makeCylinder(1.5, 5, cq.Vector(0, 10, 15), cq.Vector(1, 0, 0))
    return s.cut(big).cut(small)


def _on_big(it):
    return it["type"] == "poly" and all(abs(math.hypot(x - 5, y - 15) - 3) < 1e-3 for x, y in it["pts"])


def test_hidden_curve_under_visible_circle_is_dropped():
    r = project_clean(_crossing(False), "front")
    assert any(c["type"] == "circle" and abs(c["r"] - 3) < 1e-6 for c in r["visible"])
    assert not [c for c in r["hidden"] if _on_big(c)]
    assert [c for c in r["hidden"] if c["type"] == "line"]          # 작은 구멍의 숨은선은 그대로


def test_hidden_curve_without_visible_circle_is_kept():
    r = project_clean(_crossing(True), "front")
    assert [c for c in r["hidden"] if _on_big(c)]


def test_only_curves_on_the_drawn_part_are_dropped():
    def pts(a0, a1, r=3.0):
        return {"type": "poly", "pts": [[r * math.cos(math.radians(a)), r * math.sin(math.radians(a))]
                                        for a in range(a0, a1 + 1, 5)]}
    arc = {"type": "arc", "c": [0.0, 0.0], "r": 3.0, "a0": 0.0, "a1": 90.0}
    out = clean({"visible": [arc], "hidden": [pts(10, 80), pts(60, 120), pts(10, 80, 2.99)]})
    assert out["hidden"] == [pts(60, 120), pts(10, 80, 2.99)]       # 일부만 겹침·반지름 다름은 남김

def test_hidden_circle_under_two_visible_arcs_is_dropped():
    def arc(a0, a1):
        return {"type": "arc", "c": [0.0, 0.0], "r": 1.6, "a0": a0, "a1": a1}
    hid = {"type": "circle", "c": [0.0, 0.0], "r": 1.6}
    assert clean({"visible": [arc(0.0, 90.0), arc(90.0, 0.0)], "hidden": [hid]})["hidden"] == []
    assert clean({"visible": [arc(0.0, 90.0), arc(90.0, 300.0)], "hidden": [hid]})["hidden"] == [hid]   # 60도 비면 남김


def test_result_does_not_depend_on_modelling_order():
    """작은 구멍을 큰 구멍 축까지 파도 같은 형상이다. 큰 구멍 원과 겹친 짧은 곡선이 직선 조각으로 남지 않아야 한다."""
    s = cq.Workplane("XY").box(10, 20, 20, centered=False)
    big = cq.Solid.makeCylinder(3.025, 20, cq.Vector(5, 0, 15.5), cq.Vector(0, 1, 0))
    end = 5 - math.sqrt(3.025 ** 2 - 1.5 ** 2)
    for depth in (end, 5.0):
        small = cq.Solid.makeCylinder(1.5, depth, cq.Vector(0, 10, 15.5), cq.Vector(1, 0, 0))
        for body in (s.cut(big).cut(small), s.cut(small).cut(big)):
            r = project_clean(body, "front")
            slanted = [c for c in r["hidden"] if c["type"] == "line"
                       and min(abs(c["p"][0] - c["p"][2]), abs(c["p"][1] - c["p"][3])) > 1e-3
                       and math.hypot(c["p"][0] - c["p"][2], c["p"][1] - c["p"][3]) > 0.05]    # 대조 허용 오차보다 긴 것만
            assert not slanted and not [c for c in r["hidden"] if c["type"] == "poly"]
