"""설정 로드: config/default.yaml 위에 사용자 설정 파일을 덮어쓴다."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "config" / "default.yaml"


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


INHOUSE = ROOT / "config" / "inhouse.yaml"


def load_config(path: Optional[str | Path] = None) -> Dict[str, Any]:
    """default.yaml + 덮어쓸 파일. 파일을 주지 않으면 환경변수 EQTWIN_CONFIG, 그다음 config/inhouse.yaml(있을 때)."""
    cfg = yaml.safe_load(DEFAULT.read_text(encoding="utf-8"))
    if not path:
        path = os.environ.get("EQTWIN_CONFIG") or (INHOUSE if INHOUSE.exists() else None)
    if path:
        cfg = _merge(cfg, yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})
    return cfg
