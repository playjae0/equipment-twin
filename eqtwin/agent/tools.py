"""에이전트 도구(agent-1.0, R19). 모두 코드이고 결정적이다(같은 상태·인자 → 같은 결과).

도구 결과는 JSON으로 LLM에 돌려주고, 그림이 있으면 다음 요청에 붙인다.
임의 코드 생성·실행 도구는 없다(보안·재현성). 규칙은 rule_opinion으로 '참고 의견'만 준다.
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .state import (DEFAULT_HEIGHT, SHEET_TYPES, VIEW_AXES, AgentError, UnitState, View, Work, dim_scale, r3)

PLAN_KINDS = {"plan": "top"}        # 배치도 평면은 top으로 본다
MAX_LIST = 60                       # 목록 도구 기본 상한


@dataclass
class ToolResult:
    data: Dict[str, Any]
    images: List[bytes] = field(default_factory=list)
    stage: Optional[int] = None      # 이 도구로 도달한 단계(1 종류 ~ 5 대조 통과)


@dataclass
class ToolCtx:
    image_px: int = 1600
    verify_pass: float = 0.9
    out: Optional[Path] = None
    rules: Optional[Callable[[], Any]] = None       # 규칙 통로 결과를 돌려주는 함수(처음 부를 때 한 번 실행)
    glb: Optional[Path] = None


@dataclass
class Tool:
    name: str
    group: str
    args: str
    desc: str
    fn: Callable[[Work, dict, ToolCtx], ToolResult]


TOOLS: Dict[str, Tool] = {}


def tool(name: str, group: str, args: str, desc: str):
    def deco(fn):
        TOOLS[name] = Tool(name, group, args, desc, fn)
        return fn
    return deco


def _png_ir(ir, px: int, region=None, highlight=()) -> bytes:
    from ..io.render import render_ir
    with tempfile.TemporaryDirectory() as d:
        return Path(render_ir(ir, Path(d) / "p.png", region=region, px=px, highlight=highlight)).read_bytes()


def _region(w: Work, a: dict, sh) -> Optional[List[float]]:
    if a.get("box") is None and a.get("nbox") is None:
        return None
    return w.box_arg(a, sh)


def _in(b, box) -> bool:
    return b is not None and not (b[2] < box[0] or b[0] > box[2] or b[3] < box[1] or b[1] > box[3])


def _limit(a: dict) -> int:
    try:
        return max(1, min(int(a.get("limit", MAX_LIST)), 400))
    except (TypeError, ValueError):
        raise AgentError("limit는 정수")


# 보기 --------------------------------------------------------------------------------------------
@tool("sheets", "보기", "{}", "도면 목록: 파일, 엔티티·글자·치수·표 개수, 범위, 정한 종류와 뷰")
def t_sheets(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    return ToolResult({"sheets": [s.summary() for s in w.sheets.values()]})


@tool("look", "보기", '{"sheet": id, "box"?: [x0,y0,x1,y1], "px"?: 정수, "units"?: true}',
      "도면(또는 영역) 그림. 결과 id·lim(그림 범위 도면 좌표)을 nbox+of로 다시 쓸 수 있다. units=true면 지정한 유닛 엔티티를 빨갛게")
def t_look(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    from ..llm.probe import _lim
    sh = w.sheet(a.get("sheet"))
    reg = _region(w, a, sh)
    px = int(a.get("px") or c.image_px)
    px = max(256, min(px, c.image_px))
    hl = [i for u in w.units.values() if u.sheet == sh.sid for ids in u.entities.values() for i in ids] \
        if a.get("units") else []
    lim = _lim(sh.ir, reg, 0.05)
    lid = f"L{len(w.looks) + 1}"
    w.looks[lid] = {"sheet": sh.sid, "lim": list(lim), "px": px}
    return ToolResult({"id": lid, "sheet": sh.sid, "lim": [r3(x) for x in lim], "px": px,
                       "note": "nbox는 이 그림 기준 0~1(왼쪽 위 원점), of에 이 id"},
                      [_png_ir(sh.ir, px, reg, hl)])


@tool("entities", "보기", '{"sheet": id, "box"?: [..], "kinds"?: ["LINE",..], "limit"?: 정수}',
      "선·원·호 목록(id, 종류, 레이어, 역할, 경계). 개수와 레이어별 개수도")
def t_entities(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    reg = _region(w, a, sh)
    kinds = {k.upper() for k in a.get("kinds") or []}
    rows, by_layer = [], {}
    for e in sh.ir.entities:
        if kinds and e.kind not in kinds:
            continue
        if reg is not None and not _in(e.bbox, reg):
            continue
        by_layer[e.layer] = by_layer.get(e.layer, 0) + 1
        rows.append({"id": e.id, "kind": e.kind, "layer": e.layer, "role": sh.roles.get(e.layer, "visible"),
                     "bbox": [r3(x) for x in e.bbox] if e.bbox else None})
    n = _limit(a)
    return ToolResult({"sheet": sh.sid, "count": len(rows), "by_layer": by_layer, "items": rows[:n],
                       "truncated": len(rows) > n})


@tool("texts", "보기", '{"sheet": id, "box"?: [..], "limit"?: 정수}', "글자 목록(id, 내용, 위치, 높이)")
def t_texts(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    reg = _region(w, a, sh)
    rows = [{"id": t.id, "text": t.text[:80], "pos": [r3(t.insert[0]), r3(t.insert[1])], "h": r3(t.height)}
            for t in sh.ir.texts if reg is None or _in([t.insert[0], t.insert[1]] * 2, reg)]
    n = _limit(a)
    return ToolResult({"sheet": sh.sid, "count": len(rows), "items": rows[:n], "truncated": len(rows) > n})


@tool("dims", "보기", '{"sheet": id, "box"?: [..], "limit"?: 정수}',
      "치수 목록(id, 종류, 표시값, 도면 길이, 위치). 표시값/도면 길이 = 축척")
def t_dims(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    reg = _region(w, a, sh)
    rows = []
    for d in sh.ir.dimensions:
        if reg is not None and d.defpoints:
            xs, ys = [p[0] for p in d.defpoints], [p[1] for p in d.defpoints]
            if not _in([min(xs), min(ys), max(xs), max(ys)], reg):
                continue
        rows.append({"id": d.id, "type": d.dimtype, "value": d.measurement,
                     "draw_len": None if d.geom_measurement is None else r3(d.geom_measurement),
                     "at": [r3(d.defpoints[0][0]), r3(d.defpoints[0][1])] if d.defpoints else None})
    n = _limit(a)
    return ToolResult({"sheet": sh.sid, "count": len(rows), "items": rows[:n], "truncated": len(rows) > n})


@tool("tables", "보기", '{"sheet": id}', "표(부품표·표제란 등) 행 목록")
def t_tables(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    return ToolResult({"sheet": sh.sid, "tables": [{"id": t.id, "bbox": [r3(x) for x in t.bbox],
                                                    "rows": [r[:8] for r in t.rows[:30]]} for t in sh.ir.tables]})


@tool("blocks", "보기", '{"sheet": id}', "블록 삽입 이름별 개수와 속성 예")
def t_blocks(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    by: Dict[str, dict] = {}
    for b in sh.ir.blocks:
        d = by.setdefault(b.name, {"name": b.name, "count": 0, "attribs": b.attribs})
        d["count"] += 1
    return ToolResult({"sheet": sh.sid, "blocks": sorted(by.values(), key=lambda d: -d["count"])[:MAX_LIST]})


# 참고 --------------------------------------------------------------------------------------------
@tool("rule_opinion", "참고", '{"site": "S01"|"S02"|…|"spec", "sheet"?: id}',
      "기존 판단 자리 규칙의 답·신뢰도·근거(참고만, 따를 의무 없음). site=spec이면 규칙 통로 명세 요약")
def t_rule(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    if c.rules is None:
        return ToolResult({"available": False, "note": "규칙 통로를 쓸 수 없음"})
    try:
        res = c.rules()
    except Exception as e:      # 규칙 통로가 실도면에서 실패해도 에이전트는 계속
        return ToolResult({"available": False, "error": f"{type(e).__name__}: {str(e)[:200]}"})
    site = str(a.get("site") or "")
    if site == "spec":
        sp = res.spec
        return ToolResult({"units": [] if sp is None else [
            {"id": u.id, "name": u.name, "shape": u.shape.kind, "parent": u.parent} for u in sp.units],
            "human_queue": len(res.runner.queue.items), "error": res.error})
    sid = a.get("sheet")
    scope = f"sheet:{sid}" if sid else None
    calls = [x for x in res.runner.log.calls if x.site_id == site and (scope is None or x.scope_id == scope
                                                                         or x.scope_id.startswith("unit:"))]
    if not calls:
        return ToolResult({"site": site, "calls": 0, "note": "이 자리·범위의 규칙 답 없음"})
    from ..llm.protocol import _plain
    rows = [{"scope": x.scope_id, "resolver": x.resolver, "output": _plain(x.output, 20),
             "confidence": x.confidence, "evidence": x.evidence[:4], "accepted": x.accepted} for x in calls[-8:]]
    return ToolResult({"site": site, "calls": len(calls), "last": rows})


# 지정 --------------------------------------------------------------------------------------------
@tool("set_sheet", "지정", '{"sheet": id, "type": "part|assembly|ga|layout|excluded|other", "note"?: 글}',
      "도면 종류. excluded는 3D에 쓰지 않음")
def t_set_sheet(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    t = str(a.get("type") or "")
    if t not in SHEET_TYPES:
        raise AgentError(f"type은 {', '.join(SHEET_TYPES)} 중 하나")
    sh.stype, sh.note = t, str(a.get("note") or "")[:200]
    if t == "excluded":
        for uid in [u.uid for u in w.units.values() if u.sheet == sh.sid]:
            del w.units[uid]
    return ToolResult({"sheet": sh.sid, "type": t}, stage=1)


@tool("set_layers", "지정", '{"sheet": id, "roles": {레이어: "visible|hidden|center|dimension|text|border|other"}}',
      "레이어 역할 고치기(스냅·윤곽에 쓰임)")
def t_set_layers(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    roles = a.get("roles") or {}
    ok = {"visible", "hidden", "center", "phantom", "dimension", "text", "border", "other"}
    bad = [k for k, r in roles.items() if r not in ok]
    if bad:
        raise AgentError(f"알 수 없는 역할: {bad}")
    sh.roles.update({str(k): str(r) for k, r in roles.items()})
    return ToolResult({"sheet": sh.sid, "roles": sh.roles})


@tool("set_views", "지정", '{"sheet": id, "views": [{"view_id": 이름, "kind": "front|top|side_right|plan", '
      '"box"|"nbox"+"of": .., "scale"?: 숫자}]}',
      "뷰 상자들(기존 뷰 교체). 코드가 상자 안 선으로 경계를 다시 잡고, scale이 없으면 치수로 축척을 정함")
def t_set_views(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    vs = a.get("views")
    if not isinstance(vs, list) or not vs:
        raise AgentError("views는 1개 이상 목록")
    new: Dict[str, View] = {}
    rows = []
    for i, v in enumerate(vs):
        if not isinstance(v, dict):
            raise AgentError(f"views[{i}]는 객체")
        kind = PLAN_KINDS.get(str(v.get("kind")), str(v.get("kind")))
        if kind not in VIEW_AXES:
            raise AgentError(f"views[{i}].kind는 front, top, side_right, plan 중 하나")
        vid = str(v.get("view_id") or kind)
        rough = w.box_arg(v, sh, f"views[{i}]")
        snapped, ids = w.snap(sh, rough)
        if snapped is None:
            raise AgentError(f"views[{i}] {vid}: 상자 안에 형상 선이 없음(상자 위치·레이어 역할 확인)")
        if v.get("scale") is not None:
            scale, how = float(v["scale"]), "지정"
        else:
            scale, n = dim_scale(sh.ir, snapped)
            how = f"치수 {n}개" if n else "치수 없음 → 1"
        if scale <= 0:
            raise AgentError(f"views[{i}].scale은 양수")
        new[vid] = View(vid, kind, snapped, rough, scale)
        rows.append({"view_id": vid, "kind": kind, "box": [r3(x) for x in snapped], "entities": len(ids),
                     "scale": scale, "scale_from": how})
    sh.views = new
    for u in w.units.values():
        if u.sheet == sh.sid:
            for k in [k for k in u.boxes if k not in new]:
                u.boxes.pop(k, None)
                u.entities.pop(k, None)
    return ToolResult({"sheet": sh.sid, "views": rows}, stage=2)


def _snap_unit(w: Work, sh, u: UnitState, boxes: dict) -> List[dict]:
    if not isinstance(boxes, dict) or not boxes:
        raise AgentError("boxes는 {뷰 id: {box|nbox,of}} 또는 {뷰 id: [x0,y0,x1,y1]}")
    rows = []
    for vid, b in boxes.items():
        if vid not in sh.views:
            raise AgentError(f"도면 {sh.sid}에 없는 뷰 {vid!r} (set_views 먼저, 있는 뷰: {', '.join(sh.views) or '없음'})")
        arg = {"box": b} if isinstance(b, list) else dict(b or {})
        rough = w.box_arg(arg, sh, f"boxes.{vid}")
        snapped, ids = w.snap(sh, rough)
        if snapped is None:
            raise AgentError(f"{vid}: 상자 안에 형상 선이 없음")
        u.rough[vid], u.boxes[vid], u.entities[vid] = rough, snapped, ids
        v = sh.views[vid]
        ua, va, _ = VIEW_AXES[v.kind]
        rows.append({"view": vid, "box": [r3(x) for x in snapped], "entities": len(ids),
                     "size_mm": {ua: r3((snapped[2] - snapped[0]) * v.scale), va: r3((snapped[3] - snapped[1]) * v.scale)}})
    return rows


@tool("add_unit", "지정", '{"sheet": id, "name": 글, "boxes": {뷰 id: [x0,y0,x1,y1] 또는 {"nbox":..,"of":..}}, '
      '"class"?: "frame|conveyor|linear_axis|rotary_axis|gripper|station|cover|cabinet|other", "height"?: mm, "id"?: 글}',
      "유닛 추가(뷰별 대략 상자 → 코드가 선으로 경계를 다시 잡음). 같은 id면 고침")
def t_add_unit(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sh = w.sheet(a.get("sheet"))
    if sh.stype == "excluded":
        raise AgentError(f"도면 {sh.sid}는 excluded(set_sheet로 바꾼 뒤)")
    if not sh.views:
        raise AgentError(f"도면 {sh.sid}에 뷰가 없음(set_views 먼저)")
    n0 = w.n_unit
    uid = str(a.get("id") or "") or w.new_uid()
    old = w.units.get(uid)
    u = UnitState(uid, str(a.get("name") or uid)[:60], sh.sid, str(a.get("class") or "other"))
    try:
        if a.get("height") is not None:
            u.height = float(a["height"])
        rows = _snap_unit(w, sh, u, a.get("boxes"))
    except (AgentError, TypeError, ValueError) as e:
        w.n_unit = n0              # 실패한 추가는 번호를 쓰지 않는다
        raise AgentError(str(e))
    if old is not None:
        u.root, u.pos, u.rot = old.root, old.pos, old.rot
    w.units[uid] = u
    lo, hi, probs = w.unit_extent(u)
    return ToolResult({"unit": uid, "views": rows, "size_mm": [r3(hi[i] - lo[i]) for i in range(3)],
                       "problems": probs}, stage=3)


@tool("remove_unit", "지정", '{"unit": id}', "유닛 빼기")
def t_remove_unit(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    u = w.unit(a.get("unit"))
    del w.units[u.uid]
    return ToolResult({"removed": u.uid, "units": len(w.units)})


# 형상 --------------------------------------------------------------------------------------------
def outlines(w: Work, u: UnitState) -> Dict[str, dict]:
    from ..sites.rules import outline as OL
    sh = w.sheets[u.sheet]
    ve = {sh.views[k].kind: ids for k, ids in u.entities.items() if k in sh.views}
    sc = {sh.views[k].kind: sh.views[k].scale for k in u.entities if k in sh.views}
    return OL.extract(sh.ir, sh.roles, ve, sc)


@tool("shape_candidates", "형상", '{"unit": id}',
      "유닛 뷰 윤곽에서 만든 형상 후보(box·cylinder·prism·lathe·hull)와 뷰별 투영 IoU. set_shape에 후보 id")
def t_candidates(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    from ..sites.rules import outline as OL
    u = w.unit(a.get("unit"))
    outl = outlines(w, u)
    if len(outl) < 2:
        u.candidates = []
        return ToolResult({"unit": u.uid, "candidates": [], "outlines": OL.outline_summary(outl),
                           "note": "뷰가 2개 미만 → 후보 없음. set_shape로 box(높이) 또는 직접 값"})
    cands = OL.candidates(outl)
    OL.score_candidates(outl, cands)
    u.candidates = cands
    best, conf, why = OL.pick(cands)
    return ToolResult({"unit": u.uid, "candidates": OL.summary(cands), "outlines": OL.outline_summary(outl),
                       "rule_pick": None if best is None else {"id": best["id"], "why": why}})


@tool("set_shape", "형상", '{"unit": id, "candidate"?: "C3", "shape"?: {"kind": .., "params": {..}}, "height"?: mm}',
      "형상 정하기: 후보 id 또는 직접 값(box size, cylinder radius·height·axis, prism, lathe, library). "
      "height만 주면 뷰 경계 상자 + 그 높이")
def t_set_shape(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    from ..geom.build import shape_mesh_local
    from ..spec.schema import Shape
    u = w.unit(a.get("unit"))
    if a.get("candidate"):
        cid = str(a["candidate"])
        m = {x["id"]: x for x in u.candidates}
        if cid not in m:
            raise AgentError(f"없는 후보 {cid} (shape_candidates 먼저, 있는 후보: {', '.join(m) or '없음'})")
        shape, src = m[cid]["shape"], cid
    elif a.get("shape") is not None:
        try:
            shape, src = Shape(**a["shape"]).model_dump(mode="json"), "direct"
        except Exception as e:
            raise AgentError(f"shape 형식: {str(e)[:200]}")
    elif a.get("height") is not None:
        u.height = float(a["height"])
        shape, src = w.auto_shape(u), "auto"
    else:
        raise AgentError("candidate, shape, height 중 하나")
    try:
        mesh = shape_mesh_local(shape, u.uid)
    except Exception as e:
        raise AgentError(f"만들 수 없는 형상: {str(e)[:200]}")
    u.shape, u.shape_from = shape, src
    ext = mesh.bounds[1] - mesh.bounds[0]
    lo, hi, _ = w.unit_extent(u)
    want = [hi[i] - lo[i] for i in range(3)]
    return ToolResult({"unit": u.uid, "kind": shape["kind"], "from": src, "size_mm": [r3(x) for x in ext],
                       "view_size_mm": [r3(x) for x in want],
                       "size_match": all(abs(ext[i] - want[i]) <= max(1.0, 0.01 * want[i]) for i in range(3))}, stage=4)


# 배치 --------------------------------------------------------------------------------------------
@tool("place", "배치", '{"unit": id, "root"?: true, "pos"?: [x,y,z] mm, "rot"?: [rx,ry,rz] 도, "auto"?: true}',
      "배치 고치기. 기본은 뷰에서 자동 계산. root=true면 그 도면의 기준 유닛, auto=true면 직접 값 지움")
def t_place(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    u = w.unit(a.get("unit"))
    if a.get("root"):
        for x in w.units.values():
            if x.sheet == u.sheet:
                x.root = False
        u.root = True
    if a.get("auto"):
        u.pos = None
    if a.get("pos") is not None:
        p = a["pos"]
        if not (isinstance(p, list) and len(p) == 3):
            raise AgentError("pos는 숫자 3개")
        u.pos = [float(x) for x in p]
    if a.get("rot") is not None:
        r = a["rot"]
        if not (isinstance(r, list) and len(r) == 3):
            raise AgentError("rot는 숫자 3개(도)")
        u.rot = [float(x) for x in r]
    lo, hi, probs = w.unit_extent(u)
    return ToolResult({"unit": u.uid, "origin_mm": [r3(x) for x in w.unit_origin(u)], "rot": u.rot,
                       "root": w.root_of(u.sheet).uid, "problems": probs})


# 확인 --------------------------------------------------------------------------------------------
def build_spec(w: Work, c: ToolCtx) -> dict:
    from ..geom.build import Assembly
    from ..spec.validate import validate_spec
    sp = w.to_spec()
    if sp is None:
        return {"ok": False, "units": 0, "issues": ["유닛 없음(add_unit 먼저)"]}
    rep = validate_spec(sp)
    issues = [f"{i.code} {i.unit or ''} {i.message}".strip() for i in rep.issues][:20]
    res = {"ok": rep.ok, "units": len(sp.units), "issues": issues, "sheet": w.model_sheets()[0],
           "no_shape": sorted(u.uid for u in w.units.values() if u.shape is None)}
    try:
        asm = Assembly(sp)
        b = asm.bounds()
        res["size_mm"] = [r3(b[1][i] - b[0][i]) for i in range(3)]
        if c.glb is not None:
            asm.export_glb(c.glb)
            res["glb"] = c.glb.name
    except Exception as e:
        res.update(ok=False, issues=issues + [f"조립 실패: {str(e)[:200]}"])
    w.last_build = res
    return res


@tool("build", "확인", "{}", "명세 검사 + 3D(glb). 형상을 안 정한 유닛은 뷰 경계 상자")
def t_build(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    res = build_spec(w, c)
    return ToolResult(res, stage=4 if res["ok"] else None)


def verify_sheet(w: Work, c: ToolCtx, sid: Optional[str] = None, keep_geom: bool = False):
    from ..geom.build import Assembly
    from ..verify.compare import compare_sheet
    sids = w.model_sheets()
    if not sids:
        raise AgentError("유닛 없음(add_unit 먼저)")
    sid = sid or sids[0]
    sp = w.to_spec(sid)
    asm = Assembly(sp)
    return compare_sheet(asm, w.sheets[sid].ir, w.sheet_input(sid), keep_geom=keep_geom), asm


@tool("verify", "확인", '{"sheet"?: id}',
      "투영 대조: 3D를 뷰마다 투영해 도면 선 실루엣과 IoU. score = 뷰 IoU 최소. 유닛별 어긋남 표")
def t_verify(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    sid = a.get("sheet")
    if sid is not None:
        w.sheet(sid)
    try:
        sr, asm = verify_sheet(w, c, sid)
    except AgentError:
        raise
    except Exception as e:
        raise AgentError(f"대조 실패: {str(e)[:200]}")
    rows = [{"unit": u.key, "view": u.view, "status": u.status, "iou": u.iou, "d_center_mm": u.dc_mm,
             "d_size_mm": u.dsize_mm} for v in sr.views for u in v.units]
    bad = [r for r in rows if r["status"] != "ok"]
    score = round(sr.min_view_iou, 4) if sr.views else 0.0
    res = {"sheet": sr.sheet_no, "score": score, "pass": bool(score >= c.verify_pass and sr.error is None),
           "verify_pass": c.verify_pass, "views": {v.view: v.view_iou for v in sr.views},
           "units_ok": len(rows) - len(bad), "units_flagged": bad[:20], "error": sr.error}
    w.last_verify = res
    return ToolResult(res, stage=5 if res["pass"] else None)


@tool("render", "확인", '{"view"?: "iso|front|top|side_right", "px"?: 정수}', "지금 3D 그림")
def t_render(w: Work, a: dict, c: ToolCtx) -> ToolResult:
    from ..geom.build import Assembly
    from ..geom.preview import render_assembly
    sp = w.to_spec()
    if sp is None:
        raise AgentError("유닛 없음")
    view = str(a.get("view") or "iso")
    if view not in ("iso", "front", "top", "side_right"):
        raise AgentError("view는 iso, front, top, side_right")
    px = max(256, min(int(a.get("px") or 900), c.image_px))
    with tempfile.TemporaryDirectory() as d:
        p = render_assembly(Assembly(sp), Path(d) / "r.png", px=px, view=view)
        img = Path(p).read_bytes()
    return ToolResult({"view": view, "units": len(sp.units)}, [img])


def catalog() -> str:
    """system 프롬프트에 넣는 도구 목록."""
    lines = []
    group = None
    for t in TOOLS.values():
        if t.group != group:
            group = t.group
            lines.append(f"[{group}]")
        lines.append(f"- {t.name} {t.args}: {t.desc}")
    lines.append("[끝]")
    lines.append('- done {"summary": 글}: 끝(대조 통과 후). 통과 전이면 한 번 되묻는다')
    lines.append('- give_up {"reason": 글}: 더 못 함. 이유를 사람이 읽을 평문으로')
    return "\n".join(lines)


DEFAULT_HEIGHT_MM = DEFAULT_HEIGHT
