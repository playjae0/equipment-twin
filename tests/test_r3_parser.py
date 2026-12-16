"""R3 파서·렌더러 시험. 완료 기준: mock 엔티티 회수 100%, 치수·풍선(·표) 추출 100%(D0), 공개 샘플 예외 0."""
import json
from pathlib import Path

import ezdxf
import pytest

from eqtwin.cli import main
from eqtwin.io.dxf_parser import find_tables, parse_dxf
from eqtwin.io.render import render_ir
from mock.build import write_bundle
from mock.eval_parse import eval_bundle

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "samples" / "public"


@pytest.mark.parametrize("kind,diff", [("m1", "d0"), ("m1", "d1"), ("m2", "d0"), ("m2", "d1")])
def test_mock_recovery_full(tmp_path, kind, diff):
    for seed in (0, 5):
        r = eval_bundle(write_bundle(tmp_path, kind, diff, seed))
        for k, (a, b) in r.items():
            assert a == b and b > 0, (kind, diff, seed, k, a, b)


def test_block_entities_in_wcs(tmp_path):
    d = write_bundle(tmp_path, "m1", "d0", 2)
    labels = json.loads((d / "labels.json").read_text(encoding="utf-8"))
    sh = labels["sheets"][0]
    ir = parse_dxf(d / sh["file"]).ir
    by = {e.id: e for e in ir.entities}
    for u in labels["sites"]["S07"][f"sheet:{sh['sheet_no']}"]["units"]:
        for view, ids in u["view_entities"].items():
            box = u["view_bbox"][view]
            for eid in ids:
                e = by[eid]
                assert "/" in eid and e.block_path == [eid.split("/")[0]]
                if e.kind == "LWPOLYLINE":  # 외곽선은 정답 경계 상자와 일치해야 함
                    assert e.bbox == pytest.approx(tuple(box), abs=1e-6)


def _doc_with(fn):
    doc = ezdxf.new("R2018", setup=True)
    fn(doc, doc.modelspace())
    return doc


def test_dimension_dimlfac_and_override(tmp_path):
    def build(doc, msp):
        msp.add_linear_dim(base=(0, 20), p1=(0, 0), p2=(100, 0), dimstyle="EZDXF",
                           override={"dimlfac": 10.0}).render()
        msp.add_linear_dim(base=(0, 40), p1=(0, 0), p2=(50, 0), text="75", dimstyle="EZDXF").render()
    f = tmp_path / "dims.dxf"
    _doc_with(build).saveas(f)
    dims = parse_dxf(f).ir.dimensions
    assert sorted((d.measurement, d.geom_measurement) for d in dims) == [(75.0, 50.0), (1000.0, 100.0)]


def test_table_grid_and_text_rows():
    from eqtwin.ir.drawing_ir import Entity, Text
    ents, texts = [], []
    xs, ys = [0, 50, 150], [0, 20, 40, 60]
    for i, y in enumerate(ys):
        ents.append(Entity(id=f"h{i}", kind="LINE", layer="0", geom={"start": (0, y), "end": (150, y)}))
    for i, x in enumerate(xs):
        ents.append(Entity(id=f"v{i}", kind="LINE", layer="0", geom={"start": (x, 0), "end": (x, 60)}))
    for r, row in enumerate([["NO", "NAME"], ["1", "FRAME"], ["2", "BEAM"]]):
        for c, s in enumerate(row):
            texts.append(Text(id=f"t{r}{c}", text=s, insert=(xs[c] + 5, ys[-1] - 20 * r - 15)))
    t = find_tables(ents, texts)
    assert len(t) == 1 and t[0].rows == [["NO", "NAME"], ["1", "FRAME"], ["2", "BEAM"]]


def test_single_rectangle_is_not_table():
    from eqtwin.ir.drawing_ir import Entity, Text
    ents = [Entity(id="r", kind="LWPOLYLINE", layer="0",
                   geom={"points": [(0, 0), (100, 0), (100, 50), (0, 50)], "closed": True})]
    assert find_tables(ents, [Text(id="t", text="X", insert=(10, 10))]) == []


def test_leader_entity(tmp_path):
    def build(doc, msp):
        msp.add_leader([(0, 0), (50, 50), (80, 50)])
    f = tmp_path / "leader.dxf"
    _doc_with(build).saveas(f)
    ld = parse_dxf(f).ir.leaders
    assert len(ld) == 1 and ld[0].tip == (0.0, 0.0)


def test_corrupt_file_recovered(tmp_path):
    src = tmp_path / "ok.dxf"
    _doc_with(lambda doc, msp: msp.add_line((0, 0), (1, 1))).saveas(src)
    bad = tmp_path / "bad.dxf"
    bad.write_bytes(src.read_bytes() + b"\n  0\nTRASH\n  1\nbeyond EOF\n")
    assert any(e.kind == "LINE" for e in parse_dxf(bad).ir.entities)


def test_render_and_cli(tmp_path):
    d = write_bundle(tmp_path / "b", "m2", "d1", 1)
    ir = parse_dxf(next(d.glob("*-001.dxf"))).ir
    png = render_ir(ir, tmp_path / "x.png", region=(0, 0, 1000, 1000), px=400)
    assert png.stat().st_size > 1000
    assert main(["parse", str(d), "--out", str(tmp_path / "o"), "--png"]) == 0
    assert len(list((tmp_path / "o").glob("*.ir.json"))) == 2


@pytest.mark.skipif(not PUBLIC.exists(), reason="python tools/fetch_public_samples.py 로 내려받은 뒤 실행")
def test_public_samples_no_exception():
    files = sorted(p for p in PUBLIC.iterdir() if p.suffix.lower() == ".dxf")
    assert len(files) >= 5
    for f in files:
        parse_dxf(f)
