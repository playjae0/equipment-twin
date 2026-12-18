"""R27 도면 읽기(S0 개체·S1 시트·선계산·요약 JSON·크롭) 시험."""
import json
import math

import ezdxf
import pytest

from eqtwin.read import entities as EN
from eqtwin.read import geom as G
from eqtwin.read import run as RR
from eqtwin.read.evaluate import GATES, evaluate


def L(x0, y0, x1, y1, i):
    return {"type": "line", "p": [x0, y0, x1, y1], "ids": [i]}


def test_merge_overlapping_and_two_arcs():
    segs = [L(0, 0, 6, 0, "a"), L(4, 0, 10, 0, "b"), L(10, 0, 10, 10, "c"), L(10, 10, 0, 10, "d"),
            L(0, 10, 0, 0, "e"),
            {"type": "arc", "c": [5, 5], "r": 2, "a0": 0, "a1": 180, "ids": ["f"]},
            {"type": "arc", "c": [5, 5], "r": 2, "a0": 180, "a1": 360, "ids": ["g"]}]
    m = G.merge(segs, 1e-6)
    assert sum(1 for s in m if s["type"] == "line") == 4
    assert sum(1 for s in m if s["type"] == "circle") == 1


def test_loops_parent_and_exact_area():
    segs = [L(0, 0, 10, 0, "a"), L(10, 0, 10, 10, "b"), L(10, 10, 0, 10, "c"), L(0, 10, 0, 0, "d"),
            {"type": "circle", "c": [3, 3], "r": 2, "ids": ["e"]},
            L(6, 6, 7, 6, "f"), L(7, 6, 7, 7, "g"), L(7, 7, 6, 7, "h"), L(6, 7, 6, 6, "i")]
    lps = G.loops(G.merge(segs, 1e-6), 1e-6)
    areas = sorted(round(G.exact_area(lp["segs"]), 3) for lp in lps if lp["kind"] == "face")
    assert areas == [1.0, round(4 * math.pi, 3), 100.0]
    big = next(lp for lp in lps if round(lp["area"]) == 100 and lp["kind"] == "face")
    assert all(lp["parent"] == big["id"] for lp in lps if lp["kind"] == "face" and lp is not big)


@pytest.mark.parametrize("lt,layer,role", [("HIDDEN", "0", "hidden"), ("CONTINUOUS", "숨은선", "hidden"),
                                           ("CENTER", "0", "center"), ("CONTINUOUS", "CL", "center"),
                                           ("CONTINUOUS", "OUTLINE", "outline"),
                                           ("CONTINUOUS", "CLAMP", "outline")])
def test_role_of(lt, layer, role):
    assert EN.role_of(lt, layer)[0] == role


def test_dim_override_and_dia_prefix():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0))
    d = msp.add_linear_dim(base=(0, -10), p1=(0, 0), p2=(100, 0), text="105", dimstyle="Standard")
    d.render()
    msp.add_circle((50, 50), 10)
    dd = msp.add_diameter_dim(center=(50, 50), radius=10, angle=45, text="2-%%c20", dimstyle="Standard")
    dd.render()
    s0 = EN.read_doc(doc)
    dims = [e for e in s0["entities"] if e["type"] == "dim"]
    lin = next(x for x in dims if x["dimtype"] in ("linear", "rotated"))
    assert lin["measured"] == pytest.approx(100) and lin["value"] == pytest.approx(105)
    dia = next(x for x in dims if x["dimtype"] == "diameter")
    assert dia["prefix"] == {"kind": "dia", "count": 2}


def test_read_gates_all_sheets(testset, tmp_path):
    out, _ = testset
    ev = evaluate(out, tmp_path / "crops")
    assert ev["n_sheets"] == 27
    bad = {s["sheet"]: s["why"] for s in ev["sheets"] if s["why"]}
    assert ev["all_pass"], bad
    assert set(ev["rate"]) == set(GATES)


def test_write_outputs(testset, tmp_path):
    out, _ = testset
    res = RR.read_file(out / "v11_bom.dxf")
    files = RR.write(res, tmp_path)
    summ = json.loads(open(files["summary"], encoding="utf-8").read())
    assert set(summ) == {"S001.P1", "S001.P2"}
    p1 = summ["S001.P1"]
    for k in ("projection", "size", "views", "loops", "circles", "dimensions", "candidates", "consistency",
              "parts", "balloons"):
        assert k in p1
    assert p1["balloons"][0]["bom"]["no"] == "1"
    dwg = json.loads(open(files["dwg"], encoding="utf-8").read())["S001.P1"]
    assert set(dwg) == {"size", "views", "profiles", "dims", "circles"}
    reg = json.loads(open(files["regions"], encoding="utf-8").read())
    assert {r["kind"] for r in reg} >= {"view", "title"}


@pytest.mark.parametrize("shown,dimtype,kind,count", [
    ("Ø12", "linear", "dia", 1), ("4×Ø6", "linear", "dia", 4), ("M10", "linear", "thread", 1),
    ("2-M6", "linear", "thread", 2), ("R5", "linear", "radius", 1), ("C1", "linear", "chamfer", 1),
    ("(30)", "linear", "ref", 1), ("25", "linear", "plain", 1), ("<>", "diameter", "dia", 1),
])
def test_dim_prefix_kinds(shown, dimtype, kind, count):
    from eqtwin.read.entities import prefix_of
    assert prefix_of(shown, dimtype) == {"kind": kind, "count": count}
