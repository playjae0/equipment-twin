"""설비·유닛 범위 규칙 resolver: S11, S13~S19, S21 (rules-1.0).

좌표 규칙: 뷰별 형상 경계(도면 좌표) → 설비 원점(S17)·축척(S04)으로 설비 좌표(mm) 구간.
형상 원점 규칙은 mock/model.py, eqtwin/geom/build.py와 같다(box = 바닥 최소 모서리, cylinder = 축 시작 면 중심).
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple

from ..base import Proposal, SiteDef, SiteInput
from . import geom2d as g
from .sheet_rules import r3

LOS = {"front": "Y", "top": "Z", "side_right": "X"}   # 뷰 시선 축
IDX = {"X": 0, "Y": 1, "Z": 2}


# S11 도면 간 참조 ------------------------------------------------------------------
REF_RX = re.compile(r"(?:SEE|REF\.?|REFER\s+TO)\s*(?:DWG|DRAWING|DRG)\.?\s*(?:NO\.?)?\s*[:#]?\s*([A-Z0-9][A-Z0-9_\-./]*)",
                    re.I)
REF_KO = re.compile(r"([A-Z0-9][A-Z0-9_\-./]*)\s*(?:도면\s*)?참조")


def s11_drawing_refs(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    sheets = set(inp.context["sheets"])
    refs, unknown = [], 0
    for t in inp.context["ref_texts"]:
        m = REF_RX.search(t["text"]) or REF_KO.search(t["text"])
        if not m:
            continue
        target = m.group(1).rstrip(".")
        if target not in sheets:
            unknown += 1
        refs.append({"source_sheet": t["sheet"], "marker": t["id"], "target_sheet": target, "target_view": None})
    conf = 0.95 if unknown == 0 else 0.7
    return Proposal(output={"refs": refs}, confidence=conf,
                    evidence=[f"참조 표기 {len(refs)}개, 묶음에 없는 대상 {unknown}개"])


# 공통: 뷰 형상 → 설비 좌표 -----------------------------------------------------------
def unit_world(view_bbox: Dict[str, List[float]], origin: Dict[str, Tuple[float, float]],
               scales: Dict[str, float]) -> Tuple[List[float], List[float], bool]:
    """(lo, hi, 일관성). 두 뷰에 나오는 축은 두 값이 0.5 mm 안에서 같아야 일관."""
    idx = IDX
    vals: Dict[str, List[Tuple[float, float]]] = {"X": [], "Y": [], "Z": []}
    for view, bb in view_bbox.items():
        if view not in g.VIEW_AXES or view not in origin:
            continue
        ua, va, _ = g.VIEW_AXES[view]
        k = scales.get(view, 1.0)
        ou, ov = origin[view]
        vals[ua].append(((bb[0] - ou) * k, (bb[2] - ou) * k))
        vals[va].append(((bb[1] - ov) * k, (bb[3] - ov) * k))
    lo, hi, ok = [math.nan] * 3, [math.nan] * 3, True
    for ax, lst in vals.items():
        if not lst:
            ok = False
            continue
        lo[idx[ax]], hi[idx[ax]] = lst[0]
        for a, b in lst[1:]:
            if abs(a - lst[0][0]) > 0.5 or abs(b - lst[0][1]) > 0.5:
                ok = False
    return lo, hi, ok


def shape_origin(shape: dict, lo: List[float], hi: List[float]) -> List[float]:
    if shape["kind"] == "cylinder":
        ax = IDX[shape["params"]["axis"]]
        o = [(lo[i] + hi[i]) / 2 for i in range(3)]
        o[ax] = lo[ax]
        return o
    return list(lo)


# S13 형상 근사 ---------------------------------------------------------------------
def s13_shape_approx(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    """윤곽 후보(R15)가 있고 뷰 중 하나라도 사각형·원이 아니거나 구멍이 있으면 후보에서 고른다.
    모든 뷰가 사각형(또는 원 + 사각형)이면 이전 상자·원통 규칙 그대로(M1·M2 결과 유지)."""
    from . import outline as OL
    cands = inp.context.get("candidates")
    outl = inp.context.get("outlines")
    if cands and outl and inp.context.get("shape_mode", "outline") == "outline":
        kinds = {v: OL.view_kind(o) for v, o in outl.items()}
        if any(k == "profile" for k in kinds.values()):
            c, conf, why = OL.pick(cands)
            if c is not None:
                return Proposal(output={"shape": c["shape"], "candidate": c["id"]}, confidence=conf,
                                evidence=[why, "뷰 " + ", ".join(f"{v}={k}" for v, k in sorted(kinds.items()))])
    return _s13_box(site, inp)


def s13_expand_candidate(site: SiteDef, inp: SiteInput, out: dict) -> dict:
    """S13 후처리: candidate(C1…)가 있으면 그 후보의 형상으로 shape를 채운다. 없는 id면 ValueError."""
    cid = out.get("candidate")
    if not cid:
        return out
    cands = {c["id"]: c for c in inp.context.get("candidates") or []}
    if cid not in cands:
        raise ValueError(f"없는 후보 {cid} (있는 후보: {', '.join(cands) or '없음'})")
    out["shape"] = cands[cid]["shape"]
    return out


def _s13_box(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    outl = inp.context["view_outlines"]          # view → {kind, bbox}
    scales = inp.context.get("view_scales") or {}
    ext: Dict[str, float] = {}
    for v, o in outl.items():
        if v not in g.VIEW_AXES:
            continue
        ua, va, _ = g.VIEW_AXES[v]
        k = scales.get(v, 1.0)
        b = o["bbox"]
        ext.setdefault(ua, (b[2] - b[0]) * k)
        ext.setdefault(va, (b[3] - b[1]) * k)
    circles = [v for v, o in outl.items() if o["kind"] == "circle" and v in LOS]
    if circles:
        v = circles[0]
        b = outl[v]["bbox"]
        axis = LOS[v]
        r = (b[2] - b[0]) * scales.get(v, 1.0) / 2
        h = ext.get(axis)
        if h is None:
            return Proposal(output={"shape": {"kind": "cylinder", "params": {"radius": r3(r), "height": r3(2 * r),
                                                                             "axis": axis}}},
                            confidence=0.5, evidence=[f"{v} 원, 축 방향 길이 뷰 없음"])
        return Proposal(output={"shape": {"kind": "cylinder", "params": {"radius": r3(r), "height": r3(h),
                                                                         "axis": axis}}},
                        confidence=0.95, evidence=[f"{v}에서 원 → {axis}축 원통"])
    if not all(a in ext for a in "XYZ"):
        return Proposal(output={"shape": {"kind": "box", "params": {"size": [r3(ext.get(a, 0.0)) for a in "XYZ"]}}},
                        confidence=0.4, evidence=["뷰가 모자라 일부 축 길이 없음"])
    return Proposal(output={"shape": {"kind": "box", "params": {"size": [r3(ext[a]) for a in "XYZ"]}}},
                    confidence=0.9, evidence=["모든 뷰가 사각형 → 상자"])


# S14 치수 연결 ---------------------------------------------------------------------
def _param_for(shape: dict, view: str, along_u: bool) -> Optional[str]:
    ua, va, _ = g.VIEW_AXES[view]
    ax = ua if along_u else va
    if shape["kind"] == "box":
        return f"size[{IDX[ax]}]"
    if shape["kind"] == "cylinder":
        return "height" if ax == shape["params"]["axis"] else None
    return None


def dim_candidates(dims: List[dict], units: List[dict], shapes: Dict[str, dict],
                   kinds: Dict[str, Dict[str, str]]) -> List[Tuple]:
    """(비용, 치수 순서, 유닛 순서, dim_id, unit_key, param) 후보 목록."""
    out = []
    for d in dims:
        pts = d.get("defpoints") or []
        do = g.order_key(d["id"])
        if d["dimtype"] in ("diameter", "radius") and len(pts) >= 2:
            a, b = pts[0], pts[1]
            c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) if d["dimtype"] == "diameter" else b
            meas = d.get("geom_measurement") or 0.0
            r = meas / 2 if d["dimtype"] == "diameter" else meas
            for u in units:
                sh = shapes.get(u["unit_key"])
                if not sh or sh["kind"] != "cylinder":
                    continue
                for v, bb in u["view_bbox"].items():
                    if kinds.get(u["unit_key"], {}).get(v) != "circle":
                        continue
                    cx, cy, rr = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2, (bb[2] - bb[0]) / 2
                    if abs(c[0] - cx) <= 0.5 and abs(c[1] - cy) <= 0.5 and abs(r - rr) <= 0.5:
                        out.append((0, do, u.get("order", ()), d["id"], u["unit_key"], "radius"))
            continue
        if d["dimtype"] not in ("linear", "aligned") or len(pts) < 3:
            continue
        base, p1, p2 = pts[0], pts[1], pts[2]
        horiz = abs(abs(p2[0] - p1[0]) - (d.get("geom_measurement") or 0)) <= 0.5
        vert = abs(abs(p2[1] - p1[1]) - (d.get("geom_measurement") or 0)) <= 0.5
        for u in units:
            sh = shapes.get(u["unit_key"])
            if not sh:
                continue
            for v, bb in u["view_bbox"].items():
                if v not in g.VIEW_AXES:
                    continue
                for along_u, ok in ((True, horiz), (False, vert)):
                    if not ok:
                        continue
                    if along_u:
                        ends = sorted((p1[0], p2[0]))
                        side_ok = all(min(abs(p[1] - bb[1]), abs(p[1] - bb[3])) <= 0.5 for p in (p1, p2))
                        span_ok = abs(ends[0] - bb[0]) <= 0.5 and abs(ends[1] - bb[2]) <= 0.5
                        outside = not (bb[1] + 0.5 < base[1] < bb[3] - 0.5)
                    else:
                        ends = sorted((p1[1], p2[1]))
                        side_ok = all(min(abs(p[0] - bb[0]), abs(p[0] - bb[2])) <= 0.5 for p in (p1, p2))
                        span_ok = abs(ends[0] - bb[1]) <= 0.5 and abs(ends[1] - bb[3]) <= 0.5
                        outside = not (bb[0] + 0.5 < base[0] < bb[2] - 0.5)
                    if not (side_ok and span_ok):
                        continue
                    param = _param_for(sh, v, along_u)
                    if param:
                        out.append((0 if outside else 1, do, u.get("order", ()), d["id"], u["unit_key"], param))
    return out


def assign_dims(cands: List[Tuple]) -> List[dict]:
    """치수 하나는 유닛 하나의 변수 하나에. 비용(치수선이 유닛 밖) → 치수 순서 → 유닛 순서로 탐욕 배정."""
    used_d, used_up = set(), set()
    links = []
    for cost, do, uo, did, ukey, param in sorted(cands, key=lambda c: (c[0], c[1], c[2])):
        if did in used_d or (ukey, param) in used_up:
            continue
        used_d.add(did)
        used_up.add((ukey, param))
        links.append({"dim_id": did, "unit_key": ukey, "param": param})
    return links


def s14_dim_link(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ctx = inp.context
    key = ctx["unit_key"]
    links = ctx.get("all_links")
    if links is None:
        cands = dim_candidates(ctx["dimensions"], ctx["units"], ctx["shapes"], ctx.get("outline_kinds", {}))
        links = assign_dims(cands)
    mine = [l for l in links if l["unit_key"].split("@")[0] == key.split("@")[0]]
    mine.sort(key=lambda l: g.order_key(l["dim_id"]))
    return Proposal(output={"links": mine}, confidence=0.9, evidence=[f"치수 {len(mine)}개 연결"])


# S15 표준품 ------------------------------------------------------------------------
def s15_std_part(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    row = inp.context.get("bom_row") or {}
    maker, spec = (row.get("maker") or "").strip(), (row.get("spec") or "").strip()
    if maker and spec:
        return Proposal(output={"library_id": spec, "params": {}}, confidence=0.85,
                        evidence=[f"부품표 제조사 '{maker}'·규격 '{spec}' → 구매품"])
    return Proposal(output={"library_id": None, "params": {}}, confidence=0.85,
                    evidence=["부품표 제조사 또는 규격 없음 → 제작품"])


# S16 누락 치수 ---------------------------------------------------------------------
def shape_params(shape: dict) -> Dict[str, float]:
    p = shape["params"]
    if shape["kind"] == "box":
        return {f"size[{i}]": float(v) for i, v in enumerate(p["size"])}
    if shape["kind"] == "cylinder":
        return {"radius": float(p["radius"]), "height": float(p["height"])}
    return {}


def s16_missing_dim(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    shape = inp.context["shape"]
    covered = {l["param"] for l in inp.context.get("dim_links") or []}
    vals = [{"param": k, "value": r3(v), "method": "measured"}
            for k, v in shape_params(shape).items() if k not in covered]
    return Proposal(output={"values": vals}, confidence=0.9,
                    evidence=[f"치수 없는 변수 {len(vals)}개를 도면 길이 × 축척으로 실측"])


# S17 설비 좌표계 -------------------------------------------------------------------
AXIS_MAP = {"front": {"u": "X", "v": "Z"}, "top": {"u": "X", "v": "Y"}, "side_right": {"u": "Y", "v": "Z"}}


def s17_equipment_frame(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    """설비 원점 = 바닥(최저 Z)에 놓인 유닛 중 부피가 가장 큰 유닛(기준 프레임)의 바닥 최소 모서리."""
    views = {v["view_id"]: v for v in inp.context["views"]}
    units = inp.context["frame_outline"]["units"]
    scales = inp.context.get("view_scales") or {}
    base = g.view_origins({v: [] for v in views})
    tmp_origin = {v: (0.0, 0.0) for v in views}
    vols = []
    zmin = None
    for u in units:
        lo, hi, _ = unit_world(u["view_bbox"], tmp_origin, scales)
        if any(math.isnan(x) for x in lo + hi):
            continue
        vols.append(((hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]), lo[2], u))
        zmin = lo[2] if zmin is None else min(zmin, lo[2])
    floor = [x for x in vols if abs(x[1] - zmin) <= 0.5]
    if not floor:
        return None
    floor.sort(key=lambda x: -x[0])
    root = floor[0][2]
    second = floor[1][0] if len(floor) > 1 else 0.0
    origin = {}
    for v in views:
        bb = root["view_bbox"].get(v)
        if bb is None or v not in AXIS_MAP:
            continue
        origin[v] = (r3(bb[0]), r3(bb[1]))
    conf = 0.95 if floor[0][0] >= 1.5 * second else 0.7
    return Proposal(output={"origin_view": origin, "axis_map": {v: AXIS_MAP[v] for v in origin}},
                    confidence=conf, evidence=[f"기준 유닛 {root['unit_key']} (바닥 유닛 중 부피 최대, 다음 대비 "
                                               f"{floor[0][0] / max(second, 1e-9):.1f}배)"],
                    note=root["unit_key"])


# S18 유닛 배치 ---------------------------------------------------------------------
def s18_unit_placement(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ctx = inp.context
    frame = ctx["frame"]
    origin = {v: tuple(p) for v, p in frame["origin_view"].items()}
    scales = ctx.get("view_scales") or {}
    lo, hi, ok = unit_world(ctx["correspondence"], origin, scales)
    if any(math.isnan(x) for x in lo + hi):
        return None
    o = shape_origin(ctx["shape"], lo, hi)
    j = ctx.get("joint") or {}
    if j.get("type") == "prismatic" and j.get("axis") and j.get("home"):
        o = [o[i] - j["axis"][i] * j["home"] for i in range(3)]
    ev = [f"설비 좌표 원점 {[r3(x) for x in o]}"]
    if ctx.get("parent_correspondence") is not None:
        plo, phi, pok = unit_world(ctx["parent_correspondence"], origin, scales)
        po = shape_origin(ctx["parent_shape"], plo, phi)
        pj = ctx.get("parent_joint") or {}
        if pj.get("axis") and pj.get("home"):
            po = [po[i] - pj["axis"][i] * pj["home"] for i in range(3)]
        o = [o[i] - po[i] for i in range(3)]
        ok = ok and pok
        ev.append(f"부모 {ctx.get('parent_key')} 기준")
    return Proposal(output={"pos": [r3(x) for x in o], "rot": [0.0, 0.0, 0.0]},
                    confidence=0.95 if ok else 0.6, evidence=ev + ([] if ok else ["뷰 사이 구간 불일치"]))


# S19 부모-자식 ---------------------------------------------------------------------
def contact_class(a_lo, a_hi, b_lo, b_hi, tol: float = 0.5) -> Tuple[int, float]:
    """a(자식 후보)와 b(부모 후보)의 접촉 등급. 3 = b 윗면에 a가 얹힘, 2 = 면 접촉, 1.5 = 모서리 접촉,
    1 = 부피 겹침, 0 = 떨어짐. 두 번째 값은 접촉 면적(또는 겹침 부피)."""
    ov = [min(a_hi[i], b_hi[i]) - max(a_lo[i], b_lo[i]) for i in range(3)]
    if all(o > tol for o in ov):
        return 1, ov[0] * ov[1] * ov[2]
    touching = [i for i in range(3) if abs(ov[i]) <= tol]
    sep = [i for i in range(3) if ov[i] < -tol]
    if sep:
        return 0, 0.0
    if len(touching) == 1:
        i = touching[0]
        area = math.prod(ov[k] for k in range(3) if k != i)
        if i == 2 and abs(a_lo[2] - b_hi[2]) <= tol:
            return 3, area
        if i == 2 and abs(a_hi[2] - b_lo[2]) <= tol:
            return -1, area          # b가 a 위에 얹힘 → b는 a의 부모가 아님(반대 관계)
        return 2, area
    return (1.5, 0.0) if len(touching) == 2 else (0, 0.0)


def s19_parent_child(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ctx = inp.context
    me = ctx["unit_key"]
    my_id = me.split("@")[0]
    root = ctx["root"]
    if my_id == root:
        return Proposal(output={"parent": None}, confidence=0.95, evidence=["설비 기준 유닛"])
    boxes: Dict[str, Tuple[List[float], List[float]]] = {k: tuple(v) for k, v in ctx["units"].items()}
    asm: Dict[str, List[str]] = ctx.get("assemblies") or {}
    ids = sorted({k.split("@")[0] for k in boxes})
    desc = set(asm.get(my_id, [])) - {my_id}
    containing = [(len(m), r) for r, m in asm.items() if my_id in m and r != my_id]
    ev = []
    if containing:
        deepest = min(containing)[1]
        cands = [x for x in asm[deepest] if x != my_id and x not in desc]
        ev.append(f"조립도 {deepest} 소속")
    else:
        cands = [x for x in ids if x != my_id and x not in desc]
    # 다른 조립도 소속 유닛은 그 조립도에 없는 유닛의 부모가 될 수 없다
    for r, m in asm.items():
        if my_id not in m:
            cands = [x for x in cands if x not in m]
    a_lo, a_hi = boxes[me]
    asm_roots = {r for r, m in asm.items() if my_id in m and r != my_id}
    best = None
    for c in cands:
        for k, (lo, hi) in boxes.items():
            if k.split("@")[0] != c:
                continue
            cls, area = contact_class(a_lo, a_hi, lo, hi)
            if cls == -1:
                # 위에 얹힌 유닛은 부모가 아니다. 단, 내가 속한 조립도의 기준 유닛이면(매달린 축) 면 접촉으로 본다
                cls = 2 if c in asm_roots else 0
            if cls > 0 and (best is None or (cls, area) > best[:2]):
                best = (cls, area, c)
    if best:
        name = {3: "윗면 접촉", 2: "면 접촉", 1.5: "모서리 접촉", 1: "부피 겹침"}[best[0]]
        return Proposal(output={"parent": best[2]}, confidence=0.9 if best[0] >= 1.5 else 0.8,
                        evidence=ev + [f"{best[2]}와 {name}"])
    if containing:
        p = min(containing)[1]
        return Proposal(output={"parent": p}, confidence=0.85, evidence=ev + ["접촉 없음 → 조립도 기준 유닛"])
    p = root if root in cands else None
    return Proposal(output={"parent": p}, confidence=0.8 if p else 0.3,
                    evidence=ev + [f"접촉 없음 → 설비 기준 유닛 {p}"])


# S21 행정 ---------------------------------------------------------------------------
STROKE_RX = re.compile(r"([XYZ])?\s*STROKE\s*[:=]?\s*(-?\d+(?:\.\d+)?)", re.I)
ROT_RX = re.compile(r"ROT(?:ATION)?\.?\s*(-?\d+(?:\.\d+)?)\s*[~\-to]+\s*(-?\d+(?:\.\d+)?)\s*(?:DEG|°)?", re.I)


def s21_stroke(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    for t in inp.context.get("notes") or []:
        m = ROT_RX.search(t)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            return Proposal(output={"range": [min(a, b), max(a, b)], "home": 0.0 if min(a, b) <= 0 <= max(a, b)
                                    else min(a, b)}, confidence=0.9, evidence=[f"주기 '{t}'"])
        m = STROKE_RX.search(t)
        if m:
            s = float(m.group(2))
            if inp.context.get("hanging"):
                return Proposal(output={"range": [-s, 0.0], "home": 0.0}, confidence=0.85,
                                evidence=[f"주기 '{t}', 부모 아래로 매달린 수직 축 → 위가 원위치, 아래(−)로 행정"])
            return Proposal(output={"range": [0.0, s], "home": 0.0}, confidence=0.85,
                            evidence=[f"주기 '{t}' (원위치 0에서 + 방향으로 가정)"])
    return None
