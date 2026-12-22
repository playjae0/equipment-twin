"""R28b 실도면 v2 보완: 선 종류 모양·중국어 이름, 안쪽 테두리·구역 눈금, 느슨한 투영 기호(1각법), 작은 표시."""
import ezdxf

from eqtwin.read import run as RR
from eqtwin.read.entities import pattern_role, role_of


def _rect(msp, x0, y0, x1, y1, layer="OUTLINE", lt=None):
    a = {"layer": layer}
    if lt:
        a["linetype"] = lt
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs=a)


def test_pattern_role():
    assert pattern_role([6, -2]) == "hidden"
    assert pattern_role([0, -1.5]) == "hidden"
    assert pattern_role([12, -3, 2, -3]) == "center"
    assert pattern_role([12, -3, 0, -3]) == "center"
    assert pattern_role([12, -3, 2, -3, 2, -3]) == "phantom"
    assert pattern_role([]) is None and pattern_role([5]) is None


def test_role_of_chinese_names_and_pattern_order():
    assert role_of("SLD-虚线", "0")[0] == "hidden"
    assert role_of("中心线", "0")[0] == "center"
    assert role_of("双点划线", "0")[0] == "phantom"
    # 이름으로 모르면 모양, 그다음 레이어
    assert role_of("XYZ123", "숨은선", "center") == ("center", "pattern:XYZ123")
    assert role_of("XYZ123", "숨은선")[0] == "hidden"


def _sheet(symbol=True, tick=True, mark=True):
    d = ezdxf.new(setup=True)
    d.linetypes.add("ABC123", pattern=[17, 12, -3, 2, -3], description="center by pattern")
    d.linetypes.add("SLD-虚线", pattern=[8, 6, -2], description="hidden by name")
    m = d.modelspace()
    _rect(m, 0, 0, 420, 297, "BORDER")
    _rect(m, 10, 10, 410, 287, "BORDER")
    if tick:
        for x in range(60, 410, 50):
            m.add_line((x, 0), (x, 10), dxfattribs={"layer": "BORDER"})
            m.add_line((x, 287), (x, 297), dxfattribs={"layer": "BORDER"})
    _rect(m, 290, 10, 410, 60, "TITLE")
    m.add_text("PART-001", height=4, dxfattribs={"layer": "TITLE"}).set_placement((300, 40))
    m.add_text("REV A", height=3, dxfattribs={"layer": "TITLE"}).set_placement((300, 20))
    # 정면도·옆 모습·아래 평면 (1각법 배치)
    _rect(m, 50, 150, 150, 230)
    m.add_circle((100, 190), 10, dxfattribs={"layer": "OUTLINE"})
    m.add_line((70, 190), (130, 190), dxfattribs={"layer": "OUTLINE", "linetype": "ABC123"})
    _rect(m, 180, 150, 220, 230)
    m.add_line((190, 150), (190, 230), dxfattribs={"layer": "OUTLINE", "linetype": "SLD-虚线"})
    _rect(m, 50, 80, 150, 120)
    if symbol:
        cx, cy = 270.0, 30.0
        m.add_circle((cx, cy), 2.5, dxfattribs={"layer": "TITLE"})
        m.add_circle((cx, cy), 5.0, dxfattribs={"layer": "TITLE"})
        m.add_line((250, cy + 2.5), (262, cy + 5), dxfattribs={"layer": "TITLE"})
        m.add_line((250, cy - 2.5), (262, cy - 5), dxfattribs={"layer": "TITLE"})
    if mark:
        m.add_line((30, 270), (34, 270), dxfattribs={"layer": "OUTLINE"})
        m.add_line((32, 268), (32, 272), dxfattribs={"layer": "OUTLINE"})
    return d


def _codes(res):
    out = {w["code"] for w in res["warnings"]}
    for p in res["parts"]:
        out |= {w["code"] for w in p["summary"]["consistency"]}
    return out


def test_inner_frame_ticks_loose_first_angle_symbol():
    res = RR.read_doc(_sheet())
    sh = res["s1"]["sheets"]
    assert len(sh) == 1 and sh[0]["method"] == "first" and sh[0]["method_why"] == "symbol"
    views = {k: v for p in res["parts"] for k, v in p["views"].items()}
    # 1각법: 정면 오른쪽 = 좌측면, 정면 아래 = 평면. 십자 표시는 뷰가 아님
    assert set(views) == {"front", "left", "top"}, list(views)
    assert views["left"]["box"] == [180.0, 150.0, 220.0, 230.0]
    for v in views.values():
        assert (v["box"][2] - v["box"][0]) < 200
    assert "method_default" not in _codes(res)
    by_lt = {}
    for e in res["s0"]["entities"]:
        by_lt.setdefault(e.get("linetype"), set()).add(e["role"])
    assert by_lt["ABC123"] == {"center"} and by_lt["SLD-虚线"] == {"hidden"}


def test_no_symbol_warns_default_method():
    res = RR.read_doc(_sheet(symbol=False))
    assert res["s1"]["sheets"][0]["method_why"] == "default"
    assert "method_default" in _codes(res)
    assert len([v for p in res["parts"] for v in p["views"]]) == 3


def test_frame_without_ticks_same_views():
    a = RR.read_doc(_sheet(tick=False, mark=False))
    b = RR.read_doc(_sheet())
    assert len([v for p in a["parts"] for v in p["views"]]) == len([v for p in b["parts"] for v in p["views"]])


# ---- 실도면 LLM 첫 검증에서 나온 결함 ---------------------------------------------------------------------
import math  # noqa: E402

from eqtwin.cad import export as E  # noqa: E402
from eqtwin.cad.dwgapi import wire_from_segments  # noqa: E402
from eqtwin.cad.sandbox import run_code  # noqa: E402
from eqtwin.model.verify import verify  # noqa: E402


def test_through_hole_when_drawing_depth_unknown(tmp_path):
    code = ('import cadquery as cq\n\n\ndef build(dwg):\n'
            '    b = cq.Workplane("XY").box(50, 6, 50, centered=False)\n'
            '    return dwg.hole_at(b, "front", (25, 25), d=5)\n')
    r = run_code(code, {"size": [50, None, 50]}, tmp_path)
    assert r.ok, r.error
    vol = E.load(r.brep).Volume()
    assert abs(vol - (50 * 6 * 50 - math.pi * 2.5 ** 2 * 6)) < 1.0
    assert {"code": "through_depth_from_body", "view": "front"} in r.stats["warnings"]


def test_wire_snaps_tiny_endpoint_gaps():
    g = 4.7e-5
    segs = [{"type": "line", "p": [0, 0, 100, 0]}, {"type": "line", "p": [100, g, 100, 50]},
            {"type": "arc", "c": [90, 50], "r": 10, "a0": 0, "a1": 90, "ccw": True},
            {"type": "line", "p": [90, 60, 0, 60]}, {"type": "line", "p": [0, 60, 0, g]}]
    w = wire_from_segments(segs)
    assert w.IsClosed()


def test_cutting_plane_layer_is_not_geometry():
    assert role_of("Continuous", "Section Line - Kova (ANSI)")[0] == "cutplane"
    assert role_of("Continuous", "剖切线")[0] == "cutplane"
    assert role_of("Continuous", "Section")[0] == "outline"
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    _rect(m, 0, 0, 100, 60)
    m.add_line((-5, 30), (5, 30), dxfattribs={"layer": "Section Line"})
    m.add_line((95, 30), (105, 30), dxfattribs={"layer": "Section Line"})
    res = RR.read_doc(d)
    g = res["parts"][0]["geom"]["front"]["merged"]["outline"]
    assert all(not (s["type"] == "line" and abs(s["p"][1] - s["p"][3]) < 1e-9 and abs(s["p"][1] - 30) < 1e-6)
               for s in g)


def test_tangent_edges_and_omitted_hidden_lines_pass():
    """둥근 모서리 판: 옆 모습에 접선 모서리 선이 있고, 구멍 숨은선은 전체 생략된 도면."""
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    r, w, h, t = 10, 100, 60, 5
    m.add_line((r, 0), (w - r, 0))
    m.add_arc((w - r, r), r, 270, 0)
    m.add_line((w, r), (w, h - r))
    m.add_arc((w - r, h - r), r, 0, 90)
    m.add_line((w - r, h), (r, h))
    m.add_arc((r, h - r), r, 90, 180)
    m.add_line((0, h - r), (0, r))
    m.add_arc((r, r), r, 180, 270)
    m.add_circle((50, 30), 4)
    x0 = w + 30
    _rect(m, x0, 0, x0 + t, h)
    m.add_line((x0, r), (x0 + t, r))
    m.add_line((x0, h - r), (x0 + t, h - r))
    res = RR.read_doc(d)
    part = res["parts"][0]
    assert set(part["views"]) == {"front", "right"}
    import cadquery as cq
    sk = (cq.Workplane("XZ").rect(w, h, centered=False).extrude(-t).edges("|Y").fillet(r)
          .faces("<Y").workplane(centerOption="CenterOfBoundBox").hole(8))
    v = verify(part, E.to_origin(sk.val()))
    assert v["views"]["right"]["hidden"].get("omitted_in_drawing")
    assert v["pass"], v["notes"][:4]
