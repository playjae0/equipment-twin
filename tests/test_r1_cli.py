import json

from eqtwin.cli import main


def test_selftest_ok():
    assert main(["selftest"]) == 0


def test_schema_export(tmp_path):
    assert main(["schema", "--out", str(tmp_path)]) == 0
    files = list(tmp_path.glob("*.schema.json"))
    assert len(files) == 29  # R11 S26Out 추가
    spec = json.loads((tmp_path / "EquipmentSpec.schema.json").read_text(encoding="utf-8"))
    assert "units" in spec["properties"]


def test_cli_runs_on_non_utf8_console():
    """Windows 콘솔(cp1252·cp949)에서 한글·기호 출력 때문에 멈추지 않아야 한다."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for enc in ("cp1252", "cp949"):
        env = dict(os.environ, PYTHONIOENCODING=enc)
        for cmd in (["selftest"], ["sites", "list"]):
            r = subprocess.run([sys.executable, str(root / "run.py"), *cmd], env=env,
                               capture_output=True, cwd=root)
            assert r.returncode == 0, (enc, cmd, r.stderr.decode(enc, "replace"))
