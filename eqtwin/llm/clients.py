"""LLM 클라이언트 + 기록 래퍼(llm-1.0).

| 클라이언트 | 용도 |
|---|---|
| ScriptClient | 밖 시험용. 정해 둔 답 또는 답 함수 |
| OpenAIClient | 사내 기본. OpenAI chat.completions 형식 HTTP(httpx). openai 패키지를 쓰지 않는다 |
| RawHTTPClient | OpenAI 형식이 아닐 때. 요청 본문 견본(body_template)과 응답 글자 경로(response_text_path)를 설정으로 지정 |
| ReplayClient | 기록(jsonl)을 그대로 다시 돌려준다. 사내 실행을 밖에서 재현하거나 결과 일치 확인 |
| RecordingClient | 어느 클라이언트든 감싸 요청·응답을 jsonl로 남긴다 |
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .base import (LLMError, LLMRequest, LLMResponse, dig, fill_template, headers_with_key, openai_messages,
                   short)

Answer = Callable[[LLMRequest], str]


# ---- 시험용 --------------------------------------------------------------------------------
class ScriptClient:
    """밖 시험용. 정해 둔 답 목록을 차례로 돌려주거나(answers), 요청을 받아 답 글자를 만드는 함수(fn)를 쓴다.
    usage는 실제 API처럼 prompt_tokens·completion_tokens를 글자 수로 채운다."""
    name = "script"

    def __init__(self, answers: Optional[List[str]] = None, fn: Optional[Answer] = None):
        self.answers = list(answers or [])
        self.fn = fn
        self.n = 0

    def complete(self, req: LLMRequest) -> LLMResponse:
        if self.fn is not None:
            text = self.fn(req)
        elif self.n < len(self.answers):
            text = self.answers[self.n]
        else:
            raise LLMError("script: 준비된 답이 없음")
        self.n += 1
        return LLMResponse(text, usage={"prompt_tokens": req.text_chars() // 3,
                                        "completion_tokens": len(text) // 3}, model="script")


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
        return LLMResponse(text, seconds=time.time() - t0, usage=data.get("usage") or {}, model=data.get("model", self.model),
                           finish=str(data["choices"][0].get("finish_reason") or ""))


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


def make_client(cfg: dict, kind: Optional[str] = None, record_path: Optional[Path] = None,
                replay_path: Optional[Path] = None):
    """설정(config llm 절)으로 클라이언트를 만든다. kind가 'none'이면 None."""
    llm = cfg.get("llm", cfg)
    kind = kind or llm.get("client", "none")
    if kind in ("none", "", None):
        return None
    if kind == "openai":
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
