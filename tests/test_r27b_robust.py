import ezdxf
import pytest

from eqtwin.io import sheet as IO


def _rect(msp, x0, y0, x1, y1, layer="OUTLINE"):
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs={"layer": layer})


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
