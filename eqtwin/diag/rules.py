"""진단 루프 규칙 resolver (S22 차이 원인 진단, S23 수정안 생성, S24 완료 판정)와 검증 함수.

S22 규칙 (유닛 id마다, 대조 보고 기준)
| 신호 | 원인 |
|---|---|
| 조립 불가 오류 | other |
| 도면에는 있고 명세에 없음 | missing_unit |
| 명세에 있는데 어느 조립도 기준 모델에서 빠짐(도면에는 있음) | hierarchy |
| 명세에만 있고 어느 도면에도 맞는 영역이 없음 | extra_unit |
| 한 뷰의 채움 비율이 상자↔원으로 다름 (차 > 0.08) | shape_kind |
| 관측 축 2개 이상에서 크기 비율이 같고 1이 아님 | scale |
| 크기 차 > 2 mm | size |
| 중심 차 > 2 mm | position |
조상에 position·scale·hierarchy 원인이 있으면 자손의 같은 증상은 뺀다(조상 수정으로 함께 풀린다).

S23 규칙: 원인 우선순위(extra_unit → hierarchy → scale → shape_kind → size → position)에서
규칙으로 고칠 수 있는 첫 종류를 그 종류 전체에 대해 한 패치로 고친다. missing_unit·other는 규칙이 답하지 않는다
(유닛 이름·기능·부모를 정해야 하므로 LLM·사람 몫).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from pydantic import ValidationError

from eqtwin.geom.build import Assembly, GeomError
from eqtwin.sites.base import Proposal, SiteDef, SiteInput
from eqtwin.spec.schema import EquipmentSpec

from .patch import PatchError, apply_patch

TOL_MM = 2.0
FILL_GAP = 0.08
RATIO_TOL = 0.03
NICE_RATIOS = [0.1, 0.2, 0.25, 0.5, 2.0, 4.0, 5.0, 10.0]
PRIORITY = ["other", "extra_unit", "hierarchy", "missing_unit", "scale", "shape_kind", "size", "position"]
PATCHABLE = ["extra_unit", "hierarchy", "scale", "shape_kind", "size", "position"]
AX = "XYZ"


def _spec(ctx) -> EquipmentSpec:
    s = ctx["spec"]
    return s if isinstance(s, EquipmentSpec) else EquipmentSpec.model_validate(s)


def _parents(spec: EquipmentSpec) -> Dict[str, Optional[str]]:
    return {u.id: u.parent for u in spec.units}


def _ancestors(pm: Dict[str, Optional[str]], uid: str) -> List[str]:
    out, cur = [], pm.get(uid)
    while cur is not None and cur not in out:
        out.append(cur)
        cur = pm.get(cur)
    return out


def _subtree_ids(spec: EquipmentSpec, uid: str) -> List[str]:
    kids: Dict[str, List[str]] = {}
    for u in spec.units:
        if u.parent:
            kids.setdefault(u.parent, []).append(u.id)
    out, stack = [], [uid]
    while stack:
        x = stack.pop(0)
        out.append(x)
        stack += kids.get(x, [])
    return out


def _vec(d: Dict[str, float]) -> np.ndarray:
    return np.array([float(d.get(a, 0.0)) for a in AX])


# ---- S22 ---------------------------------------------------------------------------------
def classify_unit(e: dict) -> Tuple[str, List[str]]:
    for ax, fd, fp in e.get("fill", []):
        if fd is not None and fp is not None and abs(fd - fp) > FILL_GAP:
            return "shape_kind", [f"{ax}축 방향 뷰 채움 비율 도면 {fd} / 모델 {fp}"]
    ds, dc = e.get("d_size", {}), e.get("d_center", {})
    ratios = [r for r in e.get("ratio", {}).values()]
    if len(ratios) >= 2 and all(abs(r - 1.0) > 0.05 for r in ratios):
        m = sum(ratios) / len(ratios)
        if max(ratios) - min(ratios) <= RATIO_TOL * m:
            return "scale", [f"크기 비율 {', '.join(f'{k}={v}' for k, v in e['ratio'].items())}"]
    big = {k: v for k, v in ds.items() if abs(v) > TOL_MM}
    if big:
        return "size", [f"크기 차(mm) {big}"]
    off = {k: v for k, v in dc.items() if abs(v) > TOL_MM}
    if off:
        return "position", [f"중심 차(mm) {off}"]
    return "other", ["mismatch이나 축별 차이가 허용 범위 안"]


def diagnose(report: dict, spec: EquipmentSpec) -> List[dict]:
    ids = {u.id for u in spec.units}
    pm = _parents(spec)
    causes: Dict[str, dict] = {}
    for s in report.get("sheets", []):
        if s.get("error"):
            msg = s["error"]
            uid = next((i for i in ids if f" {i}:" in f" {msg.split(': ', 1)[-1]}"), None)
            causes.setdefault(f"other|{s['sheet']}", {"type": "other", "unit": uid,
                                                       "evidence": [f"{s['sheet']}: {msg}"]})
    for uid, sheets in report.get("missing_in", {}).items():
        if uid in ids:
            causes[uid] = {"type": "hierarchy", "unit": uid,
                           "evidence": [f"도면 {', '.join(sheets)}에는 있으나 그 조립 기준 모델에 없음"]}
        else:
            causes[uid] = {"type": "missing_unit", "unit": uid,
                           "evidence": [f"도면 {', '.join(sheets)}에 있고 명세에 없음"]}
    for uid, sheets in report.get("extra_in", {}).items():
        if uid in causes:
            continue
        if uid in report.get("ok_in", {}):
            causes[uid] = {"type": "hierarchy", "unit": uid,
                           "evidence": [f"{', '.join(report['ok_in'][uid])}에서는 맞고 {', '.join(sheets)}에서는 명세에만 있음"]}
        else:
            causes[uid] = {"type": "extra_unit", "unit": uid,
                           "evidence": [f"명세에만 있고 도면 {', '.join(sheets)}에 맞는 영역 없음"]}
    for uid, e in report.get("units", {}).items():
        if uid in causes:
            continue
        t, ev = classify_unit(e)
        causes[uid] = {"type": t, "unit": uid, "evidence": ev}
    # 조상 원인으로 함께 풀리는 자손 증상 제거
    keep = {}
    for k, c in causes.items():
        uid = c["unit"]
        anc = _ancestors(pm, uid) if uid in ids else []
        drop = False
        for a in anc:
            ca = causes.get(a)
            if ca is None:
                continue
            if ca["type"] in ("scale", "hierarchy"):
                drop = True
            elif ca["type"] == "position" and c["type"] == "position":
                dc = report["units"].get(uid, {}).get("d_center", {})
                da = report["units"].get(a, {}).get("d_center", {})
                if all(abs(dc.get(x, 0) - da.get(x, 0)) <= 1.0 for x in AX):
                    drop = True
        if not drop:
            keep[k] = c
    out = sorted(keep.values(), key=lambda c: (PRIORITY.index(c["type"]), str(c["unit"])))
    return out


def s22_rule(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    rep = inp.context["compare_report"]
    if rep.get("ok"):
        return None
    spec = _spec(inp.context)
    causes = diagnose(rep, spec)
    if not causes:
        return None
    unknown = any(c["type"] == "other" for c in causes)
    conf = 0.5 if unknown else 0.9
    return Proposal(output={"causes": causes}, confidence=conf,
                    evidence=[f"{c['type']}:{c['unit']}" for c in causes[:10]], note="rule diag")


# ---- S23 ---------------------------------------------------------------------------------
class _Frames:
    """전체 조립(관절 home)의 유닛별 world 변환."""

    def __init__(self, spec: EquipmentSpec):
        self.asm = Assembly(spec)
        self.first: Dict[str, str] = {}
        for k in self.asm.order:
            self.first.setdefault(k.split("@")[0], k)

    def world(self, uid: str) -> np.ndarray:
        return self.asm.nodes[self.first[uid]].world

    def rot(self, uid: str) -> np.ndarray:
        return self.world(uid)[:3, :3]

    def origin(self, uid: str) -> np.ndarray:
        return self.world(uid)[:3, 3]

    def parent_rot(self, uid: str) -> np.ndarray:
        n = self.asm.nodes[self.first[uid]]
        return self.asm.nodes[n.parent].world[:3, :3] if n.parent else np.eye(3)

    def instances(self, uid: str) -> List[str]:
        return [k for k in self.asm.order if k.split("@")[0] == uid]


def _r(x) -> List[float]:
    return [round(float(v), 3) for v in x]


def _move_origin(spec, fr: _Frames, uid: str, d_world: np.ndarray, ops: List[dict]) -> None:
    """유닛 원점을 world에서 d만큼 옮기고 자식의 world 위치는 유지한다."""
    if np.allclose(d_world, 0, atol=1e-6):
        return
    u = spec.unit(uid)
    if u.parent is not None:
        ops.append({"op": "replace", "path": f"/units/{uid}/attach/pos",
                    "value": _r(np.asarray(u.attach.pos) + fr.parent_rot(uid).T @ d_world)})
    local = fr.rot(uid).T @ d_world
    for c in spec.units:
        if c.parent == uid:
            ops.append({"op": "replace", "path": f"/units/{c.id}/attach/pos",
                        "value": _r(np.asarray(c.attach.pos) - local)})


def _nice(r: float) -> float:
    best = min(NICE_RATIOS, key=lambda n: abs(n - r) / n)
    return best if abs(best - r) / best <= RATIO_TOL else round(r, 4)


def _fix_scale(spec, fr, rep, uid) -> List[dict]:
    e = rep["units"][uid]
    rs = list(e["ratio"].values())
    k = _nice(sum(rs) / len(rs))
    ops = []
    for x in _subtree_ids(spec, uid):
        u = spec.unit(x)
        p = u.shape.params
        if u.shape.kind == "box":
            ops.append({"op": "replace", "path": f"/units/{x}/shape/params/size", "value": _r(np.asarray(p["size"]) * k)})
        elif u.shape.kind == "cylinder":
            ops.append({"op": "replace", "path": f"/units/{x}/shape/params/radius", "value": round(p["radius"] * k, 3)})
            ops.append({"op": "replace", "path": f"/units/{x}/shape/params/height", "value": round(p["height"] * k, 3)})
        elif u.shape.kind in ("extrude", "revolve"):
            ops.append({"op": "replace", "path": f"/units/{x}/shape/params/profile",
                        "value": [_r(np.asarray(q) * k) for q in p["profile"]]})
            if "height" in p:
                ops.append({"op": "replace", "path": f"/units/{x}/shape/params/height", "value": round(p["height"] * k, 3)})
        else:
            raise PatchError(f"{x}: {u.shape.kind} 축척 보정 미지원")
        if x != uid:
            ops.append({"op": "replace", "path": f"/units/{x}/attach/pos", "value": _r(np.asarray(u.attach.pos) * k)})
            if u.repeat:
                ops.append({"op": "replace", "path": f"/units/{x}/repeat/pitch", "value": _r(np.asarray(u.repeat.pitch) * k)})
            if u.joint.type == "prismatic":
                ops.append({"op": "replace", "path": f"/units/{x}/joint/home", "value": round(u.joint.home * k, 3)})
    return ops


def _draw_box(e) -> Tuple[np.ndarray, np.ndarray]:
    lo = np.asarray(e["model_lo"], float) + _vec(e["d_lo"])
    hi = np.asarray(e["model_hi"], float) + _vec(e["d_hi"])
    return lo, hi


def _fix_shape_kind(spec, fr, rep, uid) -> List[dict]:
    e = rep["units"][uid]
    u = spec.unit(uid)
    lo, hi = _draw_box(e)
    R = fr.rot(uid)
    o = fr.origin(uid)
    ops: List[dict] = []
    circ = [ax for ax, fd, fp in e["fill"] if fd is not None and fp is not None and fd < fp - FILL_GAP]
    boxy = [ax for ax, fd, fp in e["fill"] if fd is not None and fp is not None and fd > fp + FILL_GAP]
    if boxy and u.shape.kind != "box":
        size_l = np.abs(R).T @ (hi - lo)
        s_w = R @ size_l
        o2 = np.where(s_w >= 0, lo, hi)
        ops.append({"op": "replace", "path": f"/units/{uid}/shape", "value": {"kind": "box", "params": {"size": _r(size_l)}}})
    elif circ and u.shape.kind != "cylinder":
        j = AX.index(circ[0])
        local_axis = R.T @ np.eye(3)[j]
        li = int(np.argmax(np.abs(local_axis)))
        rad = [i for i in range(3) if i != j]
        radius = float(np.mean([(hi[i] - lo[i]) for i in rad])) / 2
        height = float(hi[j] - lo[j])
        o2 = (lo + hi) / 2
        o2[j] = lo[j] if (R @ np.eye(3)[li])[j] >= 0 else hi[j]
        ops.append({"op": "replace", "path": f"/units/{uid}/shape",
                    "value": {"kind": "cylinder", "params": {"radius": round(radius, 3), "height": round(height, 3),
                                                             "axis": AX[li]}}})
    else:
        raise PatchError(f"{uid}: 형상 종류 판정 근거 부족")
    if u.parent is None:
        o2 = o                     # 최상위 유닛 원점은 설비 원점에 고정
    _move_origin(spec, fr, uid, o2 - o, ops)
    return ops


def _fix_size(spec, fr, rep, uid) -> List[dict]:
    e = rep["units"][uid]
    u = spec.unit(uid)
    R = fr.rot(uid)
    s_w, dlo, dhi = _vec(e["d_size"]), _vec(e["d_lo"]), _vec(e["d_hi"])
    ops: List[dict] = []
    if u.shape.kind == "box":
        size_l = np.asarray(u.shape.params["size"], float) + np.abs(R).T @ s_w
        if (size_l <= 0).any():
            raise PatchError(f"{uid}: 보정 후 크기 ≤ 0")
        sgn = R @ size_l
        d_o = np.where(sgn >= 0, dlo, dhi)
        ops.append({"op": "replace", "path": f"/units/{uid}/shape/params/size", "value": _r(size_l)})
    elif u.shape.kind == "cylinder":
        li = AX.index(u.shape.params.get("axis", "Z"))
        wa = R @ np.eye(3)[li]
        j = int(np.argmax(np.abs(wa)))
        rad = [i for i in range(3) if i != j and abs(s_w[i]) > 0]
        dr = float(np.mean([s_w[i] for i in rad])) / 2 if rad else 0.0
        r2 = u.shape.params["radius"] + dr
        h2 = u.shape.params["height"] + s_w[j]
        if r2 <= 0 or h2 <= 0:
            raise PatchError(f"{uid}: 보정 후 크기 ≤ 0")
        d_o = (dlo + dhi) / 2
        d_o[j] = dlo[j] if wa[j] >= 0 else dhi[j]
        ops.append({"op": "replace", "path": f"/units/{uid}/shape/params/radius", "value": round(r2, 3)})
        ops.append({"op": "replace", "path": f"/units/{uid}/shape/params/height", "value": round(h2, 3)})
    else:
        raise PatchError(f"{uid}: {u.shape.kind} 크기 보정 미지원")
    if u.parent is not None:
        _move_origin(spec, fr, uid, d_o, ops)
    return ops


def _fix_position(spec, fr, rep, uid) -> List[dict]:
    u = spec.unit(uid)
    if u.parent is None:
        raise PatchError(f"{uid}: 최상위 유닛 위치는 설비 원점(S17) 문제")
    c = _vec(rep["units"][uid]["d_center"])
    return [{"op": "replace", "path": f"/units/{uid}/attach/pos",
             "value": _r(np.asarray(u.attach.pos) + fr.parent_rot(uid).T @ c)}]


def _box_gap(a: Tuple[np.ndarray, np.ndarray], b: Tuple[np.ndarray, np.ndarray]) -> float:
    d = np.maximum(0.0, np.maximum(a[0] - b[1], b[0] - a[1]))
    return float(np.linalg.norm(d))


def _fix_hierarchy(spec, fr, rep, uid) -> List[dict]:
    sheets = {s["sheet"]: s for s in rep["sheets"]}
    roots = [sheets[s]["root_unit"] for s in rep.get("missing_in", {}).get(uid, []) if sheets.get(s, {}).get("root_unit")]
    if not roots:
        raise PatchError(f"{uid}: 어느 조립도 소속인지 근거 없음")
    root = roots[0]
    own = set(_subtree_ids(spec, uid))
    cands = [x for x in _subtree_ids(spec, root) if x not in own]
    ub = fr.asm.world_mesh(fr.first[uid]).bounds
    best = None
    for c in cands:
        for k in fr.instances(c):
            cb = fr.asm.world_mesh(k).bounds
            g = _box_gap((ub[0], ub[1]), (cb[0], cb[1]))
            vol = float(np.prod(np.maximum(cb[1] - cb[0], 1e-9)))
            cand = (round(g, 3), vol, k)
            if best is None or cand < best:
                best = cand
    if best is None:
        raise PatchError(f"{uid}: 부모 후보 없음")
    pk = best[2]
    pw = fr.asm.nodes[pk].world
    pos = pw[:3, :3].T @ (fr.origin(uid) - pw[:3, 3])
    return [{"op": "replace", "path": f"/units/{uid}/parent", "value": pk.split("@")[0]},
            {"op": "replace", "path": f"/units/{uid}/attach/pos", "value": _r(pos)}]


def make_patch(causes: List[dict], spec: EquipmentSpec, rep: dict) -> Tuple[Optional[List[dict]], str]:
    fr = _Frames(spec)
    by_type: Dict[str, List[str]] = {}
    for c in causes:
        if c.get("unit"):
            by_type.setdefault(c["type"], []).append(c["unit"])
    fixers = {"scale": _fix_scale, "shape_kind": _fix_shape_kind, "size": _fix_size,
              "position": _fix_position, "hierarchy": _fix_hierarchy}
    for t in PATCHABLE:
        uids = by_type.get(t)
        if not uids:
            continue
        ops: List[dict] = []
        try:
            for uid in uids:
                if t == "extra_unit":
                    if any(u.parent == uid for u in spec.units):
                        raise PatchError(f"{uid}: 자식이 있어 규칙으로 지우지 않음")
                    ops.append({"op": "remove", "path": f"/units/{uid}"})
                else:
                    ops += fixers[t](spec, fr, rep, uid)
        except (PatchError, KeyError, GeomError, ValueError):
            continue
        if ops:
            return ops, f"{t} 보정: {', '.join(uids)}"
    return None, ""


def s23_rule(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ctx = inp.context
    rep = ctx.get("compare_report")
    if not rep:
        return None
    spec = _spec(ctx)
    causes = [c if isinstance(c, dict) else c.model_dump() for c in ctx["causes"]]
    try:
        ops, why = make_patch(causes, spec, rep)
    except (GeomError, KeyError, ValueError):
        return None
    if not ops:
        return None
    return Proposal(output={"patch": ops, "rationale": why}, confidence=0.9, evidence=[why], note="rule patch")


# ---- S24 ---------------------------------------------------------------------------------
def s24_rule(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ctx = inp.context
    hist = ctx["metrics_history"]
    it = int(ctx["iteration"])
    mx = int(ctx.get("max_iter", 5))
    last = hist[-1] if hist else {"ok": False, "defect": None}
    if last.get("ok"):
        return Proposal(output={"status": "pass", "reasons": ["모든 도면 대조 통과"]}, confidence=1.0)
    if ctx.get("exhausted"):
        return Proposal(output={"status": "handoff", "reasons": [ctx.get("exhausted_reason") or "더 시도할 주체 없음"]},
                        confidence=1.0)
    if it >= mx:
        return Proposal(output={"status": "handoff", "reasons": [f"반복 상한 {mx}회 도달"]}, confidence=1.0)
    return Proposal(output={"status": "continue", "reasons": [f"결함 점수 {last.get('defect')}"]}, confidence=1.0)


def diag_rules() -> Dict[str, object]:
    return {"S22": s22_rule, "S23": s23_rule, "S24": s24_rule}


# ---- 검증 함수 ---------------------------------------------------------------------------
def validate_s22(site, inp, out) -> List[str]:
    if not out.causes:
        return ["원인이 비어 있음"]
    rep = inp.context.get("compare_report", {})
    known = set(rep.get("spec_units", [])) | set(rep.get("missing_in", {})) | set(rep.get("units", {})) \
        | {f["key"].split("@")[0] for f in rep.get("flags", [])}
    spec = inp.context.get("spec")
    if spec is not None:
        known |= {u["id"] if isinstance(u, dict) else u.id for u in (spec["units"] if isinstance(spec, dict) else spec.units)}
    return [f"모르는 유닛 {c.unit}" for c in out.causes if c.unit is not None and c.unit not in known]


def validate_s23(site, inp, out) -> List[str]:
    try:
        spec = _spec(inp.context)
    except ValidationError as e:
        return [f"입력 명세 형식 오류: {e.errors()[0]['loc']}"]
    try:
        apply_patch(spec, out.patch)
    except PatchError as e:
        return [f"패치 적용 불가: {e}"]
    return []
