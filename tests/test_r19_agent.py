"""R19 LLM 주도 에이전트(agent-1.0): 도구 호출 형식·루프 끝 코드·자기 수정·기록/재생.

대본 작업자(mock.agent_script.ScriptedAgent)는 정답을 아는 가짜 LLM이다. 여기 점수는 '통로가 끝까지 돈다'는 확인일 뿐
품질 근거가 아니다(품질은 사내 LLM으로 agent-bench).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eqtwin.agent import END_CODES, TOOLS, Agent, Work, catalog, parse_call, run_agent
from eqtwin.agent.state import AgentError
from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.llm import LLMError
from eqtwin.llm.base import LLMResponse
from eqtwin.pipeline.session import dxf_files
from mock.agent_script import ScriptedAgent, make_sets


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    return make_sets(tmp_path_factory.mktemp("agent_sets"), quick=True)


@pytest.fixture(scope="module")
def cfg():
    return load_config(None)


def _one(sets, kind):
    return next(v for v in sets.values() if v["kind"] == kind)


class Fixed:
    """같은 답만 내는 LLM(경로 시험용)."""

    def __init__(self, texts):
        self.texts = list(texts)
        self.i = 0

    def complete(self, req):
        if "[작업 보고 요청]" in req.messages[-1].text:
            return LLMResponse("보고: 시험용 고정 응답이라 진행하지 못했습니다.")
        t = self.texts[min(self.i, len(self.texts) - 1)]
        self.i += 1
        return LLMResponse(t)


class Broken:
    def complete(self, req):
        raise LLMError("연결 거부(시험)")


# 형식 ----------------------------------------------------------------------------------------
def test_parse_call_cases():
    c, e = parse_call('정면도를 봅니다.\n{"tool": "look", "args": {"sheet": "A"}, "why": "확인"}')
    assert e is None and c == {"tool": "look", "args": {"sheet": "A"}, "why": "확인"}
    c, e = parse_call('```json\n{"tool":"sheets","args":{}}\n```')
    assert e is None and c["tool"] == "sheets" and c["why"] == ""
    c, e = parse_call('{"tool": "sheets"}')
    assert e is None and c["args"] == {}
    for bad in ("JSON 없이 설명만", '{"tool": "rm_rf", "args": {}}', '{"tool": "look", "args": [1]}', ""):
        c, e = parse_call(bad)
        assert c is None and e


def test_catalog_lists_every_tool_and_no_code_tool():
    text = catalog()
    for name in TOOLS:
        assert name in text
    assert "done" in text and "give_up" in text
    assert not any(k in TOOLS for k in ("python", "exec", "eval", "run_code", "shell"))
    assert len(TOOLS) >= 18


def test_nbox_maps_top_left_image_to_drawing(sets):
    w = Work(dxf_files(_one(sets, "part")["dir"]))
    sh = next(iter(w.sheets.values()))
    full = w.box_arg({"nbox": [0, 0, 1, 1]}, sh)
    half = w.box_arg({"nbox": [0, 0, 0.5, 0.5]}, sh)
    assert half[0] == pytest.approx(full[0]) and half[3] == pytest.approx(full[3])       # 왼쪽 위 = x 최소·y 최대
    assert half[2] == pytest.approx((full[0] + full[2]) / 2)
    assert half[1] == pytest.approx((full[1] + full[3]) / 2)
    with pytest.raises(AgentError):
        w.box_arg({"nbox": [0, 0, 1, 1], "of": "L9"}, sh)
    with pytest.raises(AgentError):
        w.box_arg({"box": [0, 0, 0, 10]}, sh)


# 대본 작업자: 단품·조립·배치 --------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["part", "assembly", "layout"])
def test_scripted_reaches_verify_pass(sets, cfg, kind, tmp_path):
    s = _one(sets, kind)
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"]), tmp_path)
    assert res.end == "done" and res.stage == 5
    assert res.verify["score"] >= cfg["agent"]["verify_pass"]
    assert res.format_errors == 0 and res.tool_errors == 0
    for f in ("agent/trace.jsonl", "agent/result.json", "agent/report.txt", "agent/state.json", "spec.json",
              "model.glb"):
        assert (tmp_path / f).exists(), f
    lines = (tmp_path / "agent/trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(res.steps) and all("why" in json.loads(x) for x in lines)
    summ = json.loads((tmp_path / "agent/result.json").read_text(encoding="utf-8"))
    assert summ["end"] == "done" and summ["pass"] is True


def test_part_excludes_notes_sheet(sets, cfg):
    s = _one(sets, "part")
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"]))
    types = res.summary()["sheet_types"]
    assert "excluded" in types.values() and "part" in types.values()
    assert all(u.sheet == s["truth"]["model"] for u in res.work.units.values())


# 오류 주입 → 스스로 고침 -------------------------------------------------------------------------
def test_fault_format_retry(sets, cfg):
    s = _one(sets, "part")
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"], ["format"]))
    assert res.end == "done" and res.format_errors == 1


def test_fault_wrong_box_is_fixed(sets, cfg):
    s = _one(sets, "part")
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"], ["wrong_box"]))
    scores = [st.result.get("score") for st in res.steps if st.tool == "verify" and st.ok]
    assert scores[0] < cfg["agent"]["verify_pass"] <= scores[-1]
    assert res.end == "done"


@pytest.mark.parametrize("kind", ["part", "assembly"])
def test_fault_wrong_shape_is_fixed(sets, cfg, kind):
    s = _one(sets, kind)
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"], ["wrong_shape"]))
    assert res.end == "done" and res.verify["score"] >= cfg["agent"]["verify_pass"]
    if kind == "part":      # 단품은 상자 후보면 대조 미달 → 다시 고름. 조립은 상자여도 기준을 넘을 수 있다
        assert sum(1 for st in res.steps if st.tool == "set_shape") > len(res.work.units)


def test_fault_give_up_reports(sets, cfg, tmp_path):
    s = _one(sets, "part")
    res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"], ["give_up"]), tmp_path)
    assert res.end == "give_up" and res.stage == 1 and res.report
    assert not (tmp_path / "model.glb").exists()


# 끝 코드 ---------------------------------------------------------------------------------------
def test_cap_steps_still_builds_and_reports(sets, cfg, tmp_path):
    s = _one(sets, "part")
    c = dict(cfg)
    c["agent"] = {**cfg["agent"], "max_steps": 8}
    res = run_agent(dxf_files(s["dir"]), c, ScriptedAgent(s["truth"]), tmp_path)
    assert res.end == "cap_steps" and len(res.steps) == 8
    assert res.report and (tmp_path / "agent/report.txt").read_text(encoding="utf-8").strip()


def test_no_llm(sets, cfg, tmp_path):
    res = run_agent(dxf_files(_one(sets, "part")["dir"]), cfg, None, tmp_path)
    assert res.end == "no_llm" and res.stage == 0 and "LLM" in res.report


def test_llm_error(sets, cfg):
    res = run_agent(dxf_files(_one(sets, "part")["dir"]), cfg, Broken())
    assert res.end == "llm_error" and res.steps[-1].tool == "llm_error"
    assert "연결" in res.report


def test_format_fail(sets, cfg):
    res = run_agent(dxf_files(_one(sets, "part")["dir"]), cfg, Fixed(["설명만 하고 JSON은 안 줍니다."]))
    assert res.end == "format_fail"
    assert res.format_errors == 2 * (cfg["agent"]["format_retries"] + 1)


def test_done_refused_then_done_low(sets, cfg):
    res = run_agent(dxf_files(_one(sets, "part")["dir"]), cfg,
                    Fixed(['{"tool": "done", "args": {}, "why": "끝"}']))
    assert res.end == "done_low"
    assert [st.ok for st in res.steps] == [False, True]


def test_stop_and_inbox(sets, cfg):
    s = _one(sets, "part")
    box = [["유닛은 하나만"]]
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 4

    res = Agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"]), inbox=lambda: box.pop() if box else [],
                stop=stop).run()
    assert res.end == "stopped" and res.instructions == 1
    assert all(st.instruction == "유닛은 하나만" for st in res.steps)


def test_end_codes_complete():
    assert set(END_CODES) == {"done", "done_low", "give_up", "cap_steps", "cap_time", "format_fail", "llm_error",
                              "no_llm", "stopped"}


# CLI·기록 재생 --------------------------------------------------------------------------------
def test_cli_record_then_replay_same(tmp_path):
    root = tmp_path / "sets"
    assert main(["mock", "agent-sets", "--quick", "--out", str(root)]) == 0
    src = root / "part_m4_d0_s000"
    assert (src / "truth.json").exists()
    a, b = tmp_path / "a", tmp_path / "b"
    assert main(["agent", str(src), "--out", str(a), "--llm", "script", "--faults", "wrong_box"]) == 0
    rec = a / "llm" / "calls.jsonl"
    assert rec.exists() and len(rec.read_text(encoding="utf-8").splitlines()) >= 10
    assert main(["agent", str(src), "--out", str(b), "--llm", "replay", "--replay", str(rec)]) == 0
    ra = json.loads((a / "agent/result.json").read_text(encoding="utf-8"))
    rb = json.loads((b / "agent/result.json").read_text(encoding="utf-8"))
    ra.pop("seconds"), rb.pop("seconds"), ra.pop("llm_seconds"), rb.pop("llm_seconds")
    assert ra == rb
    assert (a / "spec.json").read_text(encoding="utf-8") == (b / "spec.json").read_text(encoding="utf-8")
    ta = [json.loads(x)["tool"] for x in (a / "agent/trace.jsonl").read_text(encoding="utf-8").splitlines()]
    tb = [json.loads(x)["tool"] for x in (b / "agent/trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ta == tb


def test_cli_script_needs_truth(tmp_path):
    src = tmp_path / "x"
    src.mkdir()
    (src / "a.dxf").write_text("0\nEOF\n", encoding="utf-8")
    assert main(["agent", str(src), "--out", str(tmp_path / "o"), "--llm", "script"]) == 1


def test_agent_prompt_rules():
    from eqtwin.agent.loop import system_prompt
    p = system_prompt()
    assert "{tools}" not in p and "rule_opinion" in p and "JSON" in p
