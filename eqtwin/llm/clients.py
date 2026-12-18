"""LLM 클라이언트 4종 + 기록 래퍼(llm-1.0).

| 클라이언트 | 용도 |
|---|---|
| MockClient | 밖에서 구조 시험. 정답(oracle)을 JSON 약속 형식으로 돌려주고, 정해진 비율로 형식 오류·틀린 답을 섞는다 |
| OpenAIClient | 사내 기본. OpenAI chat.completions 형식 HTTP(httpx). openai 패키지를 쓰지 않는다 |
| RawHTTPClient | OpenAI 형식이 아닐 때. 요청 본문 견본(body_template)과 응답 글자 경로(response_text_path)를 설정으로 지정 |
| ReplayClient | 기록(jsonl)을 그대로 다시 돌려준다. 사내 실행을 밖에서 재현하거나 결과 일치 확인 |
| RecordingClient | 어느 클라이언트든 감싸 요청·응답을 jsonl로 남긴다 |
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .base import (LLMError, LLMRequest, LLMResponse, dig, fill_template, headers_with_key, openai_messages,
                   short)

Oracle = Callable[[str, str], Optional[dict]]


# ---- Mock ---------------------------------------------------------------------------------
MOCK_ERROR_KINDS = ("format", "schema", "wrong_low", "wrong_high")
# 기본 오류 종류에는 넣지 않는 것: right_low = 맞는 값을 낮은 신뢰도로(채택 안 됨 → 사람 확인 큐에 맞는 제안이 올라감, R12 카드 시험)
MOCK_KINDS_ALL = MOCK_ERROR_KINDS + ("right_low",)


def perturb(obj: Any, rng: random.Random) -> Any:
    """출력 계약은 지키되 값이 틀린 답을 만든다: 숫자 하나를 바꾸거나, 목록 끝 항목을 뺀다."""
    out = copy.deepcopy(obj)
    nums: List[tuple] = []
    lists: List[tuple] = []
    strs: List[tuple] = []

    def walk(o, parent, key):
        if isinstance(o, bool):
            return
        if isinstance(o, (int, float)) and parent is not None:
            nums.append((parent, key))
        elif isinstance(o, str) and parent is not None:
            strs.append((parent, key))
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(v, o, k)
        elif isinstance(o, list):
            if o:
                lists.append((parent, key))
            for i, v in enumerate(o):
                walk(v, o, i)
    walk(out, None, None)
    if nums:
        parent, key = nums[rng.randrange(len(nums))]
        v = parent[key]
        parent[key] = type(v)(v * 1.3 + 50) if isinstance(v, int) else v * 1.3 + 50.0
    elif lists:
        parent, key = lists[rng.randrange(len(lists))]
        target = out if parent is None else parent[key]
        target.pop()
    elif strs:
        parent, key = strs[rng.randrange(len(strs))]
        v = parent[key]
        parent[key] = _SWAP.get(v, v + "_X")
    return out


# 열거값은 같은 열거의 다른 값으로 바꿔 출력 계약을 지킨 채 틀리게 한다
_CYCLES = [["ga", "assembly", "part", "layout", "excluded"], ["fixed", "prismatic", "revolute"],
           ["frame", "conveyor", "linear_axis", "rotary_axis", "gripper", "station", "cover", "cabinet", "other"],
           ["visible", "hidden", "center", "phantom", "dimension", "text", "border", "hatch", "other"],
           ["position", "state", "alarm", "speed"]]
_SWAP = {c[i]: c[(i + 1) % len(c)] for c in _CYCLES for i in range(len(c))}


def envelope_text(output: Any, confidence: float, evidence: List[str], preface: str = "판단 결과입니다.") -> str:
    body = json.dumps({"output": output, "confidence": confidence, "evidence": evidence}, ensure_ascii=False, indent=1)
    return f"{preface}\n```json\n{body}\n```"


class MockClient:
    """정답 함수(oracle)를 답으로 쓰는 가짜 LLM. 오류는 요청(자리·범위·시도 번호)마다 결정적으로 정해진다."""
    name = "mock"

    def __init__(self, oracle: Optional[Oracle] = None, error_rate: float = 0.0, seed: int = 0,
                 kinds=MOCK_ERROR_KINDS):
        self.oracle = oracle or (lambda s, sc: None)
        self.error_rate = error_rate
        self.seed = seed
        self.kinds = tuple(kinds)

    def complete(self, req: LLMRequest) -> LLMResponse:
        site, scope, attempt = req.meta.get("site_id", ""), req.meta.get("scope_id", ""), req.meta.get("attempt", 0)
        rng = random.Random(f"{self.seed}|{site}|{scope}|{attempt}")
        truth = self.oracle(site, scope)
        if truth is None:
            return LLMResponse(envelope_text(None, 0.0, ["주어진 자료로는 답할 근거가 없음"]),
                               usage={"mock_kind": "abstain"}, model="mock")
        kind = rng.choice(self.kinds) if rng.random() < self.error_rate else "ok"
        if kind == "format":
            text = "도면을 보면 정면 뷰 왼쪽 아래에 유닛이 있습니다. 결과는 위 설명과 같습니다."
        elif kind == "schema":
            text = envelope_text("형식이 맞지 않는 답", 0.9, ["mock 오류: 출력 계약 위반"])
        elif kind == "wrong_low":
            text = envelope_text(perturb(truth, rng), 0.4, ["mock 오류: 틀린 값, 낮은 신뢰도"])
        elif kind == "right_low":
            text = envelope_text(truth, 0.6, ["mock: 맞는 값, 낮은 신뢰도"])
        elif kind == "wrong_high":
            text = envelope_text(perturb(truth, rng), 0.92, ["mock 오류: 틀린 값, 높은 신뢰도"])
        else:
            text = envelope_text(truth, 0.95, ["mock oracle"])
        return LLMResponse(text, usage={"mock_kind": kind}, model="mock")


# ---- HTTP 공통 ------------------------------------------------------------------------------
def _http_client(timeout_s: float, transport=None, verify: Any = True):
    import httpx
    return httpx.Client(timeout=timeout_s, transport=transport, verify=verify)


def _post_json(client, url: str, body: dict, headers: Dict[str, str], net_retries: int, backoff_s: float) -> dict:
    import httpx
    last = None
    for i in range(net_retries + 1):
        try:
            r = client.post(url, json=body, headers=headers)
        except httpx.HTTPError as e:      # 연결 실패, 시간 초과
            last = f"{type(e).__name__}: {e}"
        else:
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError as e:
                    raise LLMError(f"응답이 JSON이 아님: {short(r.text)}") from e
            last = f"HTTP {r.status_code}: {short(r.text)}"
            if r.status_code not in (408, 409, 429, 500, 502, 503, 504):
                raise LLMError(last)       # 인증·요청 형식 오류는 다시 보내도 같다
        if i < net_retries:
            time.sleep(backoff_s * (2 ** i))
    raise LLMError(last or "알 수 없는 연결 오류")


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):   # 일부 서버는 content를 조각 목록으로 돌려줌
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return "" if content is None else str(content)


class OpenAIClient:
    """OpenAI chat.completions 형식. base_url 예: http://llm.example.local/v1 (끝에 /chat/completions를 붙임)."""
    name = "openai"

    def __init__(self, base_url: str, model: str, api_key_env: str = "EQTWIN_LLM_KEY", timeout_s: float = 120,
                 temperature: float = 0.0, extra_body: Optional[dict] = None, net_retries: int = 2,
                 backoff_s: float = 2.0, verify_tls: Any = True, transport=None):
        if not base_url:
            raise LLMError("llm.openai.base_url이 비어 있음 (config/inhouse.yaml)")
        self.url = base_url.rstrip("/")
        if not self.url.endswith("/chat/completions"):
            self.url += "/chat/completions"
        self.model = model
        self.key = os.environ.get(api_key_env) if api_key_env else None
        self.temperature = temperature
        self.extra = dict(extra_body or {})
        self.net_retries, self.backoff_s = net_retries, backoff_s
        self.http = _http_client(timeout_s, transport, verify_tls)

    def complete(self, req: LLMRequest) -> LLMResponse:
        temp = req.meta.get("temperature", self.temperature)   # llm-probe agree 항목이 요청마다 바꾼다
        body = {"model": self.model, "messages": openai_messages(req.messages), "temperature": temp}
        body.update(self.extra)
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        t0 = time.time()
        data = _post_json(self.http, self.url, body, headers, self.net_retries, self.backoff_s)
        try:
            text = _content_text(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"응답에 choices[0].message.content 없음: {short(json.dumps(data, ensure_ascii=False))}") from e
        return LLMResponse(text, seconds=time.time() - t0, usage=data.get("usage") or {}, model=data.get("model", self.model))


class RawHTTPClient:
    """OpenAI 형식이 아닌 API. 견본의 "{{prompt}}", "{{messages}}", "{{system}}", "{{user}}", "{{model}}",
    "{{images_b64}}" 자리를 채워 POST하고, response_text_path(예: "result.text")로 답 글자를 꺼낸다.
    헤더 값의 "{{api_key}}"는 환경변수 키로 바뀐다."""
    name = "rawhttp"

    def __init__(self, url: str, body_template: dict, response_text_path: str, headers: Optional[dict] = None,
                 model: str = "", api_key_env: str = "EQTWIN_LLM_KEY", timeout_s: float = 120,
                 net_retries: int = 2, backoff_s: float = 2.0, verify_tls: Any = True, transport=None,
                 usage_path: str = "usage"):
        if not url or not body_template or not response_text_path:
            raise LLMError("llm.rawhttp의 url, body_template, response_text_path를 모두 지정해야 함")
        self.url, self.tpl, self.path = url, body_template, response_text_path
        self.usage_path = usage_path
        self.headers = dict(headers or {})
        self.model = model
        self.key = os.environ.get(api_key_env) if api_key_env else None
        self.net_retries, self.backoff_s = net_retries, backoff_s
        self.http = _http_client(timeout_s, transport, verify_tls)

    def complete(self, req: LLMRequest) -> LLMResponse:
        import base64
        sys_t = "\n\n".join(m.text for m in req.messages if m.role == "system")
        user_t = next((m.text for m in reversed(req.messages) if m.role == "user"), "")
        prompt = "\n\n".join(f"[{m.role}]\n{m.text}" for m in req.messages)
        values = {"prompt": prompt, "system": sys_t, "user": user_t, "model": self.model,
                  "temperature": req.meta.get("temperature", 0.0),
                  "messages": openai_messages(req.messages),
                  "images_b64": [base64.b64encode(i).decode("ascii") for m in req.messages for i in m.images]}
        body = fill_template(self.tpl, values)
        headers = {"Content-Type": "application/json", **headers_with_key(self.headers, self.key)}
        t0 = time.time()
        data = _post_json(self.http, self.url, body, headers, self.net_retries, self.backoff_s)
        try:
            text = _content_text(dig(data, self.path))
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise LLMError(f"응답에 '{self.path}' 없음: {short(json.dumps(data, ensure_ascii=False))}") from e
        usage = {}
        if self.usage_path:
            try:
                usage = dig(data, self.usage_path) or {}
            except (KeyError, IndexError, ValueError, TypeError):
                usage = {}
        return LLMResponse(text, seconds=time.time() - t0, usage=usage if isinstance(usage, dict) else {}, model=self.model)


# ---- 기록·재생 -------------------------------------------------------------------------------
def _request_record(req: LLMRequest) -> List[dict]:
    return [{"role": m.role, "text": m.text, "n_images": len(m.images),
             "image_sha": [hashlib.sha256(i).hexdigest()[:16] for i in m.images]} for m in req.messages]


class RecordingClient:
    """요청·응답을 한 줄씩 jsonl로 남긴다. 기록은 ReplayClient의 입력이 된다."""

    def __init__(self, inner, path: Path):
        self.inner = inner
        self.name = getattr(inner, "name", "llm")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.n = 0

    def complete(self, req: LLMRequest) -> LLMResponse:
        rec = {"key": req.key(), **{k: req.meta.get(k) for k in ("site_id", "scope_id", "attempt")},
               "client": self.name, "messages": _request_record(req)}
        try:
            res = self.inner.complete(req)
        except LLMError as e:
            rec.update(error=str(e), text=None)
            self._write(rec)
            raise
        rec.update(text=res.text, seconds=round(res.seconds, 3), usage=res.usage, model=res.model, error=None)
        self._write(rec)
        return res

    def _write(self, rec: dict) -> None:
        self.n += 1
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class ReplayClient:
    """기록된 응답을 요청 키로 찾아 돌려준다. 같은 키가 여러 번이면 기록 순서대로."""
    name = "replay"

    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.exists():
            raise LLMError(f"replay 기록 없음: {self.path}")
        self.table: Dict[str, List[dict]] = {}
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                self.table.setdefault(r["key"], []).append(r)
        self.used: Dict[str, int] = {}
        self.misses: List[str] = []

    def complete(self, req: LLMRequest) -> LLMResponse:
        k = req.key()
        recs = self.table.get(k)
        if not recs:
            self.misses.append(f"{req.meta.get('site_id')}|{req.meta.get('scope_id')}#{req.meta.get('attempt')}")
            raise LLMError(f"replay 기록에 없는 요청: {self.misses[-1]} (프롬프트·입력이 바뀌었는지 확인)")
        i = min(self.used.get(k, 0), len(recs) - 1)
        self.used[k] = i + 1
        r = recs[i]
        if r.get("error"):
            raise LLMError(r["error"])
        return LLMResponse(r["text"], seconds=0.0, usage=r.get("usage") or {}, model=r.get("model", ""))


class ExchangePending(RuntimeError):
    """exchange 클라이언트: 답 파일이 아직 없음. 실행을 멈추고 요청 파일 경로를 알린다."""

    def __init__(self, request_path: Path):
        super().__init__(f"답 필요: {request_path}")
        self.request_path = Path(request_path)


class ExchangeClient:
    """파일로 주고받는 LLM 자리. 요청을 <dir>/<키>.request.txt(+그림)로 쓰고, 사람이나 다른 모델이
    <dir>/<키>.answer.txt를 쓰면 다시 실행할 때 그 답을 쓴다. 같은 입력이면 같은 키라 이전 답이 재사용된다.
    용도: 밖에서 외부 모델로 단계 점수(G2)를 내거나, 사내에서 API 없이 채팅 화면에 붙여 넣어 시험."""
    name = "exchange"

    def __init__(self, folder: Path):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)

    def complete(self, req: LLMRequest) -> LLMResponse:
        k = req.key()
        ans = self.dir / f"{k}.answer.txt"
        if ans.exists() and ans.read_text(encoding="utf-8").strip():
            return LLMResponse(ans.read_text(encoding="utf-8"), seconds=0.0, model="exchange")
        reqp = self.dir / f"{k}.request.txt"
        lines, imgs = [], []
        for m in req.messages:
            lines.append(f"[{m.role}]\n{m.text}\n")
            for im in m.images:
                ip = self.dir / f"{k}_image{len(imgs) + 1}.png"
                ip.write_bytes(im)
                imgs.append(ip.name)
        if imgs:
            lines.append("[images]\n" + "\n".join(imgs) + "\n")
        lines.append(f"[answer]\n이 요청의 답 글자만 {ans.name} 파일에 쓴다.\n")
        reqp.write_text("\n".join(lines), encoding="utf-8")
        raise ExchangePending(reqp)


def make_client(cfg: dict, oracle: Optional[Oracle] = None, kind: Optional[str] = None,
                record_path: Optional[Path] = None, replay_path: Optional[Path] = None):
    """설정(config llm 절)으로 클라이언트를 만든다. kind가 'none'이면 None(LLM 자리는 사람 확인 큐로)."""
    llm = cfg.get("llm", cfg)
    kind = kind or llm.get("client", "none")
    if kind in ("none", "", None):
        return None
    if kind == "mock":
        m = llm.get("mock", {})
        kinds = tuple(m.get("kinds") or MOCK_ERROR_KINDS)
        bad = [k for k in kinds if k not in MOCK_KINDS_ALL]
        if bad:
            raise LLMError(f"llm.mock.kinds 알 수 없는 값: {bad} (가능: {', '.join(MOCK_KINDS_ALL)})")
        client = MockClient(oracle, error_rate=float(m.get("error_rate", 0.0)), seed=int(m.get("seed", 0)),
                            kinds=kinds)
    elif kind == "openai":
        o = llm.get("openai", {})
        client = OpenAIClient(o.get("base_url", ""), o.get("model", ""), o.get("api_key_env", "EQTWIN_LLM_KEY"),
                              float(o.get("timeout_s", 120)), float(o.get("temperature", 0.0)), o.get("extra_body"),
                              int(o.get("net_retries", 2)), verify_tls=o.get("verify_tls", True))
    elif kind == "rawhttp":
        r = llm.get("rawhttp", {})
        client = RawHTTPClient(r.get("url", ""), r.get("body_template") or {}, r.get("response_text_path", ""),
                               r.get("headers") or {}, r.get("model", ""), r.get("api_key_env", "EQTWIN_LLM_KEY"),
                               float(r.get("timeout_s", 120)), int(r.get("net_retries", 2)),
                               verify_tls=r.get("verify_tls", True), usage_path=r.get("usage_path", "usage"))
    elif kind == "exchange":
        p = llm.get("exchange", {}).get("dir")
        if not p:
            raise LLMError("exchange 폴더가 없음 (llm.exchange.dir 또는 --llm exchange:폴더)")
        client = ExchangeClient(Path(p))
    elif kind == "replay":
        p = replay_path or llm.get("replay", {}).get("log_path")
        if not p:
            raise LLMError("replay 기록 경로가 없음 (--replay 또는 llm.replay.log_path)")
        client = ReplayClient(Path(p))
    else:
        raise LLMError(f"알 수 없는 llm.client: {kind}")
    if record_path is not None and kind != "replay":
        client = RecordingClient(client, record_path)
    return client
