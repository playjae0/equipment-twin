"""R26 정리 뒤 남긴 기능 시험: 제한 실행기·정답 모델·시험 세트·내보내기·LLM probe·inhouse·화면 API·명령."""
import json
import time
from pathlib import Path

import pytest

from eqtwin import __version__
from eqtwin.cad import export as E
from eqtwin.cad.sandbox import check_code, run_code
from eqtwin.cli import main as cli_main
from eqtwin.config import load_config
from eqtwin.inhouse import run_inhouse
from eqtwin.llm import ScriptClient
from eqtwin.llm.probe import check_exportable, lines, oracle, run_probe
from eqtwin.testset.gen import generate, model_names, run_model

BOX = "import cadquery as cq\n\ndef build(dwg):\n    return cq.Workplane('XY').box(dwg.size[0], 10, 10)\n"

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
    assert __version__ == "0.45.0-ih17"


@pytest.mark.parametrize("code", FORBIDDEN)
def test_sandbox_rejects(code):
    assert check_code(code)


def test_sandbox_run_and_error(tmp_path):
    r = run_code(BOX, {"size": [25, 10, 10]}, tmp_path / "ok")
    assert r.ok and r.brep and Path(r.brep).exists()
    assert abs(E.stats(E.load(r.brep))["volume"] - 2500) < 1e-6
    bad = run_code("import cadquery as cq\n\ndef build(dwg):\n    return 1 / 0\n", {}, tmp_path / "bad")
    assert not bad.ok and "ZeroDivision" in bad.error_line()
    slow = run_code("def build(dwg):\n    while True:\n        pass\n", {}, tmp_path / "slow", timeout_s=3)
    assert not slow.ok


def test_models_all_run(tmp_path):
    names = model_names()
    assert len(names) == 15
    for n in names:
        shp, r = run_model(n, tmp_path)
        assert r.ok, n
        assert E.stats(shp)["volume"] > 0, n


def test_testset_all_sheets(testset):
    out, rep = testset
    assert len(rep["sheets"]) == 27 and rep["ok"] == 27 and not rep["failed"]
    assert len(list(out.glob("*.dxf"))) == 27 and len(list(out.glob("*.answer.json"))) == 27
    assert not (out / "_work").exists()
    ans = json.loads((out / "v08_multi_border.answer.json").read_text(encoding="utf-8"))
    assert len(ans["parts"]) == 3


def test_export_iou_and_payload(tmp_path):
    a = E.load(run_code(BOX, {"size": [20, 10, 10]}, tmp_path / "a").brep)
    b = E.load(run_code(BOX, {"size": [10, 10, 10]}, tmp_path / "b").brep)
    assert E.volume_iou(a, a) == pytest.approx(1.0, abs=1e-6)
    assert 0.3 < E.volume_iou(a, b) < 0.7
    step = E.write_step(a, tmp_path / "a.step")
    assert E.volume_iou(E.load(step), a) == pytest.approx(1.0, abs=1e-6)
    pay = E.viewer_payload([("P1", a), ("P2", b)])
    assert set(pay) >= {"meshes", "instances", "bounds"} and len(pay["instances"]) == 2
    assert E.write_glb([("P1", a)], tmp_path / "a.glb").stat().st_size > 0


def test_probe_oracle(tmp_path):
    res = run_probe(ScriptClient(fn=oracle), tmp_path)
    assert all(v["final_ok"] == 1.0 for v in res["items"].values())
    assert not check_exportable(json.loads((tmp_path / "probe.json").read_text(encoding="utf-8")))
    assert any("cadquery" in ln for ln in lines(res))


def test_inhouse_script(testset, tmp_path):
    out_ts, _ = testset
    code, res = run_inhouse(out_ts, load_config(), "script", tmp_path / "ih", limit=3, log=lambda s: None)
    assert code == 0
    exp = tmp_path / "ih" / "export"
    for p in exp.glob("*.json"):
        assert not check_exportable(json.loads(p.read_text(encoding="utf-8"))), p.name
    data = json.loads((exp / "inhouse.json").read_text(encoding="utf-8"))
    text = json.dumps(data, ensure_ascii=False)
    assert "m01" not in text and "OUTLINE" not in text


def test_inhouse_no_llm_skips_probe(testset, tmp_path):
    out_ts, _ = testset
    code, res = run_inhouse(out_ts, load_config(), "none", tmp_path / "ih", limit=1, log=lambda s: None)
    assert code == 0


def test_inhouse_reads_each_drawing_once(testset, tmp_path):
    """.dxf·.DXF 두 장 → 결과도 두 줄. --limit이 같은 도면으로 채워지지 않아야 한다."""
    out_ts, _ = testset
    src = tmp_path / "src"
    src.mkdir()
    a, b = sorted(out_ts.glob("*.dxf"))[:2]
    (src / a.name).write_bytes(a.read_bytes())
    (src / (b.stem + ".DXF")).write_bytes(b.read_bytes())
    code, res = run_inhouse(src, load_config(), "none", tmp_path / "ih", log=lambda s: None)
    assert code == 0 and len(res["sheets"]) == 2


def test_cli_commands(testset, tmp_path, capsys):
    out_ts, _ = testset
    assert cli_main(["llm-probe", "--llm", "script", "--items", "connect,json", "--out", str(tmp_path / "p")]) == 0
    assert (tmp_path / "p" / "probe.json").exists()
    assert cli_main(["export-check", str(tmp_path / "p" / "probe.json")]) == 0
    (tmp_path / "bad.json").write_text(json.dumps({"layer": "외형선 이름"}), encoding="utf-8")
    assert cli_main(["export-check", str(tmp_path / "bad.json")]) == 1
    code = tmp_path / "box.py"
    code.write_text(BOX, encoding="utf-8")
    dwg = tmp_path / "dwg.json"
    dwg.write_text(json.dumps({"size": [12, 10, 10]}), encoding="utf-8")
    assert cli_main(["cad-run", str(code), "--dwg", str(dwg), "--out", str(tmp_path / "cr")]) == 0
    assert (tmp_path / "cr" / "model.step").exists() and (tmp_path / "cr" / "model.glb").exists()
    assert cli_main(["llm-probe", "--llm", "none"]) == 1
    assert cli_main(["dwg", str(out_ts), "--out", str(tmp_path / "d")]) == 0


def test_cli_parser_has_only_kept_commands():
    from eqtwin.cli import build_parser
    sub = [a for a in build_parser()._actions if a.dest == "cmd"][0]
    assert set(sub.choices) == {"selftest", "dwg", "testset", "read", "model", "model-bench", "assembly", "scene", "twin", "photo", "cad-run", "llm-probe", "inhouse", "export-check",
                                   "ui"}



def test_only_app_routes(tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    with TestClient(create_app({"ui": {"library_dir": str(tmp_path)}})) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/app"
        assert c.get("/").status_code == 200
        for path in ("/editor", "/twin", "/api/state", "/api/twin/summary", "/api/scene/list"):
            assert c.get(path).status_code == 404
