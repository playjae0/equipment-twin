from pathlib import Path

import pytest

from eqtwin import __version__
from eqtwin.cad.sandbox import check_code
from eqtwin.make.build import run_unit

BOX = '''import cadquery as cq


def build():
    # 한글 주석과 문자열도 보존한다
    note = '상자'
    return [dict(id="box", no=1, name=note, mat="alu", basis="자료", why="시험",
                 shape=cq.Workplane("XY").box(25, 10, len(note) * 5))]
'''

FORBIDDEN = [
    "import os\ndef build(dwg):\n    return None",
    "import cadquery.occ_impl\ndef build(dwg):\n    return None",
    "from subprocess import run\ndef build(dwg):\n    return None",
    "def build(dwg):\n    open('x', 'w')",
    "def build(dwg):\n    return eval('1')",
    "def build(dwg):\n    return __import__('os')",
    "import cadquery as cq\ndef build(dwg):\n    cq.exporters.export(None, 'x')",
    "import cadquery as cq\ndef build(dwg):\n    return cq.Workplane().box(1, 1, 1).val().wrapped",
    "def build(dwg):\n    return ().__class__",
    "import cadquery as cq\ndef build(dwg):\n    return cq.importers.importStep('x')",
    "class A:\n    pass\ndef build(dwg):\n    return None",
    "import cadquery as cq\nx = 1",
]


def test_version():
    assert __version__ == "0.45.0-ih24"


@pytest.mark.parametrize("code", FORBIDDEN)
def test_sandbox_rejects(code):
    assert check_code(code)


def test_sandbox_run_and_error(tmp_path):
    import cadquery as cq

    r = run_unit(BOX, tmp_path / "ok")
    assert r.ok and r.step and Path(r.step).exists()
    assert abs(cq.importers.importStep(r.step).val().Volume() - 2500) < 1e-6
    bad = run_unit("def build(): return 1 / 0", tmp_path / "bad")
    assert not bad.ok and "ZeroDivision" in bad.error_line()
    slow = run_unit("def build():\n    while True: pass", tmp_path / "slow", timeout_s=3)
    assert not slow.ok and slow.error["kind"] == "timeout"


def test_cli_parser_has_only_kept_commands():
    from eqtwin.cli import build_parser
    sub = [a for a in build_parser()._actions if a.dest == "cmd"][0]
    assert set(sub.choices) == {"selftest", "ui"}


def test_only_app_routes(tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    with TestClient(create_app({"ui": {"library_dir": str(tmp_path)}})) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/app"
        assert c.get("/").status_code == 200
        for path in ("/editor", "/twin", "/api/state", "/api/twin/summary", "/api/scene/list"):
            assert c.get(path).status_code == 404
