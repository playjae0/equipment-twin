"""에이전트 작업 상태(agent-1.0, R19).

LLM이 도구로 채우는 것: 도면 종류, 뷰 상자, 유닛(뷰별 상자), 형상, 배치.
코드가 하는 것: 상자 안 엔티티로 경계를 다시 잡기(스냅), 뷰 → 설비 좌표(mm), 명세·조립·대조.

좌표 규칙
- 뷰 (가로, 세로, 시선) = front (X, Z, Y), top (X, Y, Z), side_right (Y, Z, X). 배치도의 평면은 top.
- 도면 한 장의 설비 원점 = 그 도면 모든 유닛 상자의 뷰별 최소 (가로, 세로). 같은 유닛이 모든 뷰에 나오면
  축마다 0에서 시작하므로 뷰 사이가 맞는다. 뷰에 없는 축(배치도의 Z)은 0에서 시작.
- 유닛 원점 = 경계 상자 최소 모서리(원통은 축 방향 최소 + 나머지 축 가운데). geom/parts.py와 같다.
- 명세는 도면 하나의 유닛을 기준 유닛(root) 아래 평평하게 둔다(root = 바닥에 놓인 가장 큰 유닛, 또는 LLM이 지정).
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

AGENT_VERSION = "agent-1.0"
VIEW_AXES = {"front": ("X", "Z", "Y"), "top": ("X", "Y", "Z"), "side_right": ("Y", "Z", "X")}
IDX = {"X": 0, "Y": 1, "Z": 2}
SHEET_TYPES = ("part", "assembly", "ga", "layout", "excluded", "other")
GEOM_KINDS = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "SPLINE", "ELLIPSE"}
SKIP_ROLES = {"center", "dimension", "text", "border", "other", "phantom"}
SNAP_INSIDE = 0.8          # 엔티티 경계 상자의 이 비율 이상이 대략 상자 안이면 그 유닛(뷰) 엔티티
SNAP_GROW = 0.04           # 대략 상자를 이 비율만큼 넓혀서 본다(LLM 상자 오차)
DEFAULT_HEIGHT = 1500.0    # 배치도처럼 높이가 없는 유닛의 기본 높이(mm)


class AgentError(ValueError):
    """도구 인자 오류. 내용은 LLM에 그대로 돌려준다."""


def r3(x: float) -> float:
    return round(float(x), 3)


def bbox_union(boxes) -> Optional[List[float]]:
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def grow(b, k: float) -> List[float]:
    dx, dy = (b[2] - b[0]) * k, (b[3] - b[1]) * k
    return [b[0] - dx, b[1] - dy, b[2] + dx, b[3] + dy]


def inside_frac(e, box) -> float:
    """엔티티 경계 상자가 box 안에 든 비율(면적, 선이면 길이)."""
    if e is None:
        return 0.0
    ix = max(0.0, min(e[2], box[2]) - max(e[0], box[0]))
    iy = max(0.0, min(e[3], box[3]) - max(e[1], box[1]))
    w, h = e[2] - e[0], e[3] - e[1]
    if w <= 1e-9 and h <= 1e-9:
        return 1.0 if box[0] <= e[0] <= box[2] and box[1] <= e[1] <= box[3] else 0.0
    if w <= 1e-9:
        return iy / h if box[0] <= e[0] <= box[2] else 0.0
    if h <= 1e-9:
        return ix / w if box[1] <= e[1] <= box[3] else 0.0
    return (ix * iy) / (w * h)


# 레이어 역할·축척 기본값 -------------------------------------------------------------------------
def layer_roles(ir) -> Dict[str, str]:
    """이름·선 종류로 정한 레이어 역할(규칙 S05의 이름 부분 + 선 종류). LLM이 set_layers로 바꿀 수 있다."""
    from ..sites.rules.sheet_rules import _name_role
    lt: Dict[str, set] = {}
    dims = {d.layer for d in ir.dimensions}
    for e in ir.entities:
        lt.setdefault(e.layer, set()).add((e.linetype or "").upper())
    roles = {}
    for name in sorted({e.layer for e in ir.entities} | dims | {t.layer for t in ir.texts}):
        r = _name_role(name)
        kinds = lt.get(name, set())
        if r is None:
            if any("HID" in k or "DASH" in k for k in kinds):
                r = "hidden"
            elif any("CENT" in k for k in kinds):
                r = "center"
            elif name in dims and name not in lt:
                r = "dimension"
            else:
                r = "visible"
        roles[name] = r
    return roles


def dim_scale(ir, box=None) -> Tuple[float, int]:
    """상자 안 선형 치수의 표시값/도면 길이 중앙값과 치수 개수. 치수가 없으면 (1.0, 0)."""
    rs = []
    for d in ir.dimensions:
        if not d.measurement or not d.geom_measurement or d.geom_measurement <= 1e-9:
            continue
        if box is not None and d.defpoints:
            xs, ys = [p[0] for p in d.defpoints], [p[1] for p in d.defpoints]
            if inside_frac([min(xs), min(ys), max(xs), max(ys)], grow(box, 0.25)) < 0.5:
                continue
        rs.append(d.measurement / d.geom_measurement)
    if not rs:
        return 1.0, 0
    return r3(statistics.median(rs)), len(rs)


# 상태 --------------------------------------------------------------------------------------------
@dataclass
class View:
    view_id: str
    kind: str                       # front | top | side_right
    box: List[float]                # 스냅한 경계(도면 좌표)
    rough: List[float]              # LLM이 준 상자
    scale: float = 1.0              # 도면 길이 1 = 설비 mm


@dataclass
class SheetState:
    sid: str
    path: Path
    ir: Any
    stype: Optional[str] = None
    note: str = ""
    views: Dict[str, View] = field(default_factory=dict)
    roles: Dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict:
        ir = self.ir
        return {"sheet": self.sid, "file": self.path.name, "type": self.stype,
                "entities": len(ir.entities), "texts": len(ir.texts), "dims": len(ir.dimensions),
                "tables": len(ir.tables), "blocks": len(ir.blocks),
                "extents": [r3(x) for x in ir.sheet.extents] if ir.sheet.extents else None,
                "views": {v.view_id: {"kind": v.kind, "box": [r3(x) for x in v.box], "scale": v.scale}
                          for v in self.views.values()}}


@dataclass
class UnitState:
    uid: str
    name: str
    sheet: str
    function_class: str = "other"
    boxes: Dict[str, List[float]] = field(default_factory=dict)       # 스냅한 경계(뷰 id → 도면 좌표)
    rough: Dict[str, List[float]] = field(default_factory=dict)
    entities: Dict[str, List[str]] = field(default_factory=dict)
    shape: Optional[dict] = None
    shape_from: str = ""             # C3 · direct · auto
    candidates: List[dict] = field(default_factory=list)
    height: Optional[float] = None   # 뷰에 없는 축 길이(mm)
    pos: Optional[List[float]] = None    # LLM이 직접 준 설비 좌표 원점(mm). 없으면 뷰에서 계산
    rot: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    root: bool = False

    def summary(self) -> dict:
        d = {"unit": self.uid, "name": self.name, "sheet": self.sheet, "class": self.function_class,
             "views": sorted(self.boxes), "shape": (self.shape or {}).get("kind"), "shape_from": self.shape_from}
        if self.root:
            d["root"] = True
        return d


class Work:
    """에이전트 한 번의 작업 상태. 도구가 바꾸고, to_spec이 명세를 만든다."""

    def __init__(self, files: List[Path], eq_id: str = "EQ"):
        from ..io.dxf_parser import parse_dxf
        self.eq_id = eq_id
        self.sheets: Dict[str, SheetState] = {}
        for p in sorted(files):
            ir = parse_dxf(p).ir
            s = SheetState(p.stem, p, ir)
            s.roles = layer_roles(ir)
            self.sheets[s.sid] = s
        self.units: Dict[str, UnitState] = {}
        self.looks: Dict[str, dict] = {}          # look id → {sheet, lim, px}
        self.last_verify: Optional[dict] = None
        self.last_build: Optional[dict] = None
        self.n_unit = 0

    # 찾기 ----------------------------------------------------------------------------------------
    def sheet(self, sid: Any) -> SheetState:
        if sid is None and len(self.sheets) == 1:
            return next(iter(self.sheets.values()))
        s = self.sheets.get(str(sid))
        if s is None:
            raise AgentError(f"없는 도면 {sid!r} (있는 도면: {', '.join(self.sheets)})")
        return s

    def unit(self, uid: Any) -> UnitState:
        u = self.units.get(str(uid))
        if u is None:
            raise AgentError(f"없는 유닛 {uid!r} (있는 유닛: {', '.join(self.units) or '없음'})")
        return u

    def box_arg(self, a: dict, sheet: SheetState, what: str = "box") -> List[float]:
        """box(도면 좌표 [x0,y0,x1,y1]) 또는 nbox(그림 기준 0~1, 왼쪽 위 원점) + of(look id)."""
        if a.get("box") is not None:
            b = a["box"]
            if not (isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b)):
                raise AgentError(f"{what}: box는 숫자 4개 [x0, y0, x1, y1](도면 좌표)")
            b = [float(x) for x in b]
        elif a.get("nbox") is not None:
            nb = a["nbox"]
            if not (isinstance(nb, (list, tuple)) and len(nb) == 4 and all(isinstance(x, (int, float)) for x in nb)):
                raise AgentError(f"{what}: nbox는 0~1 숫자 4개 [x0, y0, x1, y1](그림 왼쪽 위 원점)")
            lk = self.looks.get(str(a.get("of"))) if a.get("of") else None
            if a.get("of") and lk is None:
                raise AgentError(f"{what}: 없는 그림 {a.get('of')!r} (look 결과의 id)")
            if lk is not None and lk["sheet"] != sheet.sid:
                raise AgentError(f"{what}: 그림 {a['of']}는 도면 {lk['sheet']}의 그림")
            lim = lk["lim"] if lk else _full_lim(sheet.ir)
            x0, x1 = sorted((nb[0], nb[2]))
            y0, y1 = sorted((nb[1], nb[3]))
            w, h = lim[2] - lim[0], lim[3] - lim[1]
            b = [lim[0] + x0 * w, lim[3] - y1 * h, lim[0] + x1 * w, lim[3] - y0 * h]
        else:
            raise AgentError(f"{what}: box(도면 좌표) 또는 nbox+of(그림 비율) 필요")
        x0, x1 = sorted((b[0], b[2]))
        y0, y1 = sorted((b[1], b[3]))
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            raise AgentError(f"{what}: 넓이가 0인 상자")
        return [x0, y0, x1, y1]

    def snap(self, sheet: SheetState, rough: List[float]) -> Tuple[Optional[List[float]], List[str]]:
        """대략 상자 안 형상 엔티티(치수·글자·중심선·도곽 제외)의 경계와 id."""
        box = grow(rough, SNAP_GROW)
        ids, bbs = [], []
        for e in sheet.ir.entities:
            if e.kind not in GEOM_KINDS or e.bbox is None:
                continue
            if sheet.roles.get(e.layer, "visible") in SKIP_ROLES:
                continue
            if inside_frac(e.bbox, box) >= SNAP_INSIDE:
                ids.append(e.id)
                bbs.append(list(e.bbox))
        return bbox_union(bbs), ids

    def new_uid(self) -> str:
        while True:
            self.n_unit += 1
            uid = f"U{self.n_unit:02d}"
            if uid not in self.units:
                return uid

    # 좌표 ----------------------------------------------------------------------------------------
    def sheet_origin(self, sid: str) -> Dict[str, Tuple[float, float]]:
        """도면의 뷰별 설비 원점(도면 좌표) = 그 도면 유닛 상자 최소 (가로, 세로)."""
        sh = self.sheets[sid]
        out = {}
        for vid in sh.views:
            bs = [u.boxes[vid] for u in self.units.values() if u.sheet == sid and vid in u.boxes]
            if bs:
                out[vid] = (min(b[0] for b in bs), min(b[1] for b in bs))
        return out

    def unit_extent(self, u: UnitState) -> Tuple[List[float], List[float], List[str]]:
        """(lo, hi, 문제) 설비 mm. 뷰 사이 같은 축 값이 다르면 문제에 적고 첫 값."""
        sh = self.sheets[u.sheet]
        org = self.sheet_origin(u.sheet)
        vals: Dict[str, List[Tuple[float, float, str]]] = {"X": [], "Y": [], "Z": []}
        for vid, b in u.boxes.items():
            v = sh.views.get(vid)
            if v is None or vid not in org:
                continue
            ua, va, _ = VIEW_AXES[v.kind]
            ou, ov = org[vid]
            vals[ua].append(((b[0] - ou) * v.scale, (b[2] - ou) * v.scale, vid))
            vals[va].append(((b[1] - ov) * v.scale, (b[3] - ov) * v.scale, vid))
        lo, hi, probs = [0.0] * 3, [0.0] * 3, []
        for ax, lst in vals.items():
            i = IDX[ax]
            if not lst:
                h = u.height if u.height else DEFAULT_HEIGHT
                lo[i], hi[i] = 0.0, float(h)
                continue
            lo[i], hi[i] = lst[0][0], lst[0][1]
            for a, b, vid in lst[1:]:
                if abs(a - lo[i]) > 1.0 or abs(b - hi[i]) > 1.0:
                    probs.append(f"{u.uid} {ax}축: {lst[0][2]} {r3(lo[i])}~{r3(hi[i])} vs {vid} {r3(a)}~{r3(b)}")
        return lo, hi, probs

    def auto_shape(self, u: UnitState) -> dict:
        lo, hi, _ = self.unit_extent(u)
        return {"kind": "box", "params": {"size": [r3(max(hi[i] - lo[i], 0.1)) for i in range(3)]}}

    def unit_origin(self, u: UnitState) -> List[float]:
        if u.pos is not None:
            return list(u.pos)
        lo, hi, _ = self.unit_extent(u)
        shape = u.shape or self.auto_shape(u)
        if shape["kind"] == "cylinder":
            ax = IDX[shape["params"].get("axis", "Z")]
            o = [(lo[i] + hi[i]) / 2 for i in range(3)]
            o[ax] = lo[ax]
            return o
        return list(lo)

    def root_of(self, sid: str) -> Optional[UnitState]:
        us = [u for u in self.units.values() if u.sheet == sid]
        if not us:
            return None
        for u in us:
            if u.root:
                return u

        def key(u):
            lo, hi, _ = self.unit_extent(u)
            vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
            return (round(lo[2], 1), -vol, u.uid)
        return sorted(us, key=key)[0]

    # 명세 ----------------------------------------------------------------------------------------
    def model_sheets(self) -> List[str]:
        """명세를 만드는 도면: 유닛이 있는 도면. 여러 장이면 유닛이 가장 많은 도면(같으면 이름 순)."""
        cnt: Dict[str, int] = {}
        for u in self.units.values():
            cnt[u.sheet] = cnt.get(u.sheet, 0) + 1
        return sorted(cnt, key=lambda s: (-cnt[s], s))

    def to_spec(self, sid: Optional[str] = None):
        from ..spec.schema import Attach, Equipment, EquipmentSpec, Joint, Shape, Unit
        sids = self.model_sheets()
        if not sids:
            return None
        sid = sid or sids[0]
        root = self.root_of(sid)
        ro = self.unit_origin(root)
        units = []
        for u in sorted((x for x in self.units.values() if x.sheet == sid), key=lambda x: (x is not root, x.uid)):
            o = self.unit_origin(u)
            units.append(Unit(id=u.uid, name=u.name or u.uid, function_class=_fc(u.function_class),
                              parent=None if u is root else root.uid,
                              attach=Attach(pos=tuple(r3(o[i] - ro[i]) for i in range(3)), rot=tuple(u.rot)),
                              shape=Shape(**(u.shape or self.auto_shape(u))), joint=Joint()))
        return EquipmentSpec(equipment=Equipment(id=self.eq_id, name=self.eq_id,
                                                 drawing_refs=sorted(s for s in self.sheets)), units=units)

    def sheet_input(self, sid: str):
        """대조(compare_sheet) 입력. 원점은 기준 유닛 원점의 도면 좌표."""
        from ..sites.io_models import S07Out, S17Out, UnitRegion, ViewAxisMap, ViewItem
        from ..verify.compare import SheetInput
        sh = self.sheets[sid]
        root = self.root_of(sid)
        ro = self.unit_origin(root)
        org = self.sheet_origin(sid)
        views, ov, am, scales = [], {}, {}, {}
        for v in sh.views.values():
            if v.view_id not in org:
                continue
            ua, va, _ = VIEW_AXES[v.kind]
            views.append(ViewItem(view_id=v.view_id, bbox=tuple(v.box), kind=v.kind))
            ov[v.view_id] = (org[v.view_id][0] + ro[IDX[ua]] / v.scale, org[v.view_id][1] + ro[IDX[va]] / v.scale)
            am[v.view_id] = ViewAxisMap(u=ua, v=va)
            scales[v.view_id] = v.scale
        regions = [UnitRegion(unit_key=u.uid, view_entities={k: list(x) for k, x in u.entities.items()},
                              view_bbox={k: tuple(b) for k, b in u.boxes.items()})
                   for u in self.units.values() if u.sheet == sid]
        roles = {k: r for k, r in sh.roles.items() if r in ("visible", "hidden", "center", "phantom", "dimension",
                                                             "text", "border", "other")}
        from ..sites.io_models import S05Out
        return SheetInput(sheet_no=sid, root_unit=None, views=views, view_scales=scales,
                          units=S07Out(units=regions), layer_roles=S05Out(layer_roles=roles),
                          origin=S17Out(origin_view=ov, axis_map=am))

    def snapshot(self) -> dict:
        """작업 상태 요약(LLM 프롬프트·작업대 화면·trace에 같이 쓴다)."""
        return {"sheets": [s.summary() for s in self.sheets.values()],
                "units": [u.summary() for u in self.units.values()],
                "last_verify": None if self.last_verify is None else
                {k: self.last_verify.get(k) for k in ("score", "pass", "sheet")},
                "last_build": None if self.last_build is None else
                {k: self.last_build.get(k) for k in ("ok", "units", "issues")}}


def _full_lim(ir, margin: float = 0.05) -> Tuple[float, float, float, float]:
    from ..llm.probe import _lim
    return _lim(ir, None, margin)


def _fc(c: str) -> str:
    ok = ("frame", "conveyor", "linear_axis", "rotary_axis", "gripper", "station", "cover", "cabinet", "other")
    return c if c in ok else "other"


def finite(xs) -> bool:
    return all(isinstance(x, (int, float)) and math.isfinite(x) for x in xs)
