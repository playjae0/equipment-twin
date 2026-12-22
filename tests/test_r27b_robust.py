"""R27b 견고성: 공개 실도면에서 나온 결함 재현, 원칙 8(선택 정보 없어도 끝까지) 빼고 돌리기."""
import ezdxf
import pytest

from eqtwin.io import sheet as IO
from eqtwin.read import run as RR
from eqtwin.read import sheet as SH


def _codes(res):
    out = {w["code"] for w in res["warnings"]}
    for p in res["parts"]:
        out |= {w["code"] for w in p["summary"]["consistency"]}
    return out


def _rect(msp, x0, y0, x1, y1, layer="OUTLINE"):
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


def test_name_views_unique_when_positions_collide():
    views = [{"box": (0, 0, 10, 10)}, {"box": (20, 0, 30, 10)}, {"box": (20, 0, 30, 10)}]
    g = {0: {"row": [1, 2], "col": []}, 1: {"row": [0], "col": []}, 2: {"row": [0], "col": []}}
    names = SH.name_views([0, 1, 2], views, g, "third")
    assert len(set(names.values())) == 3 and names[0] == "front"


def test_load_falls_back_to_recover(tmp_path, monkeypatch):
    f = tmp_path / "a.dxf"
    d = ezdxf.new()
    _rect(d.modelspace(), 0, 0, 10, 10)
    d.saveas(f)

    def boom(*a, **k):
        raise KeyError("DWGMGR")
    monkeypatch.setattr(IO.ezdxf, "readfile", boom)
    doc = IO.load(f)
    assert len(list(doc.modelspace())) == 1


def test_broken_file_still_raises(tmp_path):
    f = tmp_path / "b.dxf"
    f.write_text("not a dxf", encoding="utf-8")
    with pytest.raises(Exception):
        IO.load(f)


def test_leader_callout_by_annotation_and_nearest_text():
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    _rect(m, 0, 0, 100, 50)
    m.add_circle((20, 20), 3, dxfattribs={"layer": "OUTLINE"})
    mt = m.add_mtext("M6x1.0 - 6H\nTYP 2 PLCS", dxfattribs={"char_height": 3})
    mt.set_location((130, 70))
    ld = m.add_leader([(20, 23), (60, 70), (128, 70)])
    ld.dxf.annotation_handle = mt.dxf.handle
    m.add_text("C1", height=3).set_placement((131, 30))
    m.add_leader([(100, 25), (125, 30), (130, 30)])
    res = RR.read_doc(d)
    co = res["parts"][0]["summary"]["callouts"]
    assert any(c.startswith("M6x1.0") for c in co) and "C1" in co


def test_title_with_logo_hatch_is_title(testset):
    out, _ = testset
    d = ezdxf.readfile(out / "m01_l_bracket.dxf")
    before = RR.read_doc(d)
    tb = next(r["box"] for r in before["s1"]["sheets"][0]["regions"] if r["kind"] in ("title", "table"))
    x0, y0 = tb[0] + 2, tb[1] + 2
    h = d.modelspace().add_hatch(dxfattribs={"layer": "TITLE"})
    h.paths.add_polyline_path([(x0, y0), (x0 + 6, y0), (x0 + 3, y0 + 5)], is_closed=True)
    res = RR.read_doc(d)
    kinds = [v["kind"] for p in res["s1"]["sheets"][0]["parts"] for v in p["views"].values()]
    assert "section" not in kinds
    assert any(r["kind"] in ("title", "table") for r in res["s1"]["sheets"][0]["regions"])


def test_dims_drawn_as_text_warns():
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    _rect(m, 0, 0, 100, 60)
    for s, p in (("100.0", (45, -15)), ("60.0", (-20, 28)), ("4x DIA 8.5 THRU", (0, -25))):
        m.add_text(s, height=3).set_placement(p)
    res = RR.read_doc(d)
    assert "dims_as_text" in _codes(res)


def test_plate_depth_unknown_and_multi_body():
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    _rect(m, 0, 0, 40, 40)
    _rect(m, 50, 0, 90, 40)
    m.add_line((20, 20), (70, 20), dxfattribs={"layer": "CENTER"})
    res = RR.read_doc(d)
    sm = res["parts"][0]["summary"]
    assert None in sm["size"]
    assert {"depth_unknown", "multi_body", "no_dims"} <= _codes(res)


def test_paperspace_only_is_empty_not_crash():
    d = ezdxf.new()
    d.layouts.get("Layout1").add_line((0, 0), (10, 10))
    res = RR.read_doc(d)
    assert res["code"] == "READ_EMPTY" and "paperspace_only" in _codes(res)


STRIP = {
    "border": (lambda e: e.dxf.layer == "BORDER", {"no_border"}),
    "title": (lambda e: e.dxf.layer == "TITLE" and e.dxftype() != "INSERT", {"no_title"}),
    "symbol": (lambda e: e.dxftype() == "INSERT", {"method_default"}),
    "dims": (lambda e: e.dxftype() == "DIMENSION", {"no_dims"}),
    "hidden": (lambda e: e.dxf.layer == "HIDDEN", set()),
    "center": (lambda e: e.dxf.layer == "CENTER", set()),
    "texts": (lambda e: e.dxftype() in ("TEXT", "MTEXT"), set()),
    "balloon_bom": (lambda e: e.dxf.layer == "DIM" and e.dxftype() != "DIMENSION", set()),
}


@pytest.mark.parametrize("sheet", ["m01_l_bracket", "v08_multi_border", "v11_bom"])
@pytest.mark.parametrize("what", sorted(STRIP))
def test_strip_optional_runs_to_end(testset, tmp_path, sheet, what):
    out, _ = testset
    d = ezdxf.readfile(out / f"{sheet}.dxf")
    hit, want = STRIP[what]
    gone = [e for e in d.modelspace() if hit(e)]
    for e in gone:
        d.modelspace().delete_entity(e)
    res = RR.read_doc(d)
    RR.write(res, tmp_path / "o")
    assert res["code"] == "READ_OK"
    if gone:
        assert want <= _codes(res), (what, _codes(res))
