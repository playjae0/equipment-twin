import json

from eqtwin.cli import main


def test_selftest_ok():
    assert main(["selftest"]) == 0


def test_schema_export(tmp_path):
    assert main(["schema", "--out", str(tmp_path)]) == 0
    files = list(tmp_path.glob("*.schema.json"))
    assert len(files) == 28
    spec = json.loads((tmp_path / "EquipmentSpec.schema.json").read_text(encoding="utf-8"))
    assert "units" in spec["properties"]
