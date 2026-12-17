"""R6 LLM 어댑터·판단 통로 시험.
완료 기준: 전 LLM 자리 왕복 성공, 형식 오류 재요청 시험 통과, replay 결과 원 실행과 100% 일치,
오류 비율 20% Mock에서 오류가 사람 확인 큐로 가는 비율 기록."""
import base64
import json
from pathlib import Path

import httpx
import pytest

from eqtwin.cli import main
from eqtwin.llm import (LLMError, LLMRequest, LLMResolver, Message, MockClient, OpenAIClient, RawHTTPClient,
                        RecordingClient, ReplayClient, build_resolver, envelope_text, extract_json, make_client,
                        parse_envelope, perturb, serialize_context)
from eqtwin.llm.protocol import PROMPTS_DIR
from eqtwin.sites.base import Proposal, SiteInput
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from mock import eval_llm as E
from mock.build import write_bundle

REG = SiteRegistry.load()
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    root = tmp_path_factory.mktemp("r6")
    return [write_bundle(root, "m1", "d1", 1), write_bundle(root, "m2", "d0", 2)]


class Scripted:
    """정해진 답 글자를 순서대로 돌려주는 클라이언트."""
    name = "scripted"

    def __init__(self, texts):
        self.texts = list(texts)
        self.reqs = []

    def complete(self, req):
        from eqtwin.llm import LLMResponse
        self.reqs.append(req)
        return LLMResponse(self.texts.pop(0))


S08_IN = {"unit_key": "U02", "nearby_texts": [], "bom_rows": [{"item": "2", "name": "X AXIS"}]}
S08_OK = {"name": "X AXIS", "function_class": "linear_axis"}


# ---- JSON 약속 규약 ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ('설명\n```json\n{"output": {"a": 1}, "confidence": 0.9}\n```', {"output": {"a": 1}, "confidence": 0.9}),
    ('```json\n{"x": 1}\n```\n고침:\n```json\n{"x": 2}\n```', {"x": 2}),
    ('끝에 객체 {"output": {"s": "중괄호 } 포함"}, "confidence": 1}', {"output": {"s": "중괄호 } 포함"}, "confidence": 1}),
    ('```\n{"y": [1, 2]}\n```', {"y": [1, 2]}),
])
def test_extract_json(text, want):
    obj, err = extract_json(text)
    assert err is None and obj == want


@pytest.mark.parametrize("text", ["JSON이 없는 답", '```json\n{"a": 1,,}\n```', "```json\n[1, 2]"])
def test_extract_json_fail(text):
    obj, err = extract_json(text)
    assert obj is None and err


def test_parse_envelope():
    out, conf, ev, err, ab = parse_envelope({"output": {"a": 1}, "confidence": 0.7, "evidence": ["e"]})
    assert out == {"a": 1} and conf == 0.7 and ev == ["e"] and err is None and not ab
    assert parse_envelope({"output": None, "confidence": 0})[4] is True          # 답 보류
    assert parse_envelope({"a": 1})[3]                                           # output 없음 → 오류
    assert parse_envelope({"output": {}, "confidence": "높음"})[3]                # 신뢰도 형식 오류
    assert parse_envelope({"output": {}, "confidence": 1.7})[1] == 1.0           # 0~1로 자름


def test_prompts_all_present():
    names = [sd.prompt for sd in REG.all() if sd.prompt]
    assert len(names) == 20  # R11 S26 추가
    for n in names:
        t = (PROMPTS_DIR / n).read_text(encoding="utf-8")
        assert "{{context}}" in t and "{{schema}}" in t and "{{scope_id}}" in t
    assert main(["llm", "prompts"]) == 0


def test_build_messages_have_schema_and_context():
    r = LLMResolver(None, REG)
    msgs = r.build(REG.get("S08"), SiteInput(site_id="S08", scope_id="unit:U02", context=S08_IN))
    assert [m.role for m in msgs] == ["system", "user"]
    assert "function_class" in msgs[1].text and "X AXIS" in msgs[1].text and "unit:U02" in msgs[1].text
    assert "{{" not in msgs[0].text + msgs[1].text


def test_serialize_context_truncates():
    big = {"rows": [{"i": i, "t": "x" * 50} for i in range(2000)]}
    t = serialize_context(big, max_chars=5000)
    assert len(t) <= 5000 + 10


# ---- 재요청 ------------------------------------------------------------------------------------
def _resolve(texts, site="S08", ctx=None, retries=2):
    c = Scripted(texts)
    r = LLMResolver(c, REG, max_retries=retries)
    p = r.resolve(REG.get(site), SiteInput(site_id=site, scope_id="unit:U02", context=ctx or S08_IN))
    return p, r.trace[-1], c


def test_retry_after_format_error():
    p, tr, c = _resolve(["설명만 있고 JSON이 없음", envelope_text(S08_OK, 0.9, ["품명"])])
    assert p.output == S08_OK and p.confidence == 0.9 and tr["outcome"] == "ok" and tr["attempts"] == 2
    second = c.reqs[1].messages
    assert second[-2].role == "assistant" and "JSON" in second[-1].text      # 오류 내용을 붙여 다시 물음


def test_retry_after_contract_error():
    bad = envelope_text({"name": "X AXIS", "function_class": "robot"}, 0.9, [])
    p, tr, c = _resolve([bad, envelope_text(S08_OK, 0.85, [])])
    assert p.output == S08_OK and tr["attempts"] == 2
    assert "function_class" in c.reqs[1].messages[-1].text


def test_retry_exhausted_goes_to_human():
    p, tr, _ = _resolve(["a", "b", "c"])
    assert p.confidence == 0.0 and tr["outcome"] == "format_fail" and tr["attempts"] == 3
    runner = SiteRunner(REG, {"llm": LLMResolver(Scripted(["a", "b", "c"]), REG)}, overrides={"S08": ["llm", "human"]})
    d = runner.run(SiteInput(site_id="S08", scope_id="unit:U02", context=S08_IN))
    assert not d.accepted and d.queued_key == "S08|unit:U02"


def test_abstain_and_low_confidence():
    p, tr, _ = _resolve([envelope_text(None, 0.0, ["근거 없음"])])
    assert p is None and tr["outcome"] == "abstain"
    runner = SiteRunner(REG, {"llm": LLMResolver(Scripted([envelope_text(S08_OK, 0.5, [])]), REG)},
                        overrides={"S08": ["llm", "human"]})
    d = runner.run(SiteInput(site_id="S08", scope_id="unit:U02", context=S08_IN))
    assert not d.accepted and d.queued_key                                     # 임계값 0.8 미달 → 사람 큐


def test_validator_error_triggers_retry():
    # S20 검증: fixed인데 axis가 있으면 오류 → 재요청
    ctx = {"unit_key": "U01", "function_class": "frame", "bom_rows": []}
    bad = envelope_text({"type": "prismatic", "axis": [0.0, 0.0, 0.0]}, 0.9, [])
    good = envelope_text({"type": "fixed", "axis": None}, 0.9, [])
    p, tr, c = _resolve([bad, good], site="S20", ctx=ctx)
    assert tr["attempts"] == 2 and p.output == {"type": "fixed", "axis": None}


def test_client_error_is_proposal_zero():
    class Boom:
        name = "boom"

        def complete(self, req):
            raise LLMError("연결 실패")
    r = LLMResolver(Boom(), REG)
    p = r.resolve(REG.get("S08"), SiteInput(site_id="S08", scope_id="unit:U02", context=S08_IN))
    assert p.confidence == 0.0 and r.trace[-1]["outcome"] == "client_error"


# ---- Mock ------------------------------------------------------------------------------------
def test_mock_deterministic_and_kinds():
    truth = {"type": "prismatic", "axis": [1.0, 0.0, 0.0]}
    m = MockClient(lambda s, sc: truth, error_rate=1.0, seed=3)
    kinds = set()
    for i in range(40):
        req = LLMRequest([Message("user", "x")], meta={"site_id": "S20", "scope_id": f"unit:U{i:02d}", "attempt": 0})
        a, b = m.complete(req), m.complete(req)
        assert a.text == b.text
        kinds.add(a.usage["mock_kind"])
    assert kinds == {"format", "schema", "wrong_low", "wrong_high"}
    assert MockClient(lambda s, sc: None).complete(req).usage["mock_kind"] == "abstain"


def test_perturb_changes_value_keeps_type():
    import random
    for obj in ({"sheet_type": "ga"}, {"type": "fixed", "axis": None}, {"rows": [1, 2]}, {"a": 2.0}):
        p = perturb(obj, random.Random(0))
        assert p != obj and set(p) == set(obj)


# ---- HTTP 클라이언트 (httpx.MockTransport, 네트워크 없음) -----------------------------------------
def test_openai_client_request_and_image(monkeypatch):
    monkeypatch.setenv("EQTWIN_LLM_KEY", "k-test")
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "m1", "choices": [{"message": {"content": "답 ```json\n{}\n```"}}],
                                         "usage": {"total_tokens": 10}})
    c = OpenAIClient("http://llm.local/v1", "m1", net_retries=0, transport=httpx.MockTransport(handler))
    res = c.complete(LLMRequest([Message("system", "s"), Message("user", "u", [PNG])]))
    assert seen["url"] == "http://llm.local/v1/chat/completions" and seen["auth"] == "Bearer k-test"
    user = seen["body"]["messages"][1]["content"]
    assert user[0] == {"type": "text", "text": "u"} and user[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert seen["body"]["messages"][0] == {"role": "system", "content": "s"}
    assert res.text.startswith("답") and res.usage["total_tokens"] == 10 and res.model == "m1"


def test_openai_client_retries_then_fails(monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503, text="busy") if len(calls) < 3 else httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}]})
    c = OpenAIClient("http://llm.local/v1", "m", net_retries=2, backoff_s=0.0, transport=httpx.MockTransport(handler))
    assert c.complete(LLMRequest([Message("user", "u")])).text == "ok" and len(calls) == 3
    c401 = OpenAIClient("http://llm.local/v1", "m", net_retries=2, backoff_s=0.0,
                        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="no key")))
    with pytest.raises(LLMError, match="401"):
        c401.complete(LLMRequest([Message("user", "u")]))
    bad = OpenAIClient("http://llm.local/v1", "m", net_retries=0,
                       transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"x": 1})))
    with pytest.raises(LLMError, match="choices"):
        bad.complete(LLMRequest([Message("user", "u")]))


def test_rawhttp_client(monkeypatch):
    monkeypatch.setenv("EQTWIN_LLM_KEY", "k2")
    seen = {}

    def handler(request):
        seen["h"] = request.headers.get("x-api-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {"outputs": [{"text": "결과"}]}})
    c = RawHTTPClient("http://llm.local/gen", {"model": "{{model}}", "input": {"prompt": "{{prompt}}",
                                                                              "imgs": "{{images_b64}}"}},
                      "data.outputs.0.text", headers={"X-API-Key": "{{api_key}}"}, model="mm",
                      net_retries=0, transport=httpx.MockTransport(handler))
    res = c.complete(LLMRequest([Message("system", "규칙"), Message("user", "질문", [PNG])]))
    assert res.text == "결과" and seen["h"] == "k2"
    assert seen["body"]["model"] == "mm" and "[user]\n질문" in seen["body"]["input"]["prompt"]
    assert seen["body"]["input"]["imgs"] == [base64.b64encode(PNG).decode()]


def test_make_client_kinds(tmp_path):
    assert make_client({"llm": {"client": "none"}}) is None
    assert isinstance(make_client({"llm": {"client": "mock"}}), MockClient)
    with pytest.raises(LLMError):
        make_client({"llm": {"client": "openai", "openai": {"base_url": ""}}})
    with pytest.raises(LLMError):
        make_client({"llm": {"client": "replay"}})
    rec = make_client({"llm": {"client": "mock"}}, record_path=tmp_path / "x.jsonl")
    assert isinstance(rec, RecordingClient)


# ---- 기록·replay ------------------------------------------------------------------------------
def test_record_and_replay(tmp_path):
    log = tmp_path / "calls.jsonl"
    m = MockClient(lambda s, sc: S08_OK, error_rate=0.5, seed=1)
    r1 = LLMResolver(RecordingClient(m, log), REG)
    outs1 = [r1.resolve(REG.get("S08"), SiteInput(site_id="S08", scope_id=f"unit:U{i}", context=S08_IN))
             for i in range(10)]
    rp = ReplayClient(log)
    r2 = LLMResolver(rp, REG)
    outs2 = [r2.resolve(REG.get("S08"), SiteInput(site_id="S08", scope_id=f"unit:U{i}", context=S08_IN))
             for i in range(10)]
    assert [(p.output, p.confidence) if p else None for p in outs1] == \
           [(p.output, p.confidence) if p else None for p in outs2]
    assert rp.misses == [] and r1.trace == r2.trace
    rec = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert {"key", "site_id", "scope_id", "attempt", "messages", "text"} <= set(rec)
    # 입력이 바뀌면 기록에 없음 → 호출 실패 → 사람 큐로
    p = r2.resolve(REG.get("S08"), SiteInput(site_id="S08", scope_id="unit:U99", context=S08_IN))
    assert p.confidence == 0.0 and rp.misses


# ---- 정답 없는 자리(S22·S23·S25) 합성 왕복, 묶음 측정 -------------------------------------------
def test_synthetic_sites_roundtrip():
    rows = E.synth_roundtrip(0.0)
    assert [r["site"] for r in rows] == ["S22", "S23", "S25"]
    assert all(r["accepted"] and r["score"] == 1.0 for r in rows)


def test_llm_single_all_labeled_sites(bundles):
    a = E.llm_single(bundles[0].parent, 0.0, bundles=bundles)
    sites = {i["site"] for i in a["items"]}
    assert sites == set(E.LABELED_LLM_SITES)
    assert all(i["outcome"] == "ok" and i["accepted"] and i["score"] == 1.0 for i in a["items"])


def test_error_injection_records_routing(bundles):
    b = E.llm_single(bundles[0].parent, 0.2, bundles=bundles)
    s = E.summarize(b["items"])
    assert s["first_response_error"] > 0 and s["max_attempts"] <= 3
    assert s["recovered_by_retry"] >= 1
    assert all(v.get("accepted_wrong", 0) == 0 for k, v in s["by_first_kind"].items() if k in ("ok", "wrong_low"))
    assert s["by_first_kind"].get("wrong_low", {}).get("to_human", 0) >= 0


def test_pipeline_replay_identical(bundles):
    c = E.record_replay(bundles[0].parent, 0.2, bundles=bundles)
    assert c["identical"] == c["bundles"] == 2 and c["replay_misses"] == 0 and c["completed"] == 2


def test_cli_pipeline_llm_mock_then_replay(bundles, tmp_path):
    b = bundles[1]
    o1, o2 = tmp_path / "a", tmp_path / "b"
    assert main(["pipeline", str(b), "--out", str(o1), "--llm", "mock", "--fixture", str(b / "labels.json"),
                 "--fixture-sites", ""]) == 0
    assert (o1 / "llm" / "calls.jsonl").exists() and (o1 / "llm" / "trace.json").exists()
    assert main(["pipeline", str(b), "--out", str(o2), "--llm", "replay",
                 "--replay", str(o1 / "llm" / "calls.jsonl")]) == 0
    s1 = json.loads((o1 / "spec.json").read_text(encoding="utf-8"))
    s2 = json.loads((o2 / "spec.json").read_text(encoding="utf-8"))
    assert s1 == s2
    assert json.loads((o1 / "human_queue.json").read_text(encoding="utf-8")) == []


def test_cli_llm_ping_mock():
    assert main(["llm", "ping", "--client", "mock"]) == 0
    assert main(["llm", "ping", "--client", "mock", "--image"]) == 0
    assert main(["llm", "show", "S08"]) == 0
