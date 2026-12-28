"""LLM 호출 한 번 = 기록 한 줄(문서 08 4.5). 단계·토큰(실측 usage와 추정)·그림 수·크기·시간·성공·형식 재요청.

calls.jsonl 한 줄 필드:
  n, stage, client, prompt_tokens, completion_tokens(API usage, 없으면 null), est_in_tokens, est_out_tokens,
  in_chars, out_chars, n_images, image_px(긴 변), seconds, ok, format_retry, error
요청 원문·응답 원문은 같은 폴더 llm/에 호출 번호로 남긴다(사내 반출 금지 파일, export는 숫자만).
"""
from __future__ import annotations

import io
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .base import LLMError, LLMRequest, Message

# 추정식: 글자는 한글·영문·JSON이 섞인 프롬프트 기준 대략 2.5자/토큰(사내 usage가 오면 비율로 보정),
# 그림은 OpenAI 방식(긴 변 2048·짧은 변 768로 줄인 뒤 512 칸마다 170 + 85).
CHARS_PER_TOKEN = 2.5


def est_text_tokens(chars: int) -> int:
    return int(math.ceil(chars / CHARS_PER_TOKEN))


def image_size(png: bytes) -> Tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(png)) as im:
            return im.size
    except Exception:  # noqa: BLE001 - 크기를 못 재면 추정만 거칠어짐
        return (1024, 1024)


def est_image_tokens(w: int, h: int) -> int:
    s = min(1.0, 2048 / max(w, h))
    w, h = w * s, h * s
    s = min(1.0, 768 / min(w, h)) if min(w, h) > 0 else 1.0
    w, h = w * s, h * s
    return 85 + 170 * math.ceil(w / 512) * math.ceil(h / 512)


def usage_tokens(usage: Dict) -> Tuple[Optional[int], Optional[int]]:
    """OpenAI(prompt/completion), 일부 서버(input/output) 이름을 모두 받는다."""
    if not isinstance(usage, dict):
        return None, None
    pin = usage.get("prompt_tokens", usage.get("input_tokens"))
    pout = usage.get("completion_tokens", usage.get("output_tokens"))
    try:
        return (None if pin is None else int(pin)), (None if pout is None else int(pout))
    except (TypeError, ValueError):
        return None, None


@dataclass
class CallLog:
    out: Path
    client_name: str = ""
    rows: List[dict] = field(default_factory=list)
    echo: Optional[Callable[[str], None]] = None   # 호출이 끝날 때마다 한 줄(cmd flow·flow-bench는 print)

    def __post_init__(self):
        self.out = Path(self.out)
        (self.out / "llm").mkdir(parents=True, exist_ok=True)

    def add(self, row: dict, system: str, user: str, images: List[bytes], answer: Optional[str]) -> None:
        row["n"] = len(self.rows) + 1
        self.rows.append(row)
        n = row["n"]
        (self.out / "llm" / f"{n:02d}_{row['stage']}_request.txt").write_text(
            f"[system]\n{system}\n\n[user]\n{user}\n", encoding="utf-8")
        for k, im in enumerate(images, 1):
            (self.out / "llm" / f"{n:02d}_{row['stage']}_image{k}.png").write_bytes(im)
        if answer is not None:
            (self.out / "llm" / f"{n:02d}_{row['stage']}_answer.txt").write_text(answer, encoding="utf-8")
        with (self.out / "calls.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if self.echo is not None:
            self.echo(call_line(row))

    def totals(self) -> dict:
        return summarize_calls(self.rows)


def call_line(row: dict) -> str:
    """호출 한 건 한 줄: 번호·단계·입력/출력 토큰(실측 또는 추정)·초·그림 수·결과."""
    meas = row.get("prompt_tokens") is not None
    tin = row["prompt_tokens"] if meas else row.get("est_in_tokens")
    tout = row.get("completion_tokens") if row.get("completion_tokens") is not None else row.get("est_out_tokens")
    res = "ok" if row.get("ok") else ("오류 " + str(row.get("error") or "")[:60])
    return (f"  LLM {row['n']:>2} {row['stage']:<9} 입력 {tin or 0:>6} 출력 {tout or 0:>5} 토큰"
            f"({'실측' if meas else '추정'}) {row.get('seconds') or 0:>6.1f}초 그림 {row['n_images']} {res}")


def summarize_calls(rows: List[dict]) -> dict:
    """단계별·합계. 호출마다 실측(usage)이 있으면 실측, 없으면 추정. tokens = measured | estimated | mixed."""
    def agg(rs):
        n_meas = sum(1 for r in rs if r.get("prompt_tokens") is not None)
        tin = sum((r["prompt_tokens"] if r.get("prompt_tokens") is not None else r.get("est_in_tokens")) or 0
                  for r in rs)
        tout = sum((r["completion_tokens"] if r.get("completion_tokens") is not None else r.get("est_out_tokens")) or 0
                   for r in rs)
        kind = "measured" if n_meas == len(rs) else ("estimated" if n_meas == 0 else "mixed")
        return {"calls": len(rs), "in_tokens": tin, "out_tokens": tout, "tokens": kind,
                "seconds": round(sum(r.get("seconds") or 0 for r in rs), 2), "images": sum(r["n_images"] for r in rs),
                "format_retry": sum(r.get("format_retry", 0) for r in rs), "failed": sum(1 for r in rs if not r["ok"])}
    by: Dict[str, List[dict]] = {}
    for r in rows:
        by.setdefault(r["stage"], []).append(r)
    out = {"total": agg(rows) if rows else {"calls": 0, "in_tokens": 0, "out_tokens": 0, "tokens": "estimated",
                                            "seconds": 0.0, "images": 0, "format_retry": 0, "failed": 0},
           "by_stage": {k: agg(v) for k, v in by.items()}}
    meas = [r for r in rows if r.get("prompt_tokens")]
    if meas:
        out["usage_vs_estimate"] = round(sum(r["prompt_tokens"] for r in meas) / max(1, sum(r["est_in_tokens"] for r in meas)), 3)
    return out


class Caller:
    """client.complete를 감싸 단계 이름과 함께 기록. 대화 이력은 쌓지 않는다(호출마다 system + user 하나)."""

    def __init__(self, client, log: CallLog):
        self.client = client
        self.log = log

    def call(self, stage: str, system: str, user: str, images: Optional[List[bytes]] = None,
             format_retry: int = 0) -> str:
        images = list(images or [])
        sizes = [image_size(im) for im in images]
        est_in = est_text_tokens(len(system) + len(user)) + sum(est_image_tokens(w, h) for w, h in sizes)
        req = LLMRequest([Message("system", system), Message("user", user, images)],
                         meta={"site_id": f"flow.{stage}", "scope_id": self.log.out.name, "attempt": format_retry})
        row = {"stage": stage, "client": getattr(self.client, "name", "llm"), "prompt_tokens": None,
               "completion_tokens": None, "est_in_tokens": est_in, "est_out_tokens": None,
               "in_chars": len(system) + len(user), "out_chars": 0, "n_images": len(images),
               "image_px": max([max(s) for s in sizes] or [0]), "seconds": None, "ok": False,
               "format_retry": format_retry, "error": None}
        t0 = time.time()
        try:
            res = self.client.complete(req)
        except LLMError as e:
            row.update(seconds=round(time.time() - t0, 3), error=str(e)[:300])
            self.log.add(row, system, user, images, None)
            raise
        pin, pout = usage_tokens(res.usage)
        row.update(prompt_tokens=pin, completion_tokens=pout, est_out_tokens=est_text_tokens(len(res.text)),
                   out_chars=len(res.text), seconds=round(res.seconds or (time.time() - t0), 3), ok=True)
        if res.finish:
            row["finish"] = res.finish
        self.log.add(row, system, user, images, res.text)
        return res.text
