"""LLM 어댑터: 클라이언트 4종(mock·openai·rawhttp·replay) + 기록, JSON 약속 규약, llm resolver.

사용 예:
    cfg = load_config("config/inhouse.yaml")
    client = make_client(cfg, record_path=Path("runs/r1/llm/calls.jsonl"))
    resolver = build_resolver(cfg, client)
    runner = default_runner(llm=resolver, rule_fallback=cfg["llm"].get("rule_fallback", False))
"""
from __future__ import annotations

from typing import Optional

from .base import LLM_VERSION, LLMError, LLMRequest, LLMResponse, Message
from .clients import (MockClient, OpenAIClient, RawHTTPClient, RecordingClient, ReplayClient, envelope_text,
                      make_client, perturb)
from .protocol import (PROMPTS_DIR, PROTOCOL_VERSION, LLMResolver, SheetImages, extract_json, parse_envelope,
                       serialize_context)

IMAGE_SITES_DEFAULT = ["S01", "S02", "S05", "S07", "S10", "S26"]


def build_resolver(cfg: dict, client, registry=None) -> Optional[LLMResolver]:
    """설정의 llm 절로 resolver를 만든다. client가 None이면 None(LLM 자리는 사람 확인 큐로)."""
    if client is None:
        return None
    from ..sites.registry import SiteRegistry
    llm = cfg.get("llm", cfg)
    img = llm.get("images", {}) or {}
    images = None
    if img.get("enabled", True):
        px = int(img.get("max_px", llm.get("openai", {}).get("image_max_px", 1600)))
        images = SheetImages(px=px, sites=img.get("sites") or IMAGE_SITES_DEFAULT)
    return LLMResolver(client, registry or SiteRegistry.load(), max_retries=int(llm.get("max_retries", 2)),
                       images=images, context_max_chars=int(llm.get("context_max_chars", 60000)))


__all__ = ["LLM_VERSION", "PROTOCOL_VERSION", "PROMPTS_DIR", "LLMError", "LLMRequest", "LLMResponse", "Message",
           "MockClient", "OpenAIClient", "RawHTTPClient", "RecordingClient", "ReplayClient", "LLMResolver",
           "SheetImages", "build_resolver", "envelope_text", "extract_json", "make_client", "parse_envelope",
           "perturb", "serialize_context", "IMAGE_SITES_DEFAULT"]
