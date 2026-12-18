"""R24 작업대 워크플로우 모드(문서 08): 시작 → S1 영역 확인에서 멈춤 → 표·상자로 고쳐 확정 → 계획·형상·검증 → 내려받기.

LLM 자리는 규칙 기준선(factory가 None) 또는 단계별 대본 클라이언트로 채운다.
화면 시나리오는 node로 app.js를 돌린다(tests/js/smoke_flowmode.js).
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eqtwin.config import load_config
from eqtwin.flow.index import build_index
from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.llm.base import LLMResponse
from eqtwin.ui.app import create_app
from mock.set_a import gen_set, resolve_plan

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "eqtwin" / "ui" / "static"


@pytest.fixture(scope="module")
def seta(tmp_path_factory):
    root = tmp_path_factory.mktemp("seta24wb")
    gen_set(root, seeds=[0], kinds=["cone", "plate"])
    return root


def _cfg(mode="flow"):
    c = load_config(None)
    c["agent"] = {**(c.get("agent") or {}), "mode": mode}
    return c


def _wait(c, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = c.get("/api/flow/state").json()
        if st["status"] != "running":
            return st
        time.sleep(0.05)
    raise AssertionError("시간 초과")


class Script:
    name = "script"

    def __init__(self, answers):
        self.answers = {k: list(v) for k, v in answers.items()}
        self.seen = []

    def complete(self, req):
        stage = req.meta["site_id"].split(".", 1)[1]
        self.seen.append(stage)
        return LLMResponse(self.answers[stage].pop(0), seconds=0.01, usage={"prompt_tokens": 900, "completion_tokens": 40})


def test_default_mode_is_flow():
    assert load_config(None)["agent"]["mode"] == "flow"


def test_flow_rule_baseline_stop_edit_resume(seta, tmp_path):
    c = TestClient(create_app(_cfg(), tmp_path / "ui", flow_factory=lambda src, kind, rec: None))
    st = c.get("/api/state").json()
    assert st["mode"] == "flow" and st["flow"]["status"] == "idle"
    assert c.get("/api/flow/state").json()["status"] == "idle"
    r = c.post("/api/flow/start", json={"path": str(seta / "plate_s000")})
    assert r.status_code == 200, r.text
    st = _wait(c)
    assert st["status"] == "needs_region_check", st
    assert st["file"] == "plate_s000.dxf" and st["choices"] == ["plate_s000.dxf"]
    assert [s["stage"] for s in st["stages"]] == ["S0", "S1"]
    regs = st["regions"]["regions"]
    assert {r["view"] for r in regs if r["kind"] == "view"} == {"front", "top", "side_right"}
    sh = c.get("/api/flow/sheet").json()
    assert sh["entities"] and sh["regions"] and sh["extents"]
    assert c.get("/api/flow/model").json()["instances"] == []
    # 잘못된 영역은 이유와 함께 400
    bad = [{"box": [0, 0, 1, 1], "kind": "frame"}]
    r = c.post("/api/flow/regions", json={"regions": bad})
    assert r.status_code == 400 and "뷰 영역" in r.json()["error"]
    r = c.post("/api/flow/regions", json={"regions": [{"box": [0, 0, 1, 1], "kind": "view", "view": "iso"}]})
    assert r.status_code == 400 and "뷰 이름" in r.json()["error"]
    r = c.post("/api/flow/regions", json={"regions": [{"box": [1, 0, 0, 1], "kind": "view", "view": "top"}]})
    assert r.status_code == 400 and "상자" in r.json()["error"]
    # 화면 그대로 확정 → 끝까지
    rows = [{"id": x["id"], "box": x["box"], "kind": x["kind"], "view": x["view"]} for x in regs]
    r = c.post("/api/flow/regions", json={"regions": rows})
    assert r.status_code == 200, r.text
    st = _wait(c)
    assert st["status"] == "pass", st
    assert [s["stage"] for s in st["stages"]][:6] == ["S0", "S1", "S2", "S3", "S4", "S5"]
    assert st["regions"]["confirmed"] and st["regions"]["confirmed_by"] == "human"
    assert all(x["source"] == "rule" for x in st["regions"]["regions"])    # 안 바꾼 영역은 규칙 출처 유지
    assert st["plan"] and st["plan"][0]["kind"] and st["verify"]["pass"] is True
    assert st["calls"] == [] and st["totals"] is None and st["llm"] == "none"
    assert {"model.glb", "report.json", "plan.json", "regions.json", "verify.json"} <= set(st["files"])
    m = c.get("/api/flow/model").json()
    assert len(m["instances"]) == 1 and len(m["meshes"]["part"]["f"]) > 0
    assert c.get("/api/flow/file/model.glb").content[:4] == b"glTF"
    assert c.get("/api/flow/file/secret.txt").status_code == 400


def test_flow_edit_marks_human_and_wrong_regions_fail(seta, tmp_path):
    c = TestClient(create_app(_cfg(), tmp_path / "ui", flow_factory=lambda src, kind, rec: None))
    c.post("/api/flow/start", json={"path": str(seta / "plate_s000")})
    regs = _wait(c)["regions"]["regions"]
    rows = [{"id": x["id"], "box": x["box"], "kind": x["kind"], "view": x["view"]} for x in regs]
    # 평면과 정면 이름을 바꾸면 사람 출처가 되고, 검증에서 떨어지거나 계획이 실패한다(통과로 숨기지 않음)
    for x in rows:
        if x["view"] == "top":
            x["view"] = "front"
        elif x["view"] == "front":
            x["view"] = "top"
    c.post("/api/flow/regions", json={"regions": rows})
    st = _wait(c)
    assert st["status"] in ("fail", "error"), st
    assert {x["source"] for x in st["regions"]["regions"] if x["kind"] == "view"} >= {"human"}


def test_flow_llm_calls_shown_per_call(seta, tmp_path):
    d = seta / "cone_s000" / "cone_s000.dxf"
    idx = build_index(parse_dxf(str(d)).ir, "cone_s000")
    rec = json.loads((seta / "cone_s000" / "truth.json").read_text(encoding="utf-8"))
    labels = json.dumps({"regions": [{"id": r.id, "kind": r.kind if r.kind in ("view", "frame") else "other",
                                      **({"view": r.view} if r.kind == "view" else {})} for r in idx.regions]})
    cl = Script({"S1": [labels], "S2": [json.dumps(resolve_plan(rec["oracle"], idx))]})
    kinds = []

    def factory(src, kind, rec_path):
        kinds.append(kind)
        return cl
    c = TestClient(create_app(_cfg(), tmp_path / "ui", flow_factory=factory))
    c.post("/api/flow/start", json={"path": str(seta / "cone_s000"), "llm": "openai"})
    st = _wait(c)
    assert st["status"] == "needs_region_check" and cl.seen == ["S1"]
    assert [x["stage"] for x in st["calls"]] == ["S1"] and st["calls"][0]["measured"]
    assert all("llm_kind" in x for x in st["regions"]["regions"])
    rows = [{"id": x["id"], "box": x["box"], "kind": x["kind"], "view": x["view"]} for x in st["regions"]["regions"]]
    c.post("/api/flow/regions", json={"regions": rows})
    st = _wait(c)
    assert st["status"] == "pass", st
    assert cl.seen == ["S1", "S2"] and kinds == ["openai", "openai"]
    # 다시 돈 실행의 호출만 보인다(S2), 합계는 그 실행 기준
    assert [x["stage"] for x in st["calls"]] == ["S2"]
    assert st["totals"]["calls"] == 1 and st["totals"]["in_tokens"] == 900 and st["totals"]["tokens"] == "measured"
    assert st["plan"][0]["kind"] == "cone"


def test_flow_factory_rejects_script_and_mock(seta, tmp_path):
    c = TestClient(create_app(_cfg(), tmp_path / "ui"))
    for k in ("script", "mock"):
        r = c.post("/api/flow/start", json={"path": str(seta / "plate_s000"), "llm": k})
        assert r.status_code == 400 and "워크플로우" in r.json()["error"]
    r = c.post("/api/flow/start", json={"path": str(seta / "plate_s000"), "file": "nothing.dxf"})
    assert r.status_code == 400 and "plate_s000.dxf" in r.json()["error"]
    r = c.post("/api/flow/regions", json={"regions": []})
    assert r.status_code == 400


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.mark.skipif(shutil.which("node") is None and not Path("/opt/node22/bin/node").exists(), reason="node 없음")
def test_screen_flow_mode(seta, tmp_path):
    import uvicorn
    cfg = _cfg()
    cfg.setdefault("ui", {})["upload_dir"] = str(tmp_path / "up")
    app = create_app(cfg, tmp_path / "ui", flow_factory=lambda src, kind, rec: None)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=_free_port(), log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    node = shutil.which("node") or "/opt/node22/bin/node"
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "js" / "smoke_flowmode.js"), f"http://127.0.0.1:{srv.config.port}",
                            str(seta / "plate_s000"), str(STATIC / "index.html")],
                           capture_output=True, text=True, timeout=600, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        res = json.loads(line)
    except json.JSONDecodeError:
        res = {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}
    assert "fatal" not in res, res
    assert res["init_ok"] and res["mode"] == "flow" and res["tab"] == "flow"
    assert res["labels"] == ["① 도면 넣기", "② 영역 확인", "③ LLM 계획", "④ 검증·3D", "⑤ 내려받기"]
    assert res["start_step"] == 1 and res["uploaded"] == 1 and res["started"]
    assert res["stop_status"] == "needs_region_check" and res["stop_step"] == 2 and res["stop_hl"] == "btnFlowConfirm"
    assert res["region_rows"] >= 4 and res["rects"] >= 4 and res["box_enabled"]
    assert res["added"] == res["region_rows"] + 1 and res["added_view"] is None   # 세 뷰가 다 있으면 뷰 이름 비움
    assert res["after_delete"] == res["region_rows"]
    assert res["end_status"] == "pass" and res["end_step"] == 5 and res["end_done"]
    assert res["plan_lines"] >= 1 and res["verify_lines"] >= 3 and "LLM none" in res["calls_text"]
    assert set(res["links"]) >= {"model.glb", "report.json", "plan.json"}
    assert res["model_instances"] == 1 and "통과" in res["end_line"]
