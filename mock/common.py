"""생성기 공통 정의: 부품표 정보, 도면(시트) 정의, 생성 결과 묶음."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from eqtwin.spec.schema import EquipmentSpec


@dataclass
class PartInfo:
    item: str
    part_no: str
    name: str
    spec: str = ""
    qty: float = 1
    material: str = ""
    maker: str = ""
    standard: bool = False      # 표준품(구매품) 여부 → 자리 15 정답


@dataclass
class SheetDef:
    sheet_no: str
    title: str
    sheet_type: str             # ga | assembly
    root_id: Optional[str]      # None이면 설비 전체
    views: List[str]            # front | top | side_right
    refs: Dict[str, str] = field(default_factory=dict)   # 유닛 id → 참조 도면 번호(그 유닛 근처에 표기)


@dataclass
class Design:
    kind: str
    seed: int
    spec: EquipmentSpec
    parts: Dict[str, PartInfo]  # 유닛 id → 부품표 행
    sheets: List[SheetDef]
    date: str = "2026-12-16"
    revision: str = "A"
    scale_text: str = "1:10"


def r10(x: float) -> float:
    """10 mm 단위 반올림(도면 치수를 읽기 쉬운 값으로)."""
    return float(round(x / 10.0) * 10)
