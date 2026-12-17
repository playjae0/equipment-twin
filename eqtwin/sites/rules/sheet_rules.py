"""시트 범위 규칙 resolver: S01~S07, S09, S10, S12 (rules-1.0).

각 함수는 (SiteDef, SiteInput) → Proposal | None. 입력 키는 자리 정의의 requires와
docs/handoff/02_판단자리_추가법.md의 "규칙 입력" 표를 따른다. 근거(evidence)는 사람이 읽는 짧은 문장.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from typing import Dict, List, Optional

from ..base import Proposal, SiteDef, SiteInput
from . import geom2d as g

RULES_VERSION = "rules-1.0"


def r3(x: float) -> float:
    return round(float(x), 3) + 0.0


def _bb(b) -> List[float]:
    return [r3(v) for v in b]


# S01 도면 종류 --------------------------------------------------------------------
GA_WORDS = re.compile(r"\bGA\b|GENERAL\s+ARRANGEMENT|LAYOUT\s+DWG|외형도|전체\s*조립도|배치도", re.I)
ASSY_WORDS = re.compile(r"\bASSY\b|ASSEMBLY|조립도", re.I)
PART_WORDS = re.compile(r"\bPART\b|\bDETAIL\b|부품도|상세도", re.I)


def s01_sheet_type(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    texts = [t for t in inp.context["title_texts"] if t]
    summ = inp.context["ir_summary"]
    for t in texts:
        if GA_WORDS.search(t):
            return Proposal(output={"sheet_type": "ga"}, confidence=0.95, evidence=[f"제목 '{t}'"])
    for t in texts:
        if ASSY_WORDS.search(t):
            return Proposal(output={"sheet_type": "assembly"}, confidence=0.95, evidence=[f"제목 '{t}'"])
        if PART_WORDS.search(t):
            return Proposal(output={"sheet_type": "part"}, confidence=0.85, evidence=[f"제목 '{t}'"])
    if summ.get("n_views", 0) >= 3 and summ.get("n_dims", 0) > 0:
        return Proposal(output={"sheet_type": "ga"}, confidence=0.7, evidence=["제목 단서 없음, 뷰 3개·치수 있음"])
    return Proposal(output={"sheet_type": "assembly"}, confidence=0.6, evidence=["제목 단서 없음"])


# S02 뷰 분리 ----------------------------------------------------------------------
VIEW_LABELS = [
    ("front", re.compile(r"FRONT|정면")),
    ("top", re.compile(r"\bTOP\b|PLAN|평면")),
    ("side_right", re.compile(r"RIGHT|우측")),
    ("side_left", re.compile(r"LEFT|좌측")),
    ("section", re.compile(r"SECTION|단면")),
    ("detail", re.compile(r"DETAIL|상세")),
]


def _label_kind(text: str) -> Optional[str]:
    t = text.upper()
    for kind, rx in VIEW_LABELS:
        if rx.search(t):
            return kind
    return None


def _merge_strays(clusters: List[dict], kinds: List[str], tol: float = 1.0):
    """정면도와 같은 높이 띠에서 정면도 오른쪽에 떨어진 묶음은 우측면도에, 같은 폭 띠에서 위쪽에
    떨어진 묶음은 평면도에 합친다(측면에서 튀어나온 부품이 뷰 간격보다 멀리 그려진 경우)."""
    idx = {k: i for i, k in enumerate(kinds) if k in ("front", "top", "side_right")}
    if "front" not in idx:
        return clusters, kinds, 0
    f = clusters[idx["front"]]["bbox"]
    out = [dict(c) for c in clusters]
    keep = [True] * len(out)
    merged = 0
    for i, (c, k) in enumerate(zip(clusters, kinds)):
        if k != "unknown":
            continue
        b = c["bbox"]
        tgt = None
        if "side_right" in idx and b[1] >= f[1] - tol and b[3] <= f[3] + tol and b[0] > f[2]:
            tgt = idx["side_right"]
        elif "top" in idx and b[0] >= f[0] - tol and b[2] <= f[2] + tol and b[1] > f[3]:
            tgt = idx["top"]
        if tgt is None:
            continue
        t = out[tgt]["bbox"]
        out[tgt]["bbox"] = [min(t[0], b[0]), min(t[1], b[1]), max(t[2], b[2]), max(t[3], b[3])]
        keep[i] = False
        merged += 1
    return [c for c, k in zip(out, keep) if k], [k for k, kk in zip(kinds, keep) if kk], merged


def s02_view_split(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    ir = inp.context["ir"]
    clusters = inp.context["entity_clusters"]
    if not clusters:
        return None
    boxes = [tuple(c["bbox"]) for c in clusters]
    kinds = g.classify_layout(boxes)
    ev = [f"묶음 {len(clusters)}개, 3각법 배치 {kinds}"]
    clusters, kinds, merged = _merge_strays(clusters, kinds)
    if merged:
        ev.append(f"떨어진 작은 묶음 {merged}개를 같은 띠의 측면도·평면도에 합침")
    labels: List[Optional[str]] = []
    for c in clusters:
        b = c["bbox"]
        best = None
        for t in ir.texts:
            x, y = t.insert
            if b[0] - 50 <= x <= b[2] + 50 and b[1] - 600 <= y < b[1] and _label_kind(t.text):
                d = b[1] - y
                if best is None or d < best[0]:
                    best = (d, t.text)
        labels.append(best[1] if best else None)
    views = []
    used = Counter()
    for c, k, lab in zip(clusters, kinds, labels):
        lk = _label_kind(lab) if lab else None
        if lk and k == "unknown":
            k = lk
        vid = k if used[k] == 0 else f"{k}_{used[k]}"
        used[k] += 1
        views.append({"view_id": vid, "bbox": _bb(c["bbox"]), "kind": k, "label": lab})
    consistent = all(
        (not v["label"]) or _label_kind(v["label"]) == v["kind"] for v in views)
    n_known = sum(1 for v in views if v["kind"] != "unknown")
    conf = 0.95 if (consistent and n_known == len(views)) else (0.7 if n_known else 0.4)
    if not consistent:
        ev.append("뷰 이름과 배치가 다름")
    return Proposal(output={"views": views}, confidence=conf, evidence=ev)


# S03 뷰 대응 ----------------------------------------------------------------------
def _shapes_from_groups(view_groups: Dict[str, List[dict]]) -> Dict[str, List[g.Shape2D]]:
    out = {}
    for v, lst in view_groups.items():
        out[v] = [g.Shape2D(gid=x["gid"], view=v, kind=x["kind"], bbox=tuple(x["bbox"]),
                            entities=list(x.get("entities", [])), order=tuple(x["order"]))
                  for x in lst]
    return out


def s03_view_correspondence(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    shapes = _shapes_from_groups(inp.context["view_groups"])
    units = g.match_views(shapes)
    pairs = []
    complete = 0
    nviews = len([v for v in shapes if shapes[v]])
    for u in units:
        if len(u) == nviews:
            complete += 1
        f = u.get("front")
        if f is None:
            continue
        for vb in ("top", "side_right"):
            if vb in u:
                pairs.append({"view_a": "front", "group_a": f.gid, "view_b": vb, "group_b": u[vb].gid})
    conf = 0.95 if units and complete == len(units) else 0.6
    return Proposal(output={"pairs": pairs}, confidence=conf,
                    evidence=[f"유닛 후보 {len(units)}개 중 모든 뷰에 대응 {complete}개"])


# S04 축척·단위 --------------------------------------------------------------------
INSUNITS = {1: "inch", 4: "mm", 5: "mm", 6: "mm"}   # 5 cm, 6 m은 축척으로 환산
INSUNIT_MM = {1: 25.4, 4: 1.0, 5: 10.0, 6: 1000.0}


def s04_scale_unit(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    views = inp.context["views"]
    dims = inp.context["dimensions"]
    ins = inp.context.get("insunits")
    base = INSUNIT_MM.get(ins, 1.0)
    unit = "inch" if ins == 1 else "mm"
    scales, ev = {}, []
    all_r = []
    per_view: Dict[str, List[float]] = {}
    for d in dims:
        if not d.get("measurement") or not d.get("geom_measurement"):
            continue
        r = d["measurement"] / d["geom_measurement"]
        pts = d.get("defpoints") or []
        for v in views:
            b = v["bbox"]
            if pts and all(g.inside((p[0], p[1], p[0], p[1]), b, tol=1.0) for p in pts[1:3] or pts):
                per_view.setdefault(v["view_id"], []).append(r)
                break
        all_r.append(r)
    sheet_r = statistics.median(all_r) if all_r else None
    spread = 0.0
    for v in views:
        rs = per_view.get(v["view_id"]) or ([sheet_r] if sheet_r else [])
        k = statistics.median(rs) if rs else 1.0
        if rs:
            spread = max(spread, max(abs(x - k) for x in rs) / max(k, 1e-9))
        scales[v["view_id"]] = r3(k * base) if unit == "mm" else r3(k)
    if all_r:
        conf = 0.99 if spread < 1e-3 else 0.7
        ev.append(f"치수 {len(all_r)}개의 표시값/도면 길이 중앙값 {sheet_r:.4f}")
    else:
        conf = 0.9 if ins in INSUNITS else 0.6
        ev.append(f"치수 없음, INSUNITS={ins} 기준 1:1")
    return Proposal(output={"unit": unit, "view_scales": scales}, confidence=conf, evidence=ev)


# S05 선 역할 ----------------------------------------------------------------------
LAYER_WORDS = [
    ("center", re.compile(r"^CL$|CENT|중심")),
    ("hidden", re.compile(r"HID|숨은|파선")),
    ("dimension", re.compile(r"DIM|치수")),
    ("text", re.compile(r"TXT|TEXT|NOTE|문자|주기")),
    ("border", re.compile(r"FRAME|BORDER|TITLE|도곽|표제")),
    ("other", re.compile(r"BAL|풍선")),
    ("visible", re.compile(r"^0$|VIS|OUT|외형")),
]


def _name_role(name: str) -> Optional[str]:
    n = name.upper()
    for role, rx in LAYER_WORDS:
        if rx.search(n):
            return role
    return None


def s05_line_roles(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    stats = inp.context["layer_stats"]
    roles: Dict[str, str] = {}
    ev: List[str] = []
    agree = 0
    geo_layers = []
    for name, st in stats.items():
        if st["total"] == 0:
            continue
        by_stat = None
        if st["dims"] > 0 and st["dims"] >= st["geom"]:
            by_stat = "dimension"
        elif st["leaders"] > 0:
            by_stat = "other"
        elif st["center_lt"]:
            by_stat = "center"
        elif st["hidden_lt"]:
            by_stat = "hidden"
        elif st["texts"] > 0 and st["geom"] == 0:
            by_stat = "text"
        elif st["geom"] > 0 and st["in_tables"] >= 0.8 * st["geom"]:
            by_stat = "border"
        by_name = _name_role(name)
        if by_stat is None:
            geo_layers.append(name)
            roles[name] = by_name or "visible"
            agree += 1 if by_name in (None, "visible") else 0
            continue
        roles[name] = by_stat
        if by_name in (None, by_stat):
            agree += 1
        else:
            ev.append(f"{name}: 내용={by_stat}, 이름={by_name} → 내용 기준")
    n = len(roles)
    ev.insert(0, f"레이어 {n}개 중 내용·이름 일치 {agree}개")
    conf = 0.95 if agree == n else max(0.5, 0.95 - 0.1 * (n - agree))
    if list(roles.values()).count("visible") == 0:
        conf = min(conf, 0.6)
        ev.append("외형선 레이어 없음")
    return Proposal(output={"layer_roles": dict(sorted(roles.items()))}, confidence=conf, evidence=ev)


# S06 표제란 -----------------------------------------------------------------------
TITLE_KEYS = [
    ("drawing_no", re.compile(r"DWG\.?\s*NO|DRAWING\s*NO|도면\s*번호|도번")),
    ("title", re.compile(r"^TITLE$|도\s*명|도면\s*명")),
    ("equipment_name", re.compile(r"EQUIP|설비|장비\s*명")),
    ("revision", re.compile(r"^REV|개정")),
    ("scale", re.compile(r"SCALE|축척")),
    ("date", re.compile(r"DATE|일자|날짜")),
]


def s06_title_block(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    out: Dict[str, Optional[str]] = {k: None for k, _ in TITLE_KEYS}
    for row in inp.context["title_texts"]:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        key = (row[0] or "").strip().upper()
        for field, rx in TITLE_KEYS:
            if out[field] is None and rx.search(key):
                out[field] = (row[1] or "").strip() or None
                break
    found = sum(1 for v in out.values() if v)
    if not found:
        return None
    conf = 0.95 if out["drawing_no"] and found >= 3 else 0.6
    return Proposal(output=out, confidence=conf, evidence=[f"표제란 항목 {found}/6"])


# S07 유닛 경계 --------------------------------------------------------------------
def s07_unit_boundary(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    """뷰별 형상(view_groups)을 뷰 대응(pairs, 없으면 직접 계산)으로 묶어 유닛 후보를 만든다.
    유닛 키는 임시(G01…). 풍선·반복 판단 뒤 통로가 최종 키로 바꾼다."""
    groups = inp.context.get("view_groups")
    if groups is None:
        return None
    shapes = _shapes_from_groups(groups)
    by_gid = {s.gid: s for lst in shapes.values() for s in lst}
    pairs = inp.context.get("pairs")
    if pairs:
        units: List[Dict[str, g.Shape2D]] = []
        idx: Dict[str, int] = {}
        for p in pairs:
            a, b = p["group_a"], p["group_b"]
            if a not in by_gid or b not in by_gid:
                continue
            if a not in idx:
                idx[a] = len(units)
                units.append({p["view_a"]: by_gid[a]})
            units[idx[a]][p["view_b"]] = by_gid[b]
            idx[b] = idx[a]
        for s in by_gid.values():
            if s.gid not in idx:
                units.append({s.view: s})
    else:
        units = g.match_views(shapes)
    nviews = len([v for v in shapes if shapes[v]])
    out_units = []
    partial = 0
    for i, u in enumerate(units, start=1):
        if len(u) < nviews:
            partial += 1
        out_units.append({
            "unit_key": f"G{i:02d}",
            "view_entities": {v: list(s.all_entities) for v, s in u.items()},
            "view_bbox": {v: _bb(s.bbox) for v, s in u.items()},
        })
    unassigned = [{"entity_id": e, "reason": "형상으로 묶이지 않음"} for e in inp.context.get("leftover", [])]
    conf = 0.95 if partial == 0 and not unassigned else (0.8 if partial <= 1 else 0.5)
    ev = [f"유닛 후보 {len(out_units)}개, 일부 뷰만 있는 후보 {partial}개, 미할당 엔티티 {len(unassigned)}개"]
    return Proposal(output={"units": out_units, "unassigned": unassigned}, confidence=conf, evidence=ev)


# S09 부품표 -----------------------------------------------------------------------
BOM_COLS = [
    ("item", re.compile(r"^ITEM|^NO\.?$|품번|번호")),
    ("part_no", re.compile(r"PART\s*NO|P/N|도번|부품\s*번호")),
    ("name", re.compile(r"^NAME|DESCRIPTION|품명|명칭")),
    ("spec", re.compile(r"^SPEC|규격|사양")),
    ("qty", re.compile(r"QTY|Q'TY|수량")),
    ("material", re.compile(r"MAT|재질")),
    ("maker", re.compile(r"MAKER|VENDOR|제조")),
]


def _bom_header(row: List[str]) -> Optional[Dict[int, str]]:
    cols = {}
    for j, cell in enumerate(row):
        c = (cell or "").strip().upper()
        for field, rx in BOM_COLS:
            if field not in cols.values() and rx.search(c):
                cols[j] = field
                break
    return cols if ("item" in cols.values() and len(cols) >= 3) else None


def _num(s: str) -> Optional[float]:
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def s09_bom_table(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    for t in inp.context["tables"]:
        rows = t["rows"]
        if not rows:
            continue
        hdr_i, cols = None, None
        for i in (0, len(rows) - 1):         # 머리행이 위 또는 아래(부품표는 아래에서 위로 쌓기도 함)
            c = _bom_header(rows[i])
            if c:
                hdr_i, cols = i, c
                break
        if cols is None:
            continue
        body = rows[1:] if hdr_i == 0 else list(reversed(rows[:-1]))
        out = []
        for r in body:
            rec = {f: None for f, _ in BOM_COLS}
            for j, field in cols.items():
                v = (r[j] if j < len(r) else "").strip()
                rec[field] = (_num(v) if field == "qty" else (v or None))
            if rec["item"]:
                out.append(rec)
        if out:
            return Proposal(output={"rows": out}, confidence=0.95,
                            evidence=[f"표 {t.get('id')}: 머리행 열 {len(cols)}개, 행 {len(out)}개"])
    return None


# S10 풍선 연결 --------------------------------------------------------------------
def _contains(shape: dict, p) -> bool:
    b = shape["bbox"]
    if shape.get("kind") == "circle":
        cx, cy, r = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, (b[2] - b[0]) / 2
        return (p[0] - cx) ** 2 + (p[1] - cy) ** 2 <= (r + 0.5) ** 2
    return b[0] - 0.5 <= p[0] <= b[2] + 0.5 and b[1] - 0.5 <= p[1] <= b[3] + 0.5


def s10_balloon_link(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    leaders = inp.context["leaders"]
    units = inp.context["units"]
    items = {r["item"] for r in inp.context.get("bom_rows") or []}
    kinds = inp.context.get("unit_outline_kinds", {})
    links, miss, ties = [], 0, 0
    uorder = {u["unit_key"]: min((g.order_key(e) for lst in u["view_entities"].values() for e in lst),
                                 default=(1 << 30,)) for u in units}
    claimed = set()
    qty = {str(r["item"]): r.get("qty") for r in inp.context.get("bom_rows") or []}

    def sig(u: dict) -> tuple:
        return tuple(sorted((v, round(b[2] - b[0], 1), round(b[3] - b[1], 1)) for v, b in u["view_bbox"].items()))
    by_key = {u["unit_key"]: u for u in units}

    for ld in sorted(leaders, key=lambda x: g.order_key(x["id"])):
        lab = ld.get("label")
        tip = ld.get("tip")
        if lab is None or tip is None:
            continue
        cands = []
        for u in units:
            for v, b in u["view_bbox"].items():
                shp = {"bbox": b, "kind": kinds.get(u["unit_key"], {}).get(v, "rect")}
                if _contains(shp, tip):
                    cands.append((v, round((b[2] - b[0]) * (b[3] - b[1]), 3), u["unit_key"]))
        key = None
        if cands:
            # 순위: 아직 풍선이 가리키지 않은 유닛 → 작은 외형 → 그리기 순서
            ranked = sorted((c[2] in claimed, c[1], uorder[c[2]], c[2]) for c in cands)
            if len(ranked) > 1 and ranked[0][:2] == ranked[1][:2] and ranked[0][3] != ranked[1][3]:
                ties += 1
            key = ranked[0][3]
            claimed.add(key)
            # 부품표 수량 q > 1: 풍선 하나가 같은 외형의 유닛 q개를 대표한다(반복 유닛)
            q = qty.get(str(lab))
            if isinstance(q, (int, float)) and q > 1:
                same = sorted((uorder[k], k) for k, u in by_key.items()
                              if k not in claimed and sig(u) == sig(by_key[key]))
                for _, k in same[:int(q) - 1]:
                    claimed.add(k)
        miss += key is None
        links.append({"balloon": lab, "unit_key": key, "bom_item": lab if lab in items else None})
    if not links:
        return None
    unmatched_bom = sum(1 for l in links if l["bom_item"] is None)
    conf = (0.95 if ties == 0 else 0.85) if miss == 0 and unmatched_bom == 0 else 0.6
    return Proposal(output={"links": links}, confidence=conf,
                    evidence=[f"풍선 {len(links)}개, 유닛 못 찾음 {miss}, 부품표에 없는 번호 {unmatched_bom}, "
                              f"겹친 외형 {ties}개는 그리기 순서로 배정"])


# S12 반복 유닛 --------------------------------------------------------------------
def unit_id_from_item(item: str) -> str:
    """부품표 번호 → 유닛 id 규칙(D-036): 숫자면 U + 두 자리, 아니면 U + 원문."""
    s = str(item).strip()
    return f"U{int(s):02d}" if s.isdigit() else f"U{s}"


def s12_repeat_units(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    units = inp.context["units"]
    sigs = inp.context["shape_signatures"]
    origin = inp.context.get("view_origin") or {}
    scales = inp.context.get("view_scales") or {}
    balloon = {l["unit_key"]: l.get("bom_item") or l["balloon"]
               for l in inp.context.get("balloon_links") or [] if l.get("unit_key")}
    by_sig: Dict[str, List[dict]] = {}
    for u in units:
        by_sig.setdefault(sigs[u["unit_key"]], []).append(u)
    groups, ev = [], []
    irregular = 0
    for sig, members in by_sig.items():
        if len(members) < 2:
            continue
        tagged = [m for m in members if m["unit_key"] in balloon]
        if len(tagged) != 1:
            continue
        pos = []
        for m in members:
            lo, _, _ = g.world_box(m["view_bbox"], origin or _min_origin(units), scales)
            pos.append((m, [0.0 if x != x else x for x in lo]))
        spread = [max(p[1][i] for p in pos) - min(p[1][i] for p in pos) for i in range(3)]
        ax = spread.index(max(spread))
        pos.sort(key=lambda p: p[1][ax])
        steps = [[b[1][i] - a[1][i] for i in range(3)] for a, b in zip(pos, pos[1:])]
        pitch = [statistics.mean(s[i] for s in steps) for i in range(3)]
        regular = all(abs(s[i] - pitch[i]) <= 0.5 for s in steps for i in range(3))
        if not regular:
            irregular += 1
            continue
        tid = unit_id_from_item(balloon[tagged[0]["unit_key"]])
        groups.append({"template": tid, "instances": [p[0]["unit_key"] for p in pos],
                       "pitch": [r3(x) for x in pitch]})
        ev.append(f"{tid}: {len(pos)}개, 간격 {[r3(x) for x in pitch]}")
    conf = 0.95 if irregular == 0 else 0.7
    return Proposal(output={"groups": groups}, confidence=conf, evidence=ev or ["반복 없음"])


def _min_origin(units: List[dict]) -> Dict[str, tuple]:
    out: Dict[str, tuple] = {}
    for u in units:
        for v, b in u["view_bbox"].items():
            o = out.get(v)
            out[v] = (b[0], b[1]) if o is None else (min(o[0], b[0]), min(o[1], b[1]))
    return out


# S26 처리 가능성 ------------------------------------------------------------------
FEAS_MIN_GEOM = 30          # 도형이 이보다 적으면 형상이 없는 도면(메모·목록·표지)
FEAS_OUTSIDE = 0.03         # 도곽 밖 도형·글자 비율이 이보다 크면 범위 지정 필요


def s26_feasibility(site: SiteDef, inp: SiteInput) -> Optional[Proposal]:
    """도면 숫자(stats: eqtwin.pipeline.prep.sheet_stats)로 auto / needs_region / hard 판정.

    확실한 경우만 높은 신뢰도를 준다. 도곽을 못 찾은 도면은 0.6(→ LLM·사람 확인).
    """
    st = inp.context.get("stats")
    if not isinstance(st, dict):
        return None
    geo, nf = int(st.get("geom_entities", 0)), int(st.get("n_frames", 0))
    frames = [tuple(f["bbox"]) for f in st.get("frames", [])]
    outside = float(st.get("outside_ratio", 0.0))
    ev = [f"도형 {geo}, 글자 {st.get('texts', 0)}, 치수 {st.get('dimensions', 0)}, 도곽 {nf}, 도곽 밖 {outside:.1%}"]
    if geo < FEAS_MIN_GEOM:
        return Proposal(output={"verdict": "hard", "reasons": [
            f"도형이 {geo}개뿐 — 형상을 그린 도면이 아님(메모·목록·표지로 보임)"], "regions": []},
            confidence=0.9, evidence=ev)
    big = [f for f in st.get("frames", []) if int(f.get("geom_entities", 0)) >= FEAS_MIN_GEOM]
    if nf >= 2:
        nos = [f.get("drawing_no") or "도번 없음" for f in st.get("frames", [])]
        why = [f"도곽 {nf}개 — 한 장에 도면 여러 개({', '.join(nos)})"]
        if outside > FEAS_OUTSIDE:
            why.append(f"도곽 밖에도 도형·글자 {outside:.0%}(메모·개정 표·스케치 등)")
        conf = 0.9 if len(big) >= 1 else 0.6
        return Proposal(output={"verdict": "needs_region", "reasons": why, "regions": frames},
                        confidence=conf, evidence=ev)
    if nf == 1:
        if outside > FEAS_OUTSIDE:
            return Proposal(output={"verdict": "needs_region", "reasons": [
                f"도곽 밖에 도형·글자 {outside:.0%} — 메모·개정 표·다른 그림이 섞임, 도곽 안만 쓰기를 권함"],
                "regions": frames}, confidence=0.85, evidence=ev)
        return Proposal(output={"verdict": "auto", "reasons": [
            f"도곽 1개, 도곽 밖 {outside:.0%} — 그대로 처리"], "regions": []}, confidence=0.9, evidence=ev)
    return Proposal(output={"verdict": "auto", "reasons": [
        "도곽을 찾지 못함 — 도면 전체를 한 설비로 보고 처리(범위가 섞였으면 상자로 지정)"], "regions": []},
        confidence=0.6, evidence=ev)
