"""DrawingIR: 도면 중간 표현. DXF 파서의 출력이자 판단 자리의 공통 입력."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, PrivateAttr

Point2 = Tuple[float, float]
BBox2 = Tuple[float, float, float, float]  # xmin, ymin, xmax, ymax

EntityKind = Literal[
    "LINE", "ARC", "CIRCLE", "ELLIPSE", "LWPOLYLINE", "POLYLINE", "SPLINE",
    "HATCH", "POINT", "SOLID", "OTHER",
]


class Layer(BaseModel):
    name: str
    color: Optional[int] = None
    linetype: Optional[str] = None
    entity_count: int = 0


class Entity(BaseModel):
    id: str
    kind: EntityKind
    layer: str
    linetype: Optional[str] = None
    color: Optional[int] = None
    # 기하: 종류별 필드. LINE: start,end / CIRCLE: center,radius / ARC: center,radius,start_angle,end_angle
    # LWPOLYLINE·POLYLINE·SPLINE: points(근사 점열), closed
    geom: Dict[str, Any] = Field(default_factory=dict)
    bbox: Optional[BBox2] = None
    block_path: List[str] = Field(default_factory=list)  # 바깥→안쪽 블록 삽입 id 경로


class BlockInsert(BaseModel):
    id: str
    name: str
    insert: Point2
    rotation: float = 0.0
    scale: Tuple[float, float] = (1.0, 1.0)
    layer: str = "0"
    parent: Optional[str] = None
    attribs: Dict[str, str] = Field(default_factory=dict)


class Dimension(BaseModel):
    id: str
    dimtype: str  # linear, aligned, radius, diameter, angular, ordinate, other
    defpoints: List[Point2] = Field(default_factory=list)
    measurement: Optional[float] = None       # 표시값 = 도면 길이 × dimlfac (문자 재정의가 숫자면 그 값)
    geom_measurement: Optional[float] = None  # 도면 좌표상 길이 (축척 판단 S04 근거)
    text: Optional[str] = None
    layer: str = "0"
    block_path: List[str] = Field(default_factory=list)


class Text(BaseModel):
    id: str
    text: str
    insert: Point2
    height: float = 0.0
    rotation: float = 0.0
    layer: str = "0"
    block_path: List[str] = Field(default_factory=list)


class Table(BaseModel):
    id: str
    bbox: BBox2
    rows: List[List[str]] = Field(default_factory=list)
    source: Literal["lines_texts", "acad_table", "block"] = "lines_texts"


class Leader(BaseModel):
    id: str
    label: Optional[str] = None  # 풍선 번호
    balloon_center: Optional[Point2] = None
    tip: Optional[Point2] = None
    layer: str = "0"


class SheetInfo(BaseModel):
    file: str
    insunits: Optional[int] = None
    extents: Optional[BBox2] = None
    dxf_version: Optional[str] = None


class DrawingIR(BaseModel):
    sheet: SheetInfo
    layers: List[Layer] = Field(default_factory=list)
    entities: List[Entity] = Field(default_factory=list)
    blocks: List[BlockInsert] = Field(default_factory=list)
    dimensions: List[Dimension] = Field(default_factory=list)
    texts: List[Text] = Field(default_factory=list)
    tables: List[Table] = Field(default_factory=list)
    leaders: List[Leader] = Field(default_factory=list)
    _index_cache: Optional[Dict[str, Entity]] = PrivateAttr(default=None)

    def entity(self, eid: str) -> Entity:
        e = self.entity_index().get(eid)
        if e is None:
            raise KeyError(eid)
        return e

    def entity_index(self) -> Dict[str, Entity]:
        """id → Entity. 처음 호출할 때 만들고, entities 개수가 바뀌면 다시 만든다."""
        if self._index_cache is None or len(self._index_cache) != len(self.entities):
            self._index_cache = {e.id: e for e in self.entities}
        return self._index_cache
