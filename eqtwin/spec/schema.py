"""설비 명세(EquipmentSpec) schema v0.1. 시스템의 단일 기준 데이터."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

SCHEMA_VERSION = "0.1"

Vec3 = Tuple[float, float, float]

FunctionClass = Literal[
    "frame", "conveyor", "linear_axis", "rotary_axis", "gripper",
    "station", "cover", "cabinet", "other",
]
ShapeKind = Literal["box", "cylinder", "extrude", "revolve", "prism", "lathe", "hull", "library"]
JointType = Literal["fixed", "prismatic", "revolute"]
UnitStatus = Literal["draft", "reviewed", "locked"]
TagRole = Literal["position", "state", "alarm", "speed", "other"]


class Frame(BaseModel):
    origin: str = "base_front_left"
    up: Literal["Z"] = "Z"
    unit: Literal["mm"] = "mm"
    note: Optional[str] = None


class Equipment(BaseModel):
    id: str
    name: str
    drawing_refs: List[str] = Field(default_factory=list)
    frame: Frame = Field(default_factory=Frame)


class Attach(BaseModel):
    """부모 유닛 좌표계 기준 위치(mm)와 회전(deg, XYZ 고정축 순서)."""
    pos: Vec3 = (0.0, 0.0, 0.0)
    rot: Vec3 = (0.0, 0.0, 0.0)


class Shape(BaseModel):
    """kind별 params
    box: size [dx, dy, dz] (유닛 원점 = 바닥면 최소 모서리)
    cylinder: radius, height, axis ('X'|'Y'|'Z')
    extrude: profile [[x,y],...] (XY 평면), height (Z 방향)
    revolve: profile [[r,z],...] (Z축 회전)
    prism: axis, length, outer [[a,b],...], holes [[[a,b],...],...] (단면 돌출, 원점 = 경계 상자 최소 모서리)
    lathe: axis, length, profile [[t,r],...] (축 대칭 회전체, 원점 = 경계 상자 최소 모서리)
    hull: size [dx,dy,dz], views {front|top|side_right: {outer, holes}} (뷰 윤곽 교차)
    좌표 규칙은 eqtwin/geom/parts.py 머리말.
    library: library_id, lib_params
    """
    kind: ShapeKind
    params: Dict[str, Any] = Field(default_factory=dict)


class Joint(BaseModel):
    type: JointType = "fixed"
    axis: Optional[Vec3] = None
    range: Optional[Tuple[float, float]] = None
    home: float = 0.0


class Repeat(BaseModel):
    count: int = Field(ge=1)
    pitch: Vec3


class Tag(BaseModel):
    tag: str
    role: TagRole
    scale: float = 1.0
    offset: float = 0.0


class Provenance(BaseModel):
    """필드 경로 → SiteCall id. 예: {"shape": "S13#00012"}"""
    fields: Dict[str, str] = Field(default_factory=dict)


class Unit(BaseModel):
    id: str
    name: str
    function_class: FunctionClass = "other"
    parent: Optional[str] = None
    attach: Attach = Field(default_factory=Attach)
    shape: Shape
    joint: Joint = Field(default_factory=Joint)
    repeat: Optional[Repeat] = None
    bom_items: List[str] = Field(default_factory=list)
    tags: List[Tag] = Field(default_factory=list)
    provenance: Provenance = Field(default_factory=Provenance)
    status: UnitStatus = "draft"
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class OpenIssue(BaseModel):
    id: str
    site: Optional[str] = None
    unit: Optional[str] = None
    message: str


class EquipmentSpec(BaseModel):
    schema_version: Literal["0.1"] = SCHEMA_VERSION
    equipment: Equipment
    units: List[Unit] = Field(default_factory=list)
    open_issues: List[OpenIssue] = Field(default_factory=list)

    def unit(self, uid: str) -> Unit:
        for u in self.units:
            if u.id == uid:
                return u
        raise KeyError(uid)
