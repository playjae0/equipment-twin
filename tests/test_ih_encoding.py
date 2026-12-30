from eqtwin.make.build import run_unit
from test_r26_core import BOX


def test_runner_accepts_non_ascii_code(tmp_path):
    r = run_unit(BOX, tmp_path / "r")
    assert r.ok, r.error
    lo, hi = r.stats["bbox"]
    assert hi[2] - lo[2] == 10.0
