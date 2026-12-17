"""판단 자리 레지스트리. defs/*.yaml을 읽어 자동 등록한다."""
from __future__ import annotations

import ast
import importlib
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

import yaml

from .base import SiteDef
from .io_models import OUTPUT_MODELS

DEFS_DIR = Path(__file__).parent / "defs"
MAX_ACTIVE_SITES = 30


class RegistryError(Exception):
    pass


def load_callable(ref: Optional[str]) -> Optional[Callable]:
    if not ref:
        return None
    """"모듈:함수" 또는 "모듈:팩토리('인자')" 형식을 호출 가능한 객체로 바꾼다."""
    mod, _, fn = ref.partition(":")
    obj_name, paren, rest = fn.partition("(")
    obj = getattr(importlib.import_module(mod), obj_name)
    if paren:
        args = ast.literal_eval("(" + rest.rstrip(")") + ",)") if rest.rstrip(")") else ()
        obj = obj(*args)
    return obj


class SiteRegistry:
    def __init__(self, sites: Iterable[SiteDef]):
        self._sites: Dict[str, SiteDef] = {}
        self._alias: Dict[str, str] = {}
        for s in sites:
            if s.id in self._sites:
                raise RegistryError(f"중복 자리 id: {s.id}")
            if s.output not in OUTPUT_MODELS:
                raise RegistryError(f"{s.id}: 출력 모델 {s.output} 없음")
            self._sites[s.id] = s
            for a in s.aliases:
                self._alias[a] = s.id
        active = [s for s in self._sites.values()]
        if len(active) > MAX_ACTIVE_SITES:
            raise RegistryError(f"활성 자리 {len(active)}개 > 상한 {MAX_ACTIVE_SITES}")

    @classmethod
    def load(cls, defs_dir: Path = DEFS_DIR) -> "SiteRegistry":
        sites = []
        for f in sorted(defs_dir.glob("*.yaml")):
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            try:
                sites.append(SiteDef(**data))
            except Exception as e:  # pydantic 오류에 파일명을 붙인다
                raise RegistryError(f"{f.name}: {e}") from e
        return cls(sites)

    def get(self, site_id: str) -> SiteDef:
        sid = self._alias.get(site_id, site_id)
        if sid not in self._sites:
            raise KeyError(site_id)
        return self._sites[sid]

    def all(self) -> List[SiteDef]:
        return sorted(self._sites.values(), key=lambda s: s.number)

    def output_model(self, site_id: str):
        return OUTPUT_MODELS[self.get(site_id).output]

    def validator(self, site_id: str):
        return load_callable(self.get(site_id).validator)

    def postprocess(self, site_id: str):
        return load_callable(self.get(site_id).postprocess)

    def scorer(self, site_id: str):
        return load_callable(self.get(site_id).scorer)

    def __len__(self) -> int:
        return len(self._sites)
