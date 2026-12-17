"""R20 작업대 LLM 작업자 방식: 과정 화면 API·자연어 지시·멈추기·이어서 하기·내려받기, 화면(app.js) 흐름 막대.

대본 작업자(mock.agent_script.ScriptedAgent)를 agent_factory로 꽂는다(eqtwin은 mock을 모름, cli ui --llm script와 같은 방식).
여기 점수는 화면·API 통로 확인일 뿐 품질 근거가 아니다(품질은 사내 LLM으로 agent-bench).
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

from eqtwin.cli import _script_factory
from eqtwin.config import load_config
from eqtwin.llm import RecordingClient
from eqtwin.ui.app import create_app
from mock.agent_script import ScriptedAgent, make_sets

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    out = make_sets(tmp_path_factory.mktemp("r20_sets"), quick=True)
    for v in out.values():          # cli mock agent-sets와 같이 정답을 폴더에 둔다(대본 작업자가 읽음)
        (v["dir"] / "truth.json").write_text(json.dumps(v["truth"], ensure_ascii=False), encoding="utf-8")
    return out


def _one(sets, kind):
    return next(v for v in sets.values() if v["kind"] == kind)


def _cfg(mode="agent", up=None):
    c = load_config(None)
    c["agent"] = {**(c.get("agent") or {}), "mode": mode}
    if up is not None:
        c.setdefault("ui", {})["upload_dir"] = str(up)
    return c


class Slow:
    """대본 작업자를 한 단계씩 늦춘다(일하는 중 지시·멈추기 시험용)."""

    def __init__(self, inner, delay=0.15):
        self.inner, self.delay = inner, delay

    def complete(self, req):
        time.sleep(self.delay)
        return self.inner.complete(req)


def _slow_factory(delay=0.15):
    def make(src, kind, rec):
        tr = json.loads((Path(src) / "truth.json").read_text(encoding="utf-8"))
        return RecordingClient(Slow(ScriptedAgent(tr), delay), rec)
    return make


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(_cfg(), tmp_path / "ui", agent_factory=_script_factory()))


def test_state_mode_and_idle(client):
    st = client.get("/api/state").json()
    assert st["mode"] == "agent" and st["opened"] is False
    assert st["agent"]["status"] == "idle" and st["agent"]["run"] == 0


def test_agent_run_part_to_done(client, sets):
    d = _one(sets, "part")["dir"]
    r = client.post("/api/agent/start", json={"path": str(d), "instr": ["메모 도면은 빼"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "running" and r.json()["instructions"] == ["메모 도면은 빼"]
    st = client.app.state.job.wait(120)
    assert st["status"] == "finished" and st["error"] is None
    assert st["result"]["end"] == "done" and st["pass"] is True and st["stage"] == 5
    steps = client.get("/api/agent/state").json()["steps"]
    assert steps and all({"n", "tool", "why", "ok", "stage"} <= set(x) for x in steps)
    assert all(x["why"] for x in steps)            # 단계마다 이유가 보인다
    assert steps[-1]["tool"] == "done"
    # since: 뒤쪽만
    tail = client.get(f"/api/agent/state?since={len(steps) - 2}").json()["steps"]
    assert [x["n"] for x in tail] == [x["n"] for x in steps[-2:]]
    # 그림: 도면을 본 단계의 그림을 PNG로
    imgs = [im for x in steps for im in x.get("images", [])]
    assert imgs
    n, k = imgs[0].split("/")
    g = client.get(f"/api/agent/img/{n}/{k}.png")
    assert g.status_code == 200 and g.content[:4] == b"\x89PNG"
    assert client.get("/api/agent/img/999/0.png").status_code == 400
    # 3D
    m = client.get("/api/agent/model").json()
    assert m["instances"] and m["meshes"]
    # 내려받기
    assert {"spec.json", "model.glb", "report.txt", "trace.jsonl", "result.json", "calls.jsonl"} <= set(st["files"])
    sp = client.get("/api/agent/file/spec.json")
    assert sp.status_code == 200 and json.loads(sp.content)["units"]
    assert client.get("/api/agent/file/model.glb").content[:4] == b"glTF"
    assert client.get("/api/agent/file/../config.yaml").status_code in (400, 404)
    assert client.get("/api/agent/file/secret.txt").status_code == 400
    assert "보고" in st["report"] or st["report"]


def test_instr_while_running_and_stop(tmp_path, sets):
    c = TestClient(create_app(_cfg(), tmp_path / "ui", agent_factory=_slow_factory(0.2)))
    d = _one(sets, "assembly")["dir"]
    assert c.post("/api/agent/start", json={"path": str(d)}).status_code == 200
    # 일하는 중이면 다시 시작 못 함
    assert c.post("/api/agent/start", json={"path": str(d)}).status_code == 400
    r = c.post("/api/agent/instr", json={"text": "모터는 원기둥으로"}).json()
    assert r["queued"] == "running"
    t0 = time.time()
    while time.time() - t0 < 30:
        st = c.get("/api/agent/state").json()
        if any(x.get("instruction") for x in st["steps"]):
            break
        time.sleep(0.1)
    assert any(x.get("instruction") == "모터는 원기둥으로" for x in st["steps"])     # 다음 단계가 지시를 받았다
    assert "모터는 원기둥으로" in st["instructions"]
    c.post("/api/agent/stop")
    st = c.app.state.job.wait(60)
    assert st["status"] == "finished" and st["result"]["end"] == "stopped"
    assert st["files"] and "report.txt" in st["files"]          # 멈춰도 그때까지의 보고·명세를 남긴다
    assert c.post("/api/agent/instr", json={"text": "  "}).status_code == 400


def test_pending_instr_and_continue(client, sets):
    d = _one(sets, "part")["dir"]
    client.post("/api/agent/start", json={"path": str(d)})
    st1 = client.app.state.job.wait(120)
    r = client.post("/api/agent/instr", json={"text": "구멍 지름을 다시 봐"}).json()
    assert r["queued"] == "next" and r["pending"] == ["구멍 지름을 다시 봐"]
    r = client.post("/api/agent/start", json={"path": str(d), "cont": True, "instr": ["끝나면 바로 보고"]})
    assert r.status_code == 200, r.text
    st2 = client.app.state.job.wait(120)
    assert st2["run"] == 2 and st2["instructions"] == ["구멍 지름을 다시 봐", "끝나면 바로 보고"]
    assert st2["pending"] == [] and st2["result"]["end"] in ("done", "done_low")
    assert len(st2["units"]) == len(st1["units"])                 # 이어서 하기 = 앞 작업 상태 그대로에서
    # 처음부터 다시: 같은 폴더면 지시 유지, 실행 번호 1
    st3 = client.post("/api/agent/start", json={"path": str(d)}).json()
    client.app.state.job.wait(120)
    assert st3["run"] == 1 and st3["instructions"][:2] == ["구멍 지름을 다시 봐", "끝나면 바로 보고"]


def test_start_errors(client, sets, tmp_path):
    assert client.post("/api/agent/start", json={"path": str(tmp_path / "없음")}).status_code == 400
    empty = tmp_path / "empty"
    empty.mkdir()
    assert client.post("/api/agent/start", json={"path": str(empty)}).status_code == 400
    # 이어서 할 앞 실행 없음
    r = client.post("/api/agent/start", json={"path": str(_one(sets, "part")["dir"]), "cont": True})
    assert r.status_code == 400 and "이어서" in r.json()["error"]
    # truth.json 없는 폴더에 script
    nd = tmp_path / "plain"
    nd.mkdir()
    for p in Path(_one(sets, "part")["dir"]).glob("*.dxf"):
        shutil.copy(p, nd / p.name)
    r = client.post("/api/agent/start", json={"path": str(nd)})
    assert r.status_code == 400 and "truth.json" in r.json()["error"]


def test_default_factory_rejects_mock(tmp_path, sets):
    c = TestClient(create_app(_cfg(), tmp_path / "ui"))
    r = c.post("/api/agent/start", json={"path": str(_one(sets, "part")["dir"]), "llm": "mock"})
    assert r.status_code == 400


def test_none_llm_ends_no_llm(tmp_path, sets):
    c = TestClient(create_app(_cfg(), tmp_path / "ui"))
    r = c.post("/api/agent/start", json={"path": str(_one(sets, "part")["dir"]), "llm": "none"})
    assert r.status_code == 200, r.text
    st = c.app.state.job.wait(60)
    assert st["result"]["end"] == "no_llm" and "report.txt" in st["files"]


def test_start_folder_not_opened_in_agent_mode(tmp_path, sets):
    d = _one(sets, "part")["dir"]
    c = TestClient(create_app(_cfg(), tmp_path / "ui", start=d, agent_factory=_script_factory()))
    st = c.get("/api/state").json()
    assert st["opened"] is False and st["start"] == str(d) and st["mode"] == "agent"


def test_html_has_agent_parts():
    h = (STATIC / "index.html").read_text(encoding="utf-8")
    for i in ("btnAgent", "btnAgentStop", "btnAgentInstr", "btnAgentCont", "btnAgentRestart", "agentInstr",
              "agentSteps", "agentReport", "agentFiles", "agentImg", "optMode"):
        assert f'id="{i}"' in h, i
    assert "LLM에게 3D 맡기기" in h and "지시 반영해 이어서 하기" in h


# 화면(app.js) ---------------------------------------------------------------------------------
def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def agent_smoke(folder: Path, work: Path, faults: str = "") -> dict:
    import uvicorn
    app = create_app(_cfg(up=Path(work) / "up"), work, agent_factory=_script_factory(faults or None))
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=_free_port(), log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    try:
        r = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "js" / "smoke_agent.js"),
                            f"http://127.0.0.1:{srv.config.port}", str(folder), str(STATIC / "index.html")],
                           capture_output=True, text=True, timeout=600, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_screen_drop_to_download(sets, tmp_path):
    r = agent_smoke(_one(sets, "assembly")["dir"], tmp_path / "ui")
    assert "fatal" not in r, r
    assert r["init_ok"] and r["start_step"] == 1 and "끌어다 놓" in r["start_todo"]
    assert r["labels"] == ["① 도면 넣기", "② LLM 실행", "③ 결과 확인", "④ 지시·다시 실행", "⑤ 내려받기"]
    assert r["uploaded"] >= 3 and r["started"] and r["tab"] == "agent"
    assert r["end"] == "done" and r["final_step"] == 5 and r["final_done"]
    assert all(c.endswith("done") for c in r["flow_bar"])
    assert r["rows"] >= 10 and r["rows_with_why"] == r["rows"] and r["thumbs"] >= 1
    assert r["img_shown"] and r["model_instances"] > 0
    assert set(r["links"]) >= {"spec.json", "model.glb", "report.txt"}
    # 끝난 뒤 지시 → ④(이어서 하기에 노란 테두리) → 이어서 하기 → 다시 ⑤
    assert r["after_instr_step"] == 4 and r["after_instr_act"] == "btnAgentCont"
    assert r["cont_run"] == 2 and r["cont_instructions"] == ["조립도 유닛 이름은 부품표 이름으로"]
    assert r["cont_final_step"] == 5
    # 방식 바꾸기: 판단 자리 방식 막대 이름
    assert r["sites_labels"][0] == "① 도면 넣기" and r["sites_labels"][1] == "② 고르기·진단"
