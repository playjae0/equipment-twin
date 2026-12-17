"""R8 작업대: 서버 API, 화면 결과 = CLI 결과, 사람 큐 반영, 명세 편집, 화면 로직(node) 시험."""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import warnings
from pathlib import Path

import pytest

from eqtwin.config import load_config
from eqtwin.pipeline.session import RunOptions, run_bundle
from mock import eval_ui as E

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    from mock.build import write_bundle
    r = tmp_path_factory.mktemp("bundles")
    return write_bundle(r, "m1", "d0", 0), write_bundle(r, "m2", "d0", 0)


@pytest.fixture(scope="module")
def M1(bundles):
    return bundles[0]


@pytest.fixture(scope="module")
def M2(bundles):
    return bundles[1]


@pytest.fixture(scope="module")
def cfg(bundles):
    c = load_config()
    c.setdefault("ui", {})["drawings_root"] = str(bundles[0].parent)
    return c


@pytest.fixture()
def client(cfg, tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = TestClient(create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, tmp_path / "ui"))
    return c


def test_static_ids_match_index():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'\sid="([\w-]+)"', html))
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r'\$\("([\w-]+)"\)', js))
    assert used and used <= ids, used - ids
    # 외부 CDN 없이 동작(사내 PC 오프라인)
    assert "http://" not in html.replace('xmlns="http://www.w3.org/2000/svg"', "") and "https://" not in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_js_syntax():
    for f in ("app.js", "viewer.js"):
        r = subprocess.run(["node", "--check", str(STATIC / f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_api_flow(client, M1):
    st = client.get("/api/state").json()
    assert st["opened"] is False and st["mode"] == "sites" and st["agent"]["status"] == "idle"
    assert client.get("/").status_code == 200
    fo = client.get("/api/folders").json()
    assert any(f["name"] == "m1_d0_s000" for f in fo["folders"])
    r = client.post("/api/open", json={"path": str(M1), "llm": None, "fixture": None, "diag": False, "resume": False})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["opened"] and st["summary"]["units"] == 9 and st["summary"]["human_queue"] > 0
    sheets = client.get("/api/sheets").json()
    assert len(sheets) == 3
    sh = client.get(f"/api/sheet/{sheets[0]['stem']}").json()
    assert sh["entities"] and sh["units"] and all(u["entities"] for u in sh["units"])
    assert client.get("/api/sheet/NOPE").status_code == 400
    sp = client.get("/api/spec").json()
    assert {u["id"] for u in sp["units"]} == {f"U0{i}" for i in range(1, 10)}
    q = client.get("/api/queue").json()
    keys = {i["key"] for i in q}
    assert "S08|unit:U02" in keys and "S20|unit:U02" in keys
    # 잘못된 답은 자리 검사에서 거절
    bad = client.post("/api/answer", json={"key": "S20|unit:U02", "output": {"type": "screw"}}).json()
    assert bad["ok"] is False and bad["errors"]
    assert client.post("/api/answer", json={"key": "S99|x", "output": {}}).status_code == 400
    ok = client.post("/api/answer", json={"key": "S20|unit:U02",
                                          "output": {"type": "prismatic", "axis": [1, 0, 0]}}).json()
    assert ok["ok"]
    st = client.post("/api/rerun").json()
    assert st["answers"] == 1
    u2 = next(u for u in client.get("/api/spec").json()["units"] if u["id"] == "U02")
    assert u2["joint"] == "prismatic" and "S20" not in u2["queued"]
    m = client.get("/api/model").json()
    assert [j["unit"] for j in m["joints"]] == ["U02"] and len(m["meshes"]) == 9
    p = client.post("/api/pose", json={"q": {"U02": 100.0}}).json()
    assert len(p["instances"]) == len(m["instances"]) and p["q"] == {"U02": 100.0}
    assert client.post("/api/pose", json={"q": {"U01": 1.0}}).status_code == 400  # 고정 유닛
    # 명세 편집 → 출처 human:edit → 되돌리기
    f = client.get("/api/unit/U01").json()["fields"]
    f["name"] = "BASE EDIT"
    e = client.post("/api/edit", json={"unit": "U01", "value": f}).json()
    assert e["ops"] == [{"op": "replace", "path": "/units/U01/name", "value": "BASE EDIT"}] and e["edits"] == 1
    assert client.get("/api/unit/U01").json()["provenance"]["name"] == "human:edit"
    f2 = dict(f, parent="U99")
    assert client.post("/api/edit", json={"unit": "U01", "value": f2}).status_code == 400
    assert client.get("/api/state").json()["edits"] == 1
    assert client.post("/api/edit/undo").json()["edits"] == 0
    assert client.post("/api/edit/undo").status_code == 400
    # 파일: 허용 목록만
    assert client.get("/api/file/spec.json").status_code == 200
    assert client.get("/api/file/config.yaml").status_code == 404
    png = client.get("/api/capture.png?unit=U02")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"


def test_resume_keeps_answers(cfg, tmp_path, M1):
    from eqtwin.ui.workbench import Workbench
    wb = Workbench(cfg, tmp_path)
    wb.open(M1, RunOptions(), resume=False)
    assert wb.answer("S08|unit:U02", {"name": "X GANTRY BEAM", "function_class": "linear_axis"})["ok"]
    wb2 = Workbench(cfg, tmp_path)
    st = wb2.open(M1, RunOptions(), resume=True)
    assert st["answers"] == 1
    assert wb2.res.spec.unit("U02").name == "X GANTRY BEAM"
    st = Workbench(cfg, tmp_path).open(M1, RunOptions(), resume=False)
    assert st["answers"] == 0


@pytest.mark.parametrize("which", [0, 1])
def test_ui_equals_cli(cfg, tmp_path, bundles, which):
    r = E.check_bundle(cfg, bundles[which], tmp_path)
    assert r["answered"] > 0 and not r["rejected"]
    assert r["queue_after"] == 0 and not r["still_queued"] and not r["reflect_bad"]
    assert r["edit_ok"]
    assert r["identical"], r["same"]
    assert r["joints"] > 0 and r["pose_ok"], r["pose_max_abs_diff"]


def test_resolver_override_applied(cfg, M1):
    c = copy.deepcopy(cfg)
    c.setdefault("sites", {})["resolver_override"] = {"S01": ["human"]}
    ses = run_bundle(M1, c, RunOptions())
    q = ses.result.runner.queue.items
    assert sum(1 for k in q if k.startswith("S01|")) == 3


def test_cli_pipeline_answers_edits(tmp_path, M1):
    from eqtwin.cli import main
    ans = tmp_path / "a.json"
    ans.write_text(json.dumps({"S08|unit:U02": {"name": "BEAM X", "function_class": "linear_axis"}}), encoding="utf-8")
    ed = tmp_path / "e.json"
    ed.write_text(json.dumps([{"op": "replace", "path": "/units/U01/name", "value": "BASE Z"}]), encoding="utf-8")
    assert main(["pipeline", str(M1), "--answers", str(ans), "--edits", str(ed), "--out", str(tmp_path / "o")]) == 0
    sp = json.loads((tmp_path / "o" / "spec.json").read_text(encoding="utf-8"))
    names = {u["id"]: u["name"] for u in sp["units"]}
    assert names["U02"] == "BEAM X" and names["U01"] == "BASE Z"
    u1 = next(u for u in sp["units"] if u["id"] == "U01")
    assert u1["provenance"]["fields"]["name"] == "human:edit"
    # 깨진 편집은 수정 전 명세로 진행하고 문제 목록에 남긴다
    ed.write_text(json.dumps([{"op": "replace", "path": "/units/U77/name", "value": "x"}]), encoding="utf-8")
    main(["pipeline", str(M1), "--edits", str(ed), "--out", str(tmp_path / "o2")])
    rep = json.loads((tmp_path / "o2" / "report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["edit_error"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_js_smoke(cfg, tmp_path, M1):
    r = E.js_smoke(cfg, M1, tmp_path)
    assert "fatal" not in r, r.get("fatal")
    bad = [k for k, (_d, fn) in E.SMOKE_CHECKS.items() if not fn(r)]
    assert not bad, (bad, r)
