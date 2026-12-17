"""판단 자리별 출력 계약. 자리 정의 YAML의 `output` 이 여기 클래스 이름을 가리킨다.

출력 계약은 고정이며, 채우는 주체(rule/llm/human/fixture)가 달라도 같은 모델을 반환해야 한다.
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from ..spec.schema import FunctionClass, JointType, Shape, TagRole

BBox2 = Tuple[float, float, float, float]
Vec3 = Tuple[float, float, float]

ViewKind = Literal["front", "top", "side_left", "side_right", "rear", "bottom",
                   "detail", "section", "iso", "unknown"]
LineRole = Literal["visible", "hidden", "center", "phantom", "dimension", "text",
                   "border", "hatch", "other"]
CauseType = Literal["position", "size", "shape_kind", "missing_unit", "extra_unit",
                    "view_misread", "scale", "hierarchy", "other"]


# A. 도면 이해 --------------------------------------------------------------
class S01Out(BaseModel):
    sheet_type: Literal["ga", "assembly", "part", "layout", "excluded"]


class ViewItem(BaseModel):
    view_id: str
    bbox: BBox2
    kind: ViewKind
    label: Optional[str] = None


class S02Out(BaseModel):
    views: List[ViewItem]


class S26Out(BaseModel):
    """처리 가능성(작업대 흐름 ②). regions = 남길 범위 후보(보통 도곽 상자), needs_region일 때 쓴다."""
    verdict: Literal["auto", "needs_region", "hard"]
    reasons: List[str] = Field(default_factory=list)
    regions: List[BBox2] = Field(default_factory=list)


class CorrPair(BaseModel):
    view_a: str
    group_a: str
    view_b: str
    group_b: str


class S03Out(BaseModel):
    pairs: List[CorrPair]


class S04Out(BaseModel):
    unit: Literal["mm", "inch"] = "mm"
    view_scales: Dict[str, float]  # view_id → 도면 길이 1 당 실제 mm


class S05Out(BaseModel):
    layer_roles: Dict[str, LineRole]


class S06Out(BaseModel):
    drawing_no: Optional[str] = None
    title: Optional[str] = None
    equipment_name: Optional[str] = None
    revision: Optional[str] = None
    scale: Optional[str] = None
    date: Optional[str] = None


# B. 유닛 구성 --------------------------------------------------------------
class UnitRegion(BaseModel):
    unit_key: str
    view_entities: Dict[str, List[str]]  # view_id → entity ids
    view_bbox: Dict[str, BBox2]


class Unassigned(BaseModel):
    entity_id: str
    reason: str


class S07Out(BaseModel):
    units: List[UnitRegion]
    unassigned: List[Unassigned] = Field(default_factory=list)


class S08Out(BaseModel):
    name: str
    function_class: FunctionClass


class BomRow(BaseModel):
    item: str
    part_no: Optional[str] = None
    name: Optional[str] = None
    spec: Optional[str] = None
    qty: Optional[float] = None
    material: Optional[str] = None
    maker: Optional[str] = None


class S09Out(BaseModel):
    rows: List[BomRow]


class BalloonLink(BaseModel):
    balloon: str
    unit_key: Optional[str] = None
    bom_item: Optional[str] = None


class S10Out(BaseModel):
    links: List[BalloonLink]


class DrawingRef(BaseModel):
    source_sheet: str
    marker: str
    target_sheet: Optional[str] = None
    target_view: Optional[str] = None


class S11Out(BaseModel):
    refs: List[DrawingRef]


class RepeatGroup(BaseModel):
    template: str
    instances: List[str]
    pitch: Vec3


class S12Out(BaseModel):
    groups: List[RepeatGroup]


# C. 형상 -------------------------------------------------------------------
class S13Out(BaseModel):
    shape: Shape
    candidate: Optional[str] = None   # 고른 형상 후보 id(C1…). 자리 후처리가 후보 형상으로 채움(R15)


class DimLink(BaseModel):
    dim_id: str
    unit_key: str
    param: str  # 예: size[0], radius, height


class S14Out(BaseModel):
    links: List[DimLink]


class S15Out(BaseModel):
    library_id: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)


class FilledValue(BaseModel):
    param: str
    value: Optional[float] = None
    method: Literal["measured", "inferred", "unknown"]


class S16Out(BaseModel):
    values: List[FilledValue]


# D. 배치·운동 ---------------------------------------------------------------
class ViewAxisMap(BaseModel):
    u: Literal["X", "-X", "Y", "-Y", "Z", "-Z"]  # 도면 가로축 → 설비 축
    v: Literal["X", "-X", "Y", "-Y", "Z", "-Z"]  # 도면 세로축 → 설비 축


class S17Out(BaseModel):
    origin_view: Dict[str, Tuple[float, float]]  # view_id → 도면 좌표상의 설비 원점
    axis_map: Dict[str, ViewAxisMap]


class S18Out(BaseModel):
    pos: Vec3
    rot: Vec3 = (0.0, 0.0, 0.0)


class S19Out(BaseModel):
    parent: Optional[str] = None


class S20Out(BaseModel):
    type: JointType
    axis: Optional[Vec3] = None


class S21Out(BaseModel):
    range: Tuple[float, float]
    home: float = 0.0


# E. 검증·진단 ---------------------------------------------------------------
class Cause(BaseModel):
    type: CauseType
    unit: Optional[str] = None
    evidence: List[str] = Field(default_factory=list)
    note: str = ""


class S22Out(BaseModel):
    causes: List[Cause]


class PatchOp(BaseModel):
    op: Literal["add", "remove", "replace"]
    path: str
    value: Any = None


class S23Out(BaseModel):
    patch: List[PatchOp]
    rationale: str = ""


class S24Out(BaseModel):
    status: Literal["pass", "handoff", "continue"]
    reasons: List[str] = Field(default_factory=list)


# F. 데이터 연결 ---------------------------------------------------------------
class TagMapping(BaseModel):
    tag: str
    unit: Optional[str] = None
    role: TagRole


class S25Out(BaseModel):
    mappings: List[TagMapping]


OUTPUT_MODELS: Dict[str, type[BaseModel]] = {
    name: obj for name, obj in globals().items()
    if isinstance(obj, type) and issubclass(obj, BaseModel) and name.startswith("S") and name.endswith("Out")
}
