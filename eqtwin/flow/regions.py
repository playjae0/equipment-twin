"""S1 영역 분할(문서 08 8장): 코드 제안 → LLM 라벨 → 사람 수정 → 자동 확정 조건.

regions.json:
{"sheet": .., "regions": [{"id","box"(도면 좌표),"kind","view","source","rule_kind","rule_view","llm_kind","llm_view"}],
 "view_links": [{"a","b","shared_axis"}], "confirmed": bool, "confirmed_by": "auto"|"human"|null,
 "auto": {"ok": bool, "reasons": [..]}}

LLM 라벨 어휘: kind = view | title_block | table | note | frame | other, view = front | top | side_right.
LLM은 상자 좌표를 쓰지 않는다. 상자는 코드 제안 또는 사람이 그린 것.
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Tuple

from .index import Index, _overlap
from .look import item_table

LABEL_KINDS = ("view", "title_block", "table", "note", "frame", "other")
VIEW_NAMES = ("front", "top", "side_right")

S1_SYSTEM = """너는 기계 도면 판독 보조다. 그림에 빨간 상자와 번호(R1, R2 ..)로 표시한 영역마다 종류와 뷰 이름을 붙인다.
좌표·치수 숫자는 쓰지 않는다. 번호로만 답한다.

종류(kind): view(투상도) | title_block(표제란) | table(부품표·표) | note(주석 글) | frame(도곽 전체) | other
뷰 이름(view, kind가 view일 때만): front(정면도) | top(평면도) | side_right(우측면도)
3각법: 평면도는 정면도 위, 우측면도는 정면도 오른쪽에 놓인다. 정면도는 보통 왼쪽 아래.

답은 JSON 하나만:
{"regions": [{"id": "R1", "kind": "frame"}, {"id": "R2", "kind": "view", "view": "top"}], "note": "한 줄 근거"}"""


def view_links(idx: Index) -> List[dict]:
    """3각법 정렬(같은 폭·같은 높이 구간 공유)로 뷰 짝."""
    out = []
    vs = [r for r in idx.regions if r.kind == "view"]
    for i, a in enumerate(vs):
        for b in vs[i + 1:]:
            if _overlap(a.box[0], a.box[2], b.box[0], b.box[2]) >= 0.9 and \
                    min(abs(a.box[1] - b.box[3]), abs(b.box[1] - a.box[3])) >= 0:
                if a.box[1] >= b.box[3] or b.box[1] >= a.box[3]:
                    out.append({"a": a.id, "b": b.id, "shared_axis": "X"})
                    continue
            if _overlap(a.box[1], a.box[3], b.box[1], b.box[3]) >= 0.9 and (a.box[0] >= b.box[2] or b.box[0] >= a.box[2]):
                out.append({"a": a.id, "b": b.id, "shared_axis": "Z"})
    return out


def propose(idx: Index) -> dict:
    regs = []
    for r in idx.regions:
        regs.append({"id": r.id, "box": [round(v, 3) for v in r.box], "kind": r.kind, "view": r.view,
                     "source": r.source, "rule_kind": r.kind, "rule_view": r.view, "n_entities": len(r.entity_ids)})
    return {"sheet": idx.sheet, "regions": regs, "view_links": view_links(idx), "confirmed": False,
            "confirmed_by": None, "auto": {"ok": False, "reasons": ["확인 전"]}}


def label_prompt(idx: Index) -> str:
    lines = ["영역 목록(코드가 엔티티 묶음으로 나눔). 그림의 빨간 번호와 같다."]
    for r in idx.regions:
        w = (r.box[2] - r.box[0]) * idx.scale
        h = (r.box[3] - r.box[1]) * idx.scale
        nc = sum(1 for c in idx.circles if c.region == r.id)
        nd = sum(1 for d in idx.dims if d.region == r.id)
        hid = len((idx.lines.get(r.id) or {}).get("hidden", []))
        lines.append(f"- {r.id}: 크기 {w:.4g}×{h:.4g}, 엔티티 {len(r.entity_ids)}, 원 {nc}, 숨은선 {hid}, 치수 {nd}")
    rel = _relations(idx)
    if rel:
        lines.append("배치: " + "; ".join(rel))
    lines.append("각 영역의 kind와 (view이면) view를 답하라.")
    return "\n".join(lines)


def _relations(idx: Index) -> List[str]:
    out = []
    vs = [r for r in idx.regions if r.kind != "frame"]
    for i, a in enumerate(vs):
        for b in vs[i + 1:]:
            if _overlap(a.box[0], a.box[2], b.box[0], b.box[2]) >= 0.6:
                if a.box[1] >= b.box[3]:
                    out.append(f"{a.id}는 {b.id} 위")
                elif b.box[1] >= a.box[3]:
                    out.append(f"{b.id}는 {a.id} 위")
            if _overlap(a.box[1], a.box[3], b.box[1], b.box[3]) >= 0.6:
                if a.box[0] >= b.box[2]:
                    out.append(f"{a.id}는 {b.id} 오른쪽")
                elif b.box[0] >= a.box[2]:
                    out.append(f"{b.id}는 {a.id} 오른쪽")
    return out


def parse_labels(ans: dict, doc: dict) -> Tuple[Dict[str, Tuple[str, Optional[str]]], List[str]]:
    errs: List[str] = []
    ids = {r["id"] for r in doc["regions"]}
    got: Dict[str, Tuple[str, Optional[str]]] = {}
    rows = ans.get("regions") if isinstance(ans, dict) else None
    if not isinstance(rows, list):
        return {}, ["regions 목록 없음"]
    for row in rows:
        if not isinstance(row, dict) or row.get("id") not in ids:
            errs.append(f"모르는 영역 {row.get('id') if isinstance(row, dict) else row}")
            continue
        k = row.get("kind")
        if k not in LABEL_KINDS:
            errs.append(f"{row['id']}.kind '{k}'는 {'/'.join(LABEL_KINDS)} 중 하나")
            continue
        v = row.get("view") if k == "view" else None
        if k == "view" and v not in VIEW_NAMES:
            errs.append(f"{row['id']}.view '{v}'는 {'/'.join(VIEW_NAMES)} 중 하나")
            continue
        got[row["id"]] = (k, v)
    missing = ids - set(got)
    if missing and not errs:
        errs.append("빠진 영역: " + ", ".join(sorted(missing)))
    return got, errs


def _coarse(kind: str) -> str:
    """코드 영역 종류(view|frame|other)와 비교하려고 LLM 종류를 줄임."""
    return kind if kind in ("view", "frame") else "other"


def apply_labels(doc: dict, labels: Dict[str, Tuple[str, Optional[str]]]) -> dict:
    for r in doc["regions"]:
        if r["id"] not in labels:
            continue
        k, v = labels[r["id"]]
        r["llm_kind"], r["llm_view"] = k, v
        if (_coarse(k), v) != (r["rule_kind"], r["rule_view"]):
            r["kind"], r["view"], r["source"] = _coarse(k), v, "llm"
    return doc


def auto_check(doc: dict, idx: Index) -> dict:
    """문서 08 8장 5단계: 형상 엔티티가 모두 영역 안, 뷰 영역 ≥ 1, 규칙 라벨 = LLM 라벨, 뷰 이름 겹침 없음."""
    reasons = []
    if any(w.startswith("OUTSIDE_REGIONS") for w in idx.warnings):
        reasons.append("영역 밖 엔티티가 있음")
    views = [r for r in doc["regions"] if r["kind"] == "view"]
    if not views:
        reasons.append("뷰 영역 없음")
    names = [r["view"] for r in views if r["view"]]
    if len(names) != len(set(names)):
        reasons.append("같은 뷰 이름이 둘 이상")
    if any(not r["view"] for r in views):
        reasons.append("뷰 이름 없는 뷰 영역")
    for r in doc["regions"]:
        if "llm_kind" not in r:
            reasons.append(f"{r['id']} LLM 라벨 없음")
        elif (_coarse(r["llm_kind"]), r["llm_view"]) != (r["rule_kind"], r["rule_view"]):
            reasons.append(f"{r['id']} 규칙({r['rule_kind']}/{r['rule_view']})과 LLM({r['llm_kind']}/{r['llm_view']}) 라벨 다름")
    return {"ok": not reasons, "reasons": reasons}


def given_regions(doc: dict) -> List[dict]:
    """regions.json → build_index(regions=...) 입력."""
    return [{"box": r["box"], "kind": r["kind"], "view": r.get("view"), "source": r.get("source", "human")}
            for r in doc["regions"]]


def changed_from_rule(doc: dict) -> bool:
    return any(r.get("source") in ("llm", "human") for r in doc["regions"])


def dumps(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=1)


__all__ = ["S1_SYSTEM", "propose", "label_prompt", "parse_labels", "apply_labels", "auto_check", "given_regions",
           "view_links", "item_table", "LABEL_KINDS", "VIEW_NAMES"]
