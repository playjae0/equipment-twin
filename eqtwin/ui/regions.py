"""상자 지정 → 자리 답 (R12, region-1).

작업대에서 사람이 도면 위에 그린 사각형(도면 좌표 x0,y0,x1,y1)을 판단 자리 출력 계약 모양으로 바꾼다.
여기서는 모양만 만들고, 저장 전 검사는 기존 사람 답 경로(runner.check)가 한다.

| 자리 | 상자 하나의 뜻 | 바뀌는 것 |
|---|---|---|
| S02 뷰 구분 | 뷰 1개의 범위 | 겹치는(IoU 0.5 이상) 뷰가 있으면 그 bbox·종류, 없으면 새 뷰(이름 = 종류, 규칙과 같음) |
| S07 유닛 경계 | 유닛 1개의 한 뷰 범위 | 그 유닛·뷰의 bbox, 그 뷰 엔티티를 상자 맞춤(묶음 단위, 가장 잘 맞는 상자)으로 다시 나눔 |
| S26 처리 가능성 | 남길 범위 | verdict needs_region, regions = [상자] |
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from ..ir.drawing_ir import DrawingIR
from ..pipeline.prep import _area, _center, _contains, _in, iou

BOX_SITES = ("S02", "S07", "S26")
VIEW_KINDS = ["front", "top", "side_left", "side_right", "rear", "bottom", "detail", "section", "iso", "unknown"]


class RegionError(ValueError):
    pass


def norm_box(box: Sequence[float]) -> Tuple[float, float, float, float]:
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        raise RegionError("상자는 숫자 4개(x0,y0,x1,y1)여야 합니다")
    x0, x1 = min(x0, x1), max(x0, x1)
    y0, y1 = min(y0, y1), max(y0, y1)
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        raise RegionError("상자 크기가 0입니다(끌어서 그리세요)")
    return (round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3))


def _tol(box: Sequence[float], frac: float = 0.01) -> float:
    return frac * max(box[2] - box[0], box[3] - box[1])


CENTER_RE = re.compile(r"CENTER|^CL$|^C-L|중심", re.I)
FIT_TOL = 0.15   # 묶음 bbox가 상자를 이만큼(상자 긴 변 비율) 넘어도 안으로 본다(중심선은 외곽보다 조금 김)


def view_of(views: List[dict], box: Sequence[float]) -> Optional[str]:
    """상자 중심을 품는 뷰 중 가장 작은 것의 id."""
    c = _center(box)
    cands = [(_area(v["bbox"]), v["view_id"]) for v in views if v.get("bbox") and _in(c, v["bbox"], 1e-6)]
    return min(cands)[1] if cands else None


def _is_center(e) -> bool:
    return bool(CENTER_RE.search(e.layer or "") or CENTER_RE.search(e.linetype or ""))


def entity_groups(ir: DrawingIR, within: Optional[Sequence[float]] = None) -> Dict[str, Tuple[List[str], Tuple[float, float, float, float]]]:
    """엔티티를 블록 삽입(가장 안쪽) 단위로 묶는다(블록 밖 엔티티는 혼자). 값 = (엔티티 id 목록, 묶음 외곽 bbox).
    외곽 bbox는 중심선(층·선 종류 이름에 CENTER 등)을 뺀 엔티티로 잰다(중심선은 외곽보다 길게 그림)."""
    groups: Dict[str, Tuple[List[str], List[Optional[list]]]] = {}
    for e in ir.entities:
        if e.bbox is None:
            continue
        if within is not None and not _in(_center(e.bbox), within, _tol(within)):
            continue
        gk = e.id.rsplit("/", 1)[0] if "/" in e.id else e.id   # id = <삽입 id>/<엔티티 handle>: 같은 삽입끼리
        ids, bbs = groups.setdefault(gk, ([], [None, None]))
        ids.append(e.id)
        slot = 1 if _is_center(e) else 0
        bb = bbs[slot]
        bbs[slot] = list(e.bbox) if bb is None else [min(bb[0], e.bbox[0]), min(bb[1], e.bbox[1]),
                                                      max(bb[2], e.bbox[2]), max(bb[3], e.bbox[3])]
    return {k: (ids, tuple(bbs[0] or bbs[1])) for k, (ids, bbs) in groups.items()}


def fit(gb: Sequence[float], box: Sequence[float]) -> float:
    """묶음이 상자 외곽과 얼마나 맞는지(0~1). 면이 있으면 IoU, 선(폭이나 높이 ≈ 0)이면 상자 변 위에 놓인 길이 비율."""
    t = _tol(box)
    w, h = gb[2] - gb[0], gb[3] - gb[1]
    z = 1e-6 * max(w, h, 1.0)
    if w > z and h > z:
        return iou(gb, box)
    bw, bh = box[2] - box[0], box[3] - box[1]
    if h <= z:   # 가로선
        on = min(abs(gb[1] - box[1]), abs(gb[1] - box[3])) <= t
        return 0.999 * max(0.0, min(gb[2], box[2]) - max(gb[0], box[0])) / bw if on else 0.0
    if w <= z:   # 세로선
        on = min(abs(gb[0] - box[0]), abs(gb[0] - box[2])) <= t
        return 0.999 * max(0.0, min(gb[3], box[3]) - max(gb[1], box[1])) / bh if on else 0.0
    return 0.0


def assign_entities(ir: DrawingIR, boxes: Dict[str, Sequence[float]], within: Optional[Sequence[float]] = None
                    ) -> Tuple[Dict[str, List[str]], List[List[str]]]:
    """블록 묶음마다 자기 bbox를 품는 상자 중 외곽이 가장 잘 맞는(fit 최대) 상자에 넣는다.
    외곽과 맞는 상자가 없으면(안쪽 선·중심선) 품는 상자 중 가장 작은 것.

    - 상자 외곽과 맞는 블록 묶음이 있으면(유닛이 블록으로 그려짐) 블록 밖 낱 엔티티(중심선·지시선 등)는 넣지 않는다.
    - 똑같이 맞는 상자가 여럿이면(투영이 겹치는 유닛, 겹쳐 그린 변) 그린 순서대로 하나씩 나눠 주고, 그 상자 키들을 두 번째 값으로 돌려준다
      (화면이 "상자만으로 정할 수 없음"을 알림)."""
    out: Dict[str, List[str]] = {k: [] for k in boxes}
    ties: List[List[str]] = []
    keys = list(boxes)
    groups = entity_groups(ir, within)
    blocky = {k for k, (ids, _) in groups.items() if "/" in ids[0]}
    tie_sets: Dict[Tuple[str, ...], List[str]] = {}
    for gk, (ids, gb) in sorted(groups.items()):
        cands = sorted((-round(fit(gb, boxes[k]), 3), 0.0 if fit(gb, boxes[k]) > 0 else round(_area(boxes[k]), 3), i, k) for i, k in enumerate(keys)
                       if _in(_center(gb), boxes[k], _tol(boxes[k])) and _contains(boxes[k], gb, _tol(boxes[k], FIT_TOL)))
        if not cands:
            continue
        if gk not in blocky and any(fit(groups[o][1], boxes[cands[0][3]]) >= 0.9 for o in blocky):
            continue        # 이 상자의 유닛이 블록으로 그려져 있으면 낱 엔티티(중심선·지시선)는 넣지 않음
        same = tuple(c[3] for c in cands if c[:2] == cands[0][:2])
        if len(same) > 1:
            tie_sets.setdefault(same, []).append(gk)
            continue
        out[same[0]].extend(ids)
    for same, gks in tie_sets.items():
        by_geom: Dict[tuple, List[str]] = {}       # 같은 모양(겹쳐 그린 변·같은 투영)끼리 모아
        for gk in gks:
            by_geom.setdefault(tuple(round(v, 3) for v in groups[gk][1]), []).append(gk)
        for dup in by_geom.values():               # 그린 순서대로 하나씩 나눈다. 화면이 확인을 요청
            for i, gk in enumerate(dup):
                out[same[i % len(same)]].extend(groups[gk][0])
        ties.append(list(same))
    return out, ties


def _view_id(kind: str, used: set) -> str:
    """규칙(S02)과 같은 이름: 종류 이름, 겹치면 종류_1, 종류_2 … (S03·S04 규칙이 front/top 이름을 쓴다)."""
    if kind not in used:
        return kind
    n = 1
    while f"{kind}_{n}" in used:
        n += 1
    return f"{kind}_{n}"


def apply_s02(cur: Optional[dict], box: Sequence[float], kind: str = "front", label: Optional[str] = None) -> dict:
    box = norm_box(box)
    if kind not in VIEW_KINDS:
        raise RegionError(f"뷰 종류는 {', '.join(VIEW_KINDS)} 중 하나")
    views = [dict(v) for v in ((cur or {}).get("views") or [])]
    best = max(views, key=lambda v: iou(v["bbox"], box), default=None)
    if best is not None and iou(best["bbox"], box) >= 0.5:
        if best["kind"] != kind:
            best["view_id"] = _view_id(kind, {v["view_id"] for v in views if v is not best})
        best.update(bbox=list(box), kind=kind)
        if label:
            best["label"] = label
    else:
        views.append({"view_id": _view_id(kind, {v["view_id"] for v in views}), "bbox": list(box), "kind": kind,
                      "label": label})
    return {"views": views}


def apply_s07(cur: Optional[dict], ir: DrawingIR, views: List[dict], box: Sequence[float],
              unit_key: Optional[str] = None, view_id: Optional[str] = None) -> dict:
    """유닛 1개의 한 뷰 범위를 상자로 정하고, 그 뷰의 엔티티를 다시 나눈다. unit_key 없으면 새 유닛(N01…)."""
    box = norm_box(box)
    view_id = view_id or view_of(views, box)
    if view_id is None:
        raise RegionError("상자가 어느 뷰에도 들지 않습니다. 먼저 S02 뷰 범위를 정하세요")
    vbox = next((v["bbox"] for v in views if v["view_id"] == view_id), None)
    units = [{"unit_key": u["unit_key"], "view_entities": dict(u.get("view_entities") or {}),
              "view_bbox": dict(u.get("view_bbox") or {})} for u in ((cur or {}).get("units") or [])]
    keys = {u["unit_key"] for u in units}
    if not unit_key:
        n = 1
        while f"N{n:02d}" in keys:
            n += 1
        unit_key = f"N{n:02d}"
    u = next((x for x in units if x["unit_key"] == unit_key), None)
    if u is None:
        u = {"unit_key": unit_key, "view_entities": {}, "view_bbox": {}}
        units.append(u)
    u["view_bbox"][view_id] = list(box)
    boxes = {x["unit_key"]: x["view_bbox"][view_id] for x in units if view_id in x["view_bbox"]}
    got, ties = assign_entities(ir, boxes, within=vbox)
    for x in units:
        if view_id in x["view_bbox"]:
            x["view_entities"][view_id] = got.get(x["unit_key"], [])
    taken = {e for x in units for lst in x["view_entities"].values() for e in lst}
    un = [a for a in ((cur or {}).get("unassigned") or []) if a.get("entity_id") not in taken]
    return {"units": units, "unassigned": un, "_ties": ties}


def apply_s26(cur: Optional[dict], box: Sequence[float]) -> dict:
    box = norm_box(box)
    reasons = list((cur or {}).get("reasons") or [])
    note = "사람이 범위를 지정함"
    if note not in reasons:
        reasons.append(note)
    return {"verdict": "needs_region", "reasons": reasons, "regions": [list(box)]}
