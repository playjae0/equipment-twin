"""S1 시트 나누기: 도곽 → 영역(뷰·표제·부품표·단면·상세·등각) → 부품별 뷰 묶음과 뷰 이름·축척·국소 좌표.

입력은 entities.read_doc 결과. 투영법 기호·풍선은 먼저 찾아 기하 묶음에서 뺀다.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from statistics import median
from typing import Dict, List, Optional, Tuple

from . import geom as G

GEOM_ROLES = ("outline", "hidden", "center", "phantom", "border", "title")
BOM_WORDS = ("NO", "ITEM", "품번", "번호", "PART", "NAME", "품명", "QTY", "수량", "MAT", "재질", "DESCRIPTION")
TITLE_WORDS = ("SCALE", "척도", "DRAWN", "DWG", "도면", "TITLE", "DATE", "APPR", "CHECK", "검도", "설계")
THIRD_WORDS = ("THIRD ANGLE", "3각법", "제3각", "3RD ANGLE")
FIRST_WORDS = ("FIRST ANGLE", "1각법", "제1각", "1ST ANGLE")
# 3각법: 정면도 기준 상대 위치 → 뷰 이름. 1각법은 위·아래, 왼쪽·오른쪽이 바뀐다.
NAME_THIRD = {(0, 1): "top", (0, -1): "bottom", (1, 0): "right", (-1, 0): "left", (2, 0): "back"}
NAME_FIRST = {(0, -1): "top", (0, 1): "bottom", (-1, 0): "right", (1, 0): "left", (-2, 0): "back"}


Box = Tuple[float, float, float, float]


def ent_bbox(e: dict) -> Box:
    t = e["type"]
    if t in ("line", "arc", "circle"):
        return G.seg_bbox(e)
    if t == "text":
        x, y = e["at"]
        w = max(len(e.get("text", "")), 1) * e.get("h", 2.5) * 0.7
        return x, y, x + w, y + e.get("h", 2.5)
    if t == "hatch":
        pts = [p for lp in e["loops"] for p in lp] or [[0, 0]]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    if t == "leader":
        pts = e.get("pts") or [[0, 0]]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    if t == "dim":
        pts = list(e["defpoints"].values()) or [[0, 0]]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    if t == "insert":
        return e["at"][0], e["at"][1], e["at"][0], e["at"][1]
    return 0, 0, 0, 0


def box_in(a: Box, b: Box, tol: float) -> bool:
    return a[0] >= b[0] - tol and a[1] >= b[1] - tol and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def box_touch(a: Box, b: Box, tol: float) -> bool:
    return not (a[2] < b[0] - tol or b[2] < a[0] - tol or a[3] < b[1] - tol or b[3] < a[1] - tol)


def box_union(bs: List[Box]) -> Box:
    return G.bbox_union(bs)


def box_dist(a: Box, b: Box) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return math.hypot(dx, dy)


class UF:
    def __init__(self, n):
        self.p = list(range(n))

    def f(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def u(self, a, b):
        a, b = self.f(a), self.f(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


# ---- 투영법 기호 ----------------------------------------------------------------------------------------
def find_projection_symbols(ents: List[dict], tol: float, diag: Optional[float] = None) -> List[dict]:
    """동심원 두 개 + 사다리꼴(원뿔대 옆모습). 두 원이 다 보이는 것은 좁은 끝 쪽에서 본 뷰이므로,
    원이 좁은 끝과 같은 쪽에 있으면 3각법, 반대쪽이면 1각법."""
    circ = [e for e in ents if e["type"] == "circle" and e["role"] not in ("dim", "text")]
    lines = [e for e in ents if e["type"] == "line" and e["role"] not in ("dim", "text")]
    found: Dict[Tuple[float, float], dict] = {}
    for i, a in enumerate(circ):
        for b in circ[i + 1:]:
            if abs(a["c"][0] - b["c"][0]) > tol or abs(a["c"][1] - b["c"][1]) > tol:
                continue
            r1, r2 = sorted((a["r"], b["r"]))
            if not (0.25 <= r1 / r2 <= 0.85):
                continue
            cx, cy = a["c"]
            # 사다리꼴의 세로 두 변: 길이 2·r1, 2·r2, 가운데 높이 = cy, 원 중심에서 가로로 1.5~8·r2
            vert = [l for l in lines if abs(l["p"][0] - l["p"][2]) <= tol and
                    abs((l["p"][1] + l["p"][3]) / 2 - cy) <= max(tol, 0.05 * r2) and
                    1.2 * r2 <= abs(l["p"][0] - cx) <= 9 * r2]
            small = [l for l in vert if abs(abs(l["p"][3] - l["p"][1]) - 2 * r1) <= max(tol, 0.03 * r2)]
            big = [l for l in vert if abs(abs(l["p"][3] - l["p"][1]) - 2 * r2) <= max(tol, 0.03 * r2)]
            for s in small:
                for g in big:
                    xs, xg = s["p"][0], g["p"][0]
                    if (xs - cx) * (xg - cx) <= 0 or abs(xs - xg) < 0.3 * r2:
                        continue
                    # 비스듬한 두 변이 있는지
                    ends = [(xs, cy + r1), (xs, cy - r1)]
                    endg = [(xg, cy + r2), (xg, cy - r2)]
                    slants = 0
                    for l in lines:
                        p, q = (l["p"][0], l["p"][1]), (l["p"][2], l["p"][3])
                        for e1, e2 in zip(ends, endg):
                            if (_near(p, e1, tol * 3) and _near(q, e2, tol * 3)) or \
                               (_near(q, e1, tol * 3) and _near(p, e2, tol * 3)):
                                slants += 1
                    if slants < 2:
                        continue
                    trap_cx = (xs + xg) / 2
                    circles_side = 1 if cx > trap_cx else -1
                    narrow_side = 1 if xs > xg else -1
                    method = "third" if circles_side == narrow_side else "first"
                    ids = [a["id"], b["id"], s["id"], g["id"]]
                    ids += [l["id"] for l in lines if any(_near((l["p"][0], l["p"][1]), e, tol * 3) or
                                                          _near((l["p"][2], l["p"][3]), e, tol * 3)
                                                          for e in ends + endg)]
                    # 원 중심선(있으면)도 기호에 포함
                    span = (min(cx - r2, xs, xg) - r2, cy - r2 * 1.6, max(cx + r2, xs, xg) + r2, cy + r2 * 1.6)
                    ids += [l["id"] for l in lines if l["role"] == "center" and
                            box_in(G.seg_bbox(l), span, tol)]
                    cand = {"method": method, "c": [cx, cy], "r": [r1, r2], "ids": sorted(set(ids)),
                            "box": [span[0], span[1], span[2], span[3]]}
                    key = (round(cx / max(tol, 1e-9)), round(cy / max(tol, 1e-9)))
                    if key not in found or r2 > found[key]["r"][1]:
                        found[key] = cand
            key = (round(cx / max(tol, 1e-9)), round(cy / max(tol, 1e-9)))
            # 느슨한 판정은 기호답게 작은 동심원(지름 비 0.4~0.7, 도면 대각선의 2% 이하)만
            loose_ok = 0.4 <= r1 / r2 <= 0.7 and (diag is None or r2 <= 0.02 * diag)
            if key not in found and loose_ok:
                loose = _loose_trapezoid(lines, cx, cy, r1, r2, tol)
                if loose:
                    found[key] = loose | {"r": [r1, r2], "ids": sorted(set([a["id"], b["id"]] + loose["ids"]))}
    return sorted(found.values(), key=lambda c: (c["c"][1], c["c"][0]))


def _loose_trapezoid(lines: List[dict], cx: float, cy: float, r1: float, r2: float, tol: float) -> Optional[dict]:
    """세로 변이 없거나 크기가 원과 조금 다른 기호(CAD 프로그램 양식): 원 중심 높이를 축으로 위아래가
    거울인 비스듬한 선 두 개. 반높이가 작은 쪽이 좁은 끝."""
    t = max(tol * 5, 0.06 * r2)
    sl = []
    for l in lines:
        x0, y0, x1, y1 = l["p"]
        if abs(x1 - x0) <= tol or abs(y1 - y0) <= tol:
            continue
        if (x0 - cx) * (x1 - cx) <= 0 or not (1.2 * r2 <= min(abs(x0 - cx), abs(x1 - cx)) <= 9 * r2):
            continue
        a, b = sorted(((x0, y0 - cy), (x1, y1 - cy)))
        sl.append((a, b, l["id"]))
    for i, (a, b, ia) in enumerate(sl):
        for (c, d, ib) in sl[i + 1:]:
            if abs(a[0] - c[0]) > t or abs(b[0] - d[0]) > t:
                continue
            if abs(a[1] + c[1]) > t or abs(b[1] + d[1]) > t:
                continue
            ha, hb = abs(a[1]), abs(b[1])
            if min(ha, hb) < 0.3 * r2 or max(ha, hb) > 2.5 * r2 or abs(ha - hb) < 0.15 * r2:
                continue
            xs, xg = (a[0], b[0]) if ha < hb else (b[0], a[0])
            trap_cx = (xs + xg) / 2
            circles_side = 1 if cx > trap_cx else -1
            narrow_side = 1 if xs > xg else -1
            span = (min(cx - r2, xs, xg) - r2, cy - r2 * 1.6, max(cx + r2, xs, xg) + r2, cy + r2 * 1.6)
            ids = [ia, ib] + [l["id"] for l in lines if box_in(G.seg_bbox(l), span, tol)]
            return {"method": "third" if circles_side == narrow_side else "first", "c": [cx, cy],
                    "ids": ids, "box": list(span), "loose": True}
    return None


def find_projection_symbol(ents: List[dict], tol: float) -> Optional[dict]:
    """가장 큰 기호 하나(도곽 여러 개면 find_projection_symbols)."""
    lst = find_projection_symbols(ents, tol)
    return max(lst, key=lambda c: c["r"][1]) if lst else None


def _near(p, q, tol) -> bool:
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


# ---- 단면 절단 표시(K1) -----------------------------------------------------------------------------
_SEC_LABEL = re.compile(r"^\s*(?:SECTION|SEC\.?|단면)?\s*([A-Z])\s*-\s*\1\s*$", re.I)


def _pt_seg(q, s) -> float:
    x0, y0, x1, y1 = s["p"]
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((q[0] - x0) * dx + (q[1] - y0) * dy) / L2))
    return math.hypot(q[0] - x0 - t * dx, q[1] - y0 - t * dy)


def find_cut_marks(ents: List[dict], tol: float) -> List[dict]:
    """단면 절단 표시: 단면 이름(A-A)과 같은 글자 하나(A) 옆의 짧은 선 1~3개 사슬(다른 선과 닿지 않음).
    형상 선으로 세면 뷰 외곽이 커지므로(K1) 형상에서 뺀다. 반환 [{letter, ids, at}]."""
    texts = [e for e in ents if e["type"] == "text"]
    letters = {m.group(1).upper() for t in texts for m in [_SEC_LABEL.match(t.get("text") or "")] if m}
    if not letters:
        return []
    # 절단 표시는 보통 중심선 연장 위에 있으므로 중심선은 사슬에도, 닿음 판정에도 넣지 않는다
    lines = [e for e in ents if e["type"] == "line" and e["role"] in GEOM_ROLES and e["role"] != "center"]
    others = [e for e in ents if e["type"] in ("line", "arc", "circle") and e["role"] in GEOM_ROLES and
              e["role"] != "center"]
    out, used = [], set()
    for t in texts:
        s = (t.get("text") or "").strip()
        if len(s) != 1 or s.upper() not in letters:
            continue
        h = float(t.get("h") or 2.5)
        c = (t["at"][0] + 0.35 * h, t["at"][1] + 0.5 * h)
        short = 6.0 * h
        near = [l for l in lines if l["id"] not in used and _pt_seg(c, l) <= 3.0 * h and
                math.hypot(l["p"][2] - l["p"][0], l["p"][3] - l["p"][1]) <= short]
        if not near:
            continue
        chain = {near[0]["id"]: near[0]}
        grown = True
        while grown and len(chain) <= 3:
            grown = False
            ends = [(l["p"][0], l["p"][1]) for l in chain.values()] + [(l["p"][2], l["p"][3]) for l in chain.values()]
            for l in lines:
                if l["id"] in chain or math.hypot(l["p"][2] - l["p"][0], l["p"][3] - l["p"][1]) > short:
                    continue
                if any(_near(q, (l["p"][0], l["p"][1]), tol) or _near(q, (l["p"][2], l["p"][3]), tol) for q in ends):
                    chain[l["id"]] = l
                    grown = True
        if len(chain) > 3:
            continue
        ends = [(l["p"][0], l["p"][1]) for l in chain.values()] + [(l["p"][2], l["p"][3]) for l in chain.values()]
        box = box_union([G.seg_bbox(l) for l in chain.values()])
        touch = False
        for o in others:
            if o["id"] in chain:
                continue
            ob = G.seg_bbox(o)
            if not box_touch(ob, box, tol):
                continue
            if o["type"] == "line" and any(_pt_seg(q, o) <= tol for q in ends):
                touch = True
                break
            if o["type"] in ("circle", "arc") and any(abs(math.hypot(q[0] - o["c"][0], q[1] - o["c"][1]) - o["r"]) <= tol
                                                    for q in ends):
                touch = True
                break
        if touch:
            continue
        used |= set(chain)
        out.append({"letter": s.upper(), "ids": sorted(chain), "at": list(c)})
    return out


# ---- 풍선 -------------------------------------------------------------------------------------------
def find_balloons(ents: List[dict], tol: float, diag: float) -> List[dict]:
    """작은 원 + 가운데 짧은 문자(숫자·영문 1~3자) + 원 둘레에서 나가는 지시선. 지시선 먼 끝이 가리키는 점."""
    texts = [e for e in ents if e["type"] == "text" and 1 <= len(e["text"].strip()) <= 3]
    circ = [e for e in ents if e["type"] == "circle" and e["r"] <= 0.03 * diag]
    lines = [e for e in ents if e["type"] == "line"]
    leaders = [e for e in ents if e["type"] == "leader" and e.get("pts")]
    out = []
    for c in circ:
        cx, cy, r = c["c"][0], c["c"][1], c["r"]
        inside = [t for t in texts if _text_center_in(t, cx, cy, r)]
        if len(inside) != 1:
            continue
        t = inside[0]
        tip = None
        lid = None
        for l in lines:
            p, q = (l["p"][0], l["p"][1]), (l["p"][2], l["p"][3])
            dp, dq = math.hypot(p[0] - cx, p[1] - cy), math.hypot(q[0] - cx, q[1] - cy)
            if abs(dp - r) <= max(tol * 5, 0.05 * r) and dq > 1.5 * r:
                tip, lid = q, l["id"]
            elif abs(dq - r) <= max(tol * 5, 0.05 * r) and dp > 1.5 * r:
                tip, lid = p, l["id"]
            if tip:
                break
        if tip is None:
            for ld in leaders:
                pts = ld["pts"]
                for a, b in ((pts[-1], pts[0]), (pts[0], pts[-1])):
                    if math.hypot(a[0] - cx, a[1] - cy) <= 1.5 * r:
                        tip, lid = tuple(b), ld["id"]
                        break
                if tip:
                    break
        if tip is None:
            continue
        out.append({"label": t["text"].strip(), "c": [cx, cy], "r": r, "tip": list(tip),
                    "ids": [c["id"], t["id"], lid]})
    return out


def _text_center_in(t, cx, cy, r) -> bool:
    b = ent_bbox(t)
    mx, my = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return math.hypot(mx - cx, my - cy) <= r


# ---- 도곽 -------------------------------------------------------------------------------------------
def find_rects(lines: List[dict], tol: float, min_len: float) -> List[dict]:
    """가로·세로 합친 선으로 만든 직사각형. 각 변은 한 선이 다 덮어야 한다."""
    H, V = [], []
    for l in lines:
        x0, y0, x1, y1 = l["p"]
        if abs(y0 - y1) <= tol and abs(x1 - x0) >= min_len:
            H.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2, l))
        elif abs(x0 - x1) <= tol and abs(y1 - y0) >= min_len:
            V.append((min(y0, y1), max(y0, y1), (x0 + x1) / 2, l))
    V.sort(key=lambda v: v[2])
    rects = []
    for i, (a0, a1, xa, la) in enumerate(V):
        for b0, b1, xb, lb in V[i + 1:]:
            if xb - xa < min_len:
                continue
            yb, yt = max(a0, b0), min(a1, b1)
            if yt - yb < min_len:
                continue
            for ylo in {a0, b0}:
                for yhi in {a1, b1}:
                    if abs(ylo - a0) > tol or abs(ylo - b0) > tol or abs(yhi - a1) > tol or abs(yhi - b1) > tol:
                        continue
                    hb = [h for h in H if abs(h[2] - ylo) <= tol and h[0] <= xa + tol and h[1] >= xb - tol]
                    ht = [h for h in H if abs(h[2] - yhi) <= tol and h[0] <= xa + tol and h[1] >= xb - tol]
                    if hb and ht:
                        rects.append({"box": (xa, ylo, xb, yhi),
                                      "ids": sorted(set(la["ids"] + lb["ids"] + hb[0][3]["ids"] + ht[0][3]["ids"]))})
    return rects


def find_borders(ents: List[dict], tol: float, ext: Box) -> List[dict]:
    """가장 바깥 직사각형들을 도곽으로. 기하가 모두 어떤 도곽 안에 있어야 받아들이고, 아니면 시트 전체 하나."""
    segs = [dict(type="line", p=e["p"], ids=[e["id"]]) for e in ents
            if e["type"] == "line" and e["role"] in GEOM_ROLES]
    diag = math.hypot(ext[2] - ext[0], ext[3] - ext[1])
    merged = G.merge_lines(segs, tol)
    rects = find_rects(merged, tol, 0.08 * diag)
    rects = _dedupe_rects(rects, tol)
    maxi = [r for r in rects if not any(o is not r and box_in(r["box"], o["box"], tol) and o["box"] != r["box"]
                                        for o in rects)]
    geo = [e for e in ents if e["type"] in ("line", "arc", "circle") and e["role"] in GEOM_ROLES]
    side_ids = {i for r in maxi for i in r["ids"]}
    role = {e["id"]: e["role"] for e in ents}
    ok = []
    for r in maxi:
        inside = [e for e in geo if e["id"] not in side_ids and box_in(G.seg_bbox(e), r["box"], tol)]
        inner = any(o is not r and box_in(o["box"], r["box"], tol) and
                    (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]) >=
                    0.7 * (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1]) for o in rects)
        if inside and (inner or _border_like(r, inside, role, tol)):
            ok.append(r)
    rest = [e for e in geo if e["id"] not in side_ids and not any(box_in(G.seg_bbox(e), r["box"], tol) for r in ok)]
    if not ok or rest:
        return [{"box": tuple(ext), "ids": [], "whole": True}]
    for r in ok:
        # 안쪽 테두리(거의 같은 크기의 직사각형 겹)를 도곽에 넣고, 가장 안쪽 테두리 안을 내용 영역으로
        area = (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1])
        inner = [o for o in rects if o is not r and box_in(o["box"], r["box"], tol) and
                 (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]) >= 0.7 * area]
        if inner:
            inn = min(inner, key=lambda o: (o["box"][2] - o["box"][0]) * (o["box"][3] - o["box"][1]))
            r["inner"] = tuple(inn["box"])
            r["frame_ids"] = sorted({i for o in inner for i in o["ids"]})
    ok.sort(key=lambda r: (r["box"][0], -r["box"][3]))
    return ok


def _border_like(r: dict, inside: List[dict], role: Dict[str, str], tol: float) -> bool:
    """직사각형 판 외형과 도곽 구분: 도곽 레이어이거나, 안쪽 선 2개 이상이 변에 닿는다(표제란 칸·안쪽 테두리 연결)."""
    if any(role.get(i) == "border" for i in r["ids"]):
        return True
    x0, y0, x1, y1 = r["box"]
    n = 0
    for e in inside:
        if e["type"] != "line":
            continue
        for x, y in ((e["p"][0], e["p"][1]), (e["p"][2], e["p"][3])):
            if (abs(x - x0) <= tol or abs(x - x1) <= tol) and y0 - tol <= y <= y1 + tol or \
               (abs(y - y0) <= tol or abs(y - y1) <= tol) and x0 - tol <= x <= x1 + tol:
                n += 1
                break
    return n >= 2


def _dedupe_rects(rects, tol):
    out = []
    for r in rects:
        if any(all(abs(a - b) <= tol for a, b in zip(r["box"], o["box"])) for o in out):
            continue
        out.append(r)
    return out


# ---- 묶기 ---------------------------------------------------------------------------------------------
def clusters(geo: List[dict], tol: float) -> List[List[int]]:
    """닿는 기하끼리 묶고, 다른 묶음 상자 안에 든 묶음은 합친다."""
    n = len(geo)
    bb = [G.seg_bbox(e) for e in geo]
    uf = UF(n)
    order = sorted(range(n), key=lambda i: bb[i][0])
    for oi, i in enumerate(order):
        for j in order[oi + 1:]:
            if bb[j][0] > bb[i][2] + tol:
                break
            if box_touch(bb[i], bb[j], tol):
                uf.u(i, j)
    groups = defaultdict(list)
    for i in range(n):
        groups[uf.f(i)].append(i)
    gl = list(groups.values())
    changed = True
    while changed:
        changed = False
        boxes = [box_union([bb[i] for i in g]) for g in gl]
        for a in range(len(gl)):
            for b in range(len(gl)):
                if a != b and gl[a] and gl[b] and box_in(boxes[a], boxes[b], tol):
                    gl[b] += gl[a]
                    gl[a] = []
                    changed = True
                    break
            if changed:
                break
        gl = [g for g in gl if g]
    return gl


def _axis_frac(es: List[dict]) -> float:
    ls = [e for e in es if e["type"] == "line"]
    if not ls:
        return 1.0
    tot = sum(G.seg_length(e) for e in ls)
    ax = sum(G.seg_length(e) for e in ls if G.is_axis_line(e, 0.5))
    return ax / tot if tot else 1.0


def _iso_frac(es: List[dict]) -> float:
    """등각도 축 방향(30°·150°) 선 길이 비율."""
    ls = [e for e in es if e["type"] == "line"]
    tot = sum(G.seg_length(e) for e in ls)
    if not tot:
        return 0.0
    iso = 0.0
    for e in ls:
        x0, y0, x1, y1 = e["p"]
        a = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
        if min(abs(a - 30.0), abs(a - 150.0)) <= 2.0:
            iso += G.seg_length(e)
    return iso / tot


def classify(region: dict, texts: List[dict], hatches: List[dict], tol: float) -> str:
    box = region["box"]
    ins = [t for t in texts if box_in(ent_bbox(t), box, tol)]
    up = " ".join(t["text"].upper() for t in ins)
    lab = (region.get("label") or "").upper()
    geo = [e for e in region["ents"] if e["role"] in GEOM_ROLES]
    if geo and len(ins) >= 2 and sum(1 for e in geo if e["role"] == "title") >= 0.6 * len(geo):
        n_words = sum(1 for w in BOM_WORDS if re.search(rf"(^|\W){re.escape(w)}(\W|$)", up))
        return "table" if n_words >= 2 else "title"
    if len(ins) >= 2 and _axis_frac(region["ents"]) > 0.99 and not any(e["type"] in ("arc",) for e in region["ents"]):
        n_words = sum(1 for w in BOM_WORDS if re.search(rf"(^|\W){re.escape(w)}(\W|$)", up))
        return "table" if n_words >= 2 else "title"
    if any(box_touch(ent_bbox(h), box, -tol) for h in hatches) or "SECTION" in lab or "단면" in lab:
        return "section"
    if "DETAIL" in lab or "상세" in lab:
        return "detail"
    # 등각도: 이름표, 또는 비스듬한 선의 대부분이 등각 축(30°·150°) 방향. 곡선·사선이 많은 일반 뷰는 view로 둔다
    if "ISO" in lab or "등각" in lab or "轴测" in lab or (_axis_frac(region["ents"]) < 0.5 and _iso_frac(region["ents"]) >= 0.3):
        return "iso"
    return "view"


# ---- 뷰 묶음·이름 ----------------------------------------------------------------------------------------
def _overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0)) / max(min(a1 - a0, b1 - b0), 1e-9)


def align_graph(views: List[dict], tol: float) -> Dict[int, Dict[str, List[int]]]:
    """뷰마다 가로 줄(row)·세로 줄(col)로 바로 이웃한 뷰. 사이에 다른 뷰가 끼면 잇지 않는다."""
    g = {i: {"row": [], "col": []} for i in range(len(views))}
    for i, a in enumerate(views):
        for j, b in enumerate(views):
            if j <= i:
                continue
            A, B = a["box"], b["box"]
            for kind, ov, gap_lo, gap_hi in (("row", _overlap(A[1], A[3], B[1], B[3]), (A[2], B[2]), (A[0], B[0])),
                                             ("col", _overlap(A[0], A[2], B[0], B[2]), (A[3], B[3]), (A[1], B[1]))):
                if ov < 0.3:
                    continue
                if kind == "row":
                    lo, hi = (A, B) if A[0] < B[0] else (B, A)
                    between = (lo[2], hi[0])
                    blocked = any(k not in (i, j) and views[k]["box"][0] >= between[0] - tol and
                                  views[k]["box"][2] <= between[1] + tol and
                                  _overlap(views[k]["box"][1], views[k]["box"][3], lo[1], lo[3]) > 0.3
                                  for k in range(len(views)))
                    if hi[0] < lo[2] - tol:
                        continue
                else:
                    lo, hi = (A, B) if A[1] < B[1] else (B, A)
                    between = (lo[3], hi[1])
                    blocked = any(k not in (i, j) and views[k]["box"][1] >= between[0] - tol and
                                  views[k]["box"][3] <= between[1] + tol and
                                  _overlap(views[k]["box"][0], views[k]["box"][2], lo[0], lo[2]) > 0.3
                                  for k in range(len(views)))
                    if hi[1] < lo[3] - tol:
                        continue
                if not blocked:
                    g[i][kind].append(j)
                    g[j][kind].append(i)
    return g


def name_views(idx: List[int], views: List[dict], g, method: str) -> Dict[int, str]:
    """부품 하나의 뷰들에 이름. 정면도 = 이웃이 가장 많은 뷰(동률이면 3각법 기준 아래·왼쪽)."""
    if len(idx) == 1:
        return {idx[0]: "front"}

    def deg(i):
        return len([j for j in g[i]["row"] + g[i]["col"] if j in idx])

    def key(i):
        b = views[i]["box"]
        down = b[1] if method == "third" else -b[1]
        area = (b[2] - b[0]) * (b[3] - b[1])
        big = max(((views[j]["box"][2] - views[j]["box"][0]) * (views[j]["box"][3] - views[j]["box"][1]) for j in idx),
                  default=1.0)
        # 이웃 수가 같으면 작은 표시(화살표·기호)보다 큰 뷰를 정면도로
        return (-deg(i), 0 if area >= 0.1 * big else 1, down, b[0])
    front = min(idx, key=key)
    names = {front: "front"}
    table = NAME_THIRD if method == "third" else NAME_FIRST
    fb = views[front]["box"]
    # 정면도에서 줄 따라 걸어가며 상대 위치 매기기
    pos = {front: (0, 0)}
    todo = [front]
    while todo:
        i = todo.pop()
        for kind in ("row", "col"):
            for j in g[i][kind]:
                if j in pos or j not in idx:
                    continue
                bi, bj = views[i]["box"], views[j]["box"]
                if kind == "row":
                    d = 1 if bj[0] > bi[0] else -1
                    pos[j] = (pos[i][0] + d, pos[i][1])
                else:
                    d = 1 if bj[1] > bi[1] else -1
                    pos[j] = (pos[i][0], pos[i][1] + d)
                todo.append(j)
    for i, p in pos.items():
        if i == front:
            continue
        names[i] = table.get(p, f"view_{p[0]}_{p[1]}")
    for i in idx:
        names.setdefault(i, "unnamed")
    del fb
    # 같은 이름이 두 뷰에 붙으면(배치가 표준이 아닌 도면) 뒤 뷰에 번호를 붙여 모두 남긴다
    used: Dict[str, int] = {}
    for i in sorted(idx, key=lambda k: (views[k]["box"][1], views[k]["box"][0])):
        n = names[i]
        if n in used:
            used[n] += 1
            names[i] = f"{n}_{used[n]}"
        else:
            used[n] = 1
    return names


# ---- 치수·축척 ---------------------------------------------------------------------------------------
def dim_raw_length(d: dict) -> Optional[float]:
    dp = d["defpoints"]
    if d["dimtype"] in ("linear", "aligned") and "defpoint2" in dp and "defpoint3" in dp:
        (x0, y0), (x1, y1) = dp["defpoint2"], dp["defpoint3"]
        if d["dimtype"] == "aligned":
            return math.hypot(x1 - x0, y1 - y0)
        a = math.radians(d.get("angle", 0.0))
        return abs((x1 - x0) * math.cos(a) + (y1 - y0) * math.sin(a))
    if d["dimtype"] == "diameter" and "defpoint" in dp and "defpoint4" in dp:
        return math.hypot(dp["defpoint"][0] - dp["defpoint4"][0], dp["defpoint"][1] - dp["defpoint4"][1])
    if d["dimtype"] == "radius" and "defpoint" in dp and "defpoint4" in dp:
        return math.hypot(dp["defpoint"][0] - dp["defpoint4"][0], dp["defpoint"][1] - dp["defpoint4"][1])
    return None


def dim_points(d: dict) -> List[List[float]]:
    dp = d["defpoints"]
    if d["dimtype"] in ("linear", "aligned"):
        return [dp[k] for k in ("defpoint2", "defpoint3") if k in dp]
    if d["dimtype"] in ("diameter", "radius"):
        return [dp[k] for k in ("defpoint", "defpoint4") if k in dp]
    return [v for v in dp.values()]


def title_scale(texts: List[dict]) -> Optional[float]:
    for t in texts:
        m = re.search(r"(SCALE|척도)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)", t["text"].upper())
        if m:
            return float(m.group(2)) / float(m.group(3))
    return None


# ---- 전체 -------------------------------------------------------------------------------------------
def read_sheets(s0: dict) -> dict:
    ents = s0["entities"]
    geo_all = [e for e in ents if e["type"] in ("line", "arc", "circle")]
    if not geo_all:
        return {"sheets": [], "warnings": [{"code": "no_geometry"}], "tol": 0.0}
    ext = box_union([G.seg_bbox(e) for e in geo_all])
    diag = math.hypot(ext[2] - ext[0], ext[3] - ext[1])
    tol = G.tol_for(diag)
    touch = 0.002 * diag
    symbols = find_projection_symbols(ents, max(tol, 1e-3), diag)
    balloons = find_balloons(ents, max(tol, 1e-3), diag)
    used = {i for sy in symbols for i in sy["ids"]}
    for b in balloons:
        used |= set(i for i in b["ids"] if i)
    cut_marks = find_cut_marks([e for e in ents if e["id"] not in used], max(tol, 1e-3))
    for cm in cut_marks:
        used |= set(cm["ids"])
    pool = [e for e in ents if e["id"] not in used]
    borders = find_borders(pool, max(tol, 1e-3), ext)
    texts = [e for e in pool if e["type"] == "text"]
    dims = [e for e in pool if e["type"] == "dim"]
    hatches = [e for e in pool if e["type"] == "hatch"]
    side_ids = {i for b in borders for i in list(b["ids"]) + list(b.get("frame_ids", []))}
    geo = [e for e in pool if e["type"] in ("line", "arc", "circle") and e["role"] in GEOM_ROLES and
           e["id"] not in side_ids]
    method_text = _method_from_text(texts)
    sheets = []
    for si, b in enumerate(borders):
        bbx = b["box"]
        cb = b.get("inner", bbx)   # 안쪽 테두리가 있으면 그 안만 내용(구역 눈금·번호는 뺌)
        g_in = [e for e in geo if box_in(G.seg_bbox(e), cb, tol)]
        if b.get("whole"):   # 도곽 없는 도면: 형상 범위 밖 문자·치수도 이 시트의 것
            t_in, d_in, h_in = texts, dims, hatches
        else:
            t_in = [t for t in texts if box_in(ent_bbox(t), cb, touch)]
            d_in = [d for d in dims if all(box_in((p[0], p[1], p[0], p[1]), bbx, tol) for p in dim_points(d))]
            h_in = [h for h in hatches if box_in(ent_bbox(h), bbx, tol)]
        bl_in = [x for x in balloons if box_in((x["c"][0], x["c"][1], x["c"][0], x["c"][1]), bbx, tol)]
        sym_in = next((sy for sy in symbols if box_in(tuple(sy["box"]), bbx, touch * 5)), None)
        sheets.append(_one_sheet(f"S{si + 1:03d}", bbx, b.get("whole", False), g_in, t_in, d_in, h_in, bl_in,
                                 sym_in, method_text, tol, touch))
    return {"sheets": sheets, "tol": tol, "symbol": symbols[0] if symbols else None, "symbols": symbols,
            "balloons": balloons, "cut_marks": cut_marks, "extent": list(ext)}


def _method_from_text(texts) -> Optional[str]:
    up = " ".join(t["text"].upper() for t in texts)
    if any(w in up for w in THIRD_WORDS):
        return "third"
    if any(w in up for w in FIRST_WORDS):
        return "first"
    return None


def _one_sheet(sid, bbx, whole, geo, texts, dims, hatches, balloons, symbol, method_text, tol, touch) -> dict:
    groups = clusters(geo, touch)
    regions = []
    for g in groups:
        es = [geo[i] for i in g]
        box = box_union([G.seg_bbox(e) for e in es])
        regions.append({"ents": es, "box": box})
    # 영역 밖 문자는 가장 가까운 영역의 이름표(아래·위 가까이)
    free = []
    for t in texts:
        tb = ent_bbox(t)
        if any(box_in(tb, r["box"], tol) for r in regions):
            continue
        free.append(t)
    diag = math.hypot(bbx[2] - bbx[0], bbx[3] - bbx[1])
    for t in free:
        tb = ent_bbox(t)
        best = min(regions, key=lambda r: box_dist(tb, r["box"]), default=None)
        if best is not None and box_dist(tb, best["box"]) <= 0.05 * diag:
            best["label"] = ((best.get("label") or "") + " " + t["text"]).strip()
    for r in regions:
        r["kind"] = classify(r, texts, hatches, tol)
    vb = [(r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1]) for r in regions if r["kind"] == "view"]
    for r in regions:   # 아주 작은 조각(단면 화살표·표시)은 뷰가 아님
        a = (r["box"][2] - r["box"][0]) * (r["box"][3] - r["box"][1])
        if r["kind"] == "view" and vb and a < 0.01 * max(vb) and len(r["ents"]) < 6:
            r["kind"] = "mark"
    method, method_why = _method(symbol, method_text)
    views = [r for r in regions if r["kind"] == "view"]
    g = align_graph(views, touch)
    uf = UF(len(views))
    for i in g:
        for j in g[i]["row"] + g[i]["col"]:
            uf.u(i, j)
    comps = defaultdict(list)
    for i in range(len(views)):
        comps[uf.f(i)].append(i)
    parts = []
    for pi, idx in enumerate(sorted(comps.values(), key=lambda c: (min(views[i]["box"][0] for i in c),))):
        names = name_views(idx, views, g, method)
        parts.append({"id": f"P{pi + 1}", "views": {names[i]: views[i] for i in idx}, "idx": idx})
    # 참고 뷰(단면·상세·등각)는 가장 가까운 부품에
    for r in regions:
        if r["kind"] in ("section", "detail", "iso") and parts:
            p = min(parts, key=lambda p: min(box_dist(r["box"], v["box"]) for v in p["views"].values()))
            k = r["kind"]
            n = 1
            while k in p["views"]:
                n += 1
                k = f"{r['kind']}{n}"
            p["views"][k] = r
    # 치수 → 뷰
    allv = [(p, name, v) for p in parts for name, v in p["views"].items()]
    for d in dims:
        pts = dim_points(d)
        if not pts:
            continue
        cand = [(p, n, v) for p, n, v in allv if all(box_in((q[0], q[1], q[0], q[1]), v["box"], touch) for q in pts)]
        if not cand:
            cand = sorted(allv, key=lambda x: sum(box_dist((q[0], q[1], q[0], q[1]), x[2]["box"]) for q in pts))[:1]
        if cand:
            cand[0][2].setdefault("dims", []).append(d)
    tscale = title_scale(texts)
    out_parts = []
    for p in parts:
        pv = {}
        for name, v in p["views"].items():
            pv[name] = _view_data(v, tscale, tol)
        # 치수가 없는 뷰는 같은 부품에서 치수로 잰 축척을 물려받는다(표제란·기본값보다 먼저)
        ks = sorted(x["scale"] for x in pv.values() if x["scale_why"] == "dims" and x["kind"] == "view")
        if ks:
            k = ks[len(ks) // 2]
            for name, x in pv.items():
                if x["scale_why"] in ("title", "default") and x["kind"] == "view" and abs(x["scale"] - k) > 1e-9:
                    w, h = x["extent"][0] * x["scale"], x["extent"][1] * x["scale"]
                    x.update(scale=k, scale_why="neighbor", extent=[w / k, h / k])
        out_parts.append({"id": p["id"], "views": pv, "box": list(box_union([v["box"] for v in p["views"].values()]))})
    tables = [r for r in regions if r["kind"] in ("title", "table")]
    others = []
    bom = []
    for t in tables:
        t["texts"] = [x for x in texts if box_in(ent_bbox(x), t["box"], tol)]
        rows = _bom_rows(t) if t["kind"] == "table" else []
        bom.append(rows)
        others += _split_table(t, rows)
    warns: List[dict] = []
    align = {}
    for p in parts:
        try:
            align[p["id"]] = _align_pairs(p, views, g)
        except Exception as e:   # noqa: BLE001 - 정렬 쌍은 보조 정보(원칙 8)
            align[p["id"]] = []
            warns.append({"code": "align_error", "part": p["id"], "error": type(e).__name__})
    if whole:
        warns.append({"code": "no_border"})
    if not tables:
        warns.append({"code": "no_title"})
    if method_why == "default":
        warns.append({"code": "method_default"})
    if not parts:
        warns.append({"code": "no_parts"})
    return {"id": sid, "box": list(bbx), "whole": whole, "method": method, "method_why": method_why,
            "method_evidence": {"symbol": symbol["method"] if symbol else None, "text": method_text,
                                "used": method_why},
            "scale_title": tscale, "texts": texts,
            "parts": out_parts, "regions": others, "bom": [{k: v for k, v in r.items() if k != "_texts"} for b in bom for r in b], "balloons": balloons,
            "align": align, "warnings": warns,
            "n_regions": len(regions)}


def _method(symbol, method_text) -> Tuple[str, str]:
    if symbol:
        return symbol["method"], "symbol"
    if method_text:
        return method_text, "title_text"
    return "third", "default"


def _align_pairs(p, views, g) -> List[dict]:
    """부품 안 정렬 쌍(이름, 줄 종류, 어긋남 mm)."""
    inv = {}
    for name, v in p["views"].items():
        for i in p["idx"]:
            if views[i] is v:
                inv[i] = name
    out = []
    for i in p["idx"]:
        for kind in ("row", "col"):
            for j in g[i][kind]:
                if j in inv and i < j:
                    A, B = views[i]["box"], views[j]["box"]
                    if kind == "row":
                        err = max(abs(A[1] - B[1]), abs(A[3] - B[3]))
                    else:
                        err = max(abs(A[0] - B[0]), abs(A[2] - B[2]))
                    out.append({"a": inv[i], "b": inv[j], "kind": kind, "err": round(err, 6)})
    return out


def _view_data(v: dict, tscale: Optional[float], tol: float) -> dict:
    es = v["ents"]
    body = [e for e in es if e["role"] in ("outline", "hidden", "border", "title")]
    box = box_union([G.seg_bbox(e) for e in (body or es)])
    ratios = []
    for d in v.get("dims", []):
        raw = dim_raw_length(d)
        if raw and d["measured"] > 1e-9:
            ratios.append(raw / d["measured"])
    if ratios:
        scale, scale_why = median(ratios), "dims"
    elif tscale:
        scale, scale_why = tscale, "title"
    else:
        scale, scale_why = 1.0, "default"
    scale = _snap_scale(scale)
    return {"box": list(box), "origin": [box[0], box[1]], "scale": scale, "scale_why": scale_why,
            "ents": es, "dims": v.get("dims", []), "label": v.get("label", ""), "kind": v["kind"],
            "extent": [(box[2] - box[0]) / scale, (box[3] - box[1]) / scale]}


def _snap_scale(s: float) -> float:
    """1:2, 2:1, 1:5 같은 흔한 축척에 0.1% 안으로 가까우면 그 값으로."""
    for n in (1, 2, 3, 4, 5, 10, 20, 25, 50, 100):
        for c in (1.0 / n, float(n)):
            if abs(s - c) <= 1e-3 * c:
                return c
    return s


def _split_table(t: dict, rows: List[dict]) -> List[dict]:
    """부품표와 표제란이 붙어 한 덩어리면 위아래로 나눈다(부품표 줄 밖의 문자가 한쪽에만 있을 때)."""
    box = list(t["box"])
    one = [{"kind": t["kind"], "box": box, "label": t.get("label", "")}]
    if t["kind"] != "table" or not rows:
        return one
    used = {id(x) for r in rows for x in r.get("_texts", [])}
    ys = [x["at"][1] for r in rows for x in r.get("_texts", [])]
    hs = [x.get("h", 2.5) for r in rows for x in r.get("_texts", [])]
    rest = [x for x in t["texts"] if id(x) not in used]
    if not rest or not ys:
        return one
    pad = max(hs)
    lo, hi = min(ys) - pad, max(ys) + 2 * pad
    if all(x["at"][1] < lo for x in rest):
        cut = min(lo, min(ys) - 0.5 * pad)
        return [{"kind": "table", "box": [box[0], cut, box[2], box[3]], "label": ""},
                {"kind": "title", "box": [box[0], box[1], box[2], cut], "label": ""}]
    if all(x["at"][1] > hi for x in rest):
        return [{"kind": "table", "box": [box[0], box[1], box[2], hi], "label": ""},
                {"kind": "title", "box": [box[0], hi, box[2], box[3]], "label": ""}]
    return one


def _bom_rows(t: dict) -> List[dict]:
    """부품표 문자를 줄(y)·칸(x)으로. 머리줄 단어로 칸 이름을 정한다."""
    texts = sorted(t["texts"], key=lambda x: (-x["at"][1], x["at"][0]))
    rows: List[List[dict]] = []
    for x in texts:
        if rows and abs(rows[-1][0]["at"][1] - x["at"][1]) <= 0.6 * x.get("h", 2.5):
            rows[-1].append(x)
        else:
            rows.append([x])
    head_i = None
    for i, r in enumerate(rows):
        up = [x["text"].upper() for x in r]
        if sum(1 for w in BOM_WORDS for u in up if u.strip() == w or u.startswith(w)) >= 2:
            head_i = i
            break
    if head_i is None:
        return []
    head = sorted(rows[head_i], key=lambda x: x["at"][0])
    head_texts = list(rows[head_i])
    cols = []
    for h in head:
        u = h["text"].upper().strip()
        name = ("no" if u in ("NO", "NO.", "ITEM", "품번", "번호") else
                "dwg_no" if u in ("DWG NO", "DWG NO.", "DWG.NO", "DRAWING NO", "DRAWING NO.", "도번", "도면번호",
                                  "도면 번호") else
                "rev" if u in ("REV", "REV.", "REVISION", "개정", "개정번호") else
                "type" if u in ("TYPE", "구분", "MAKE/BUY", "M/B", "REMARK", "REMARKS", "비고") else
                "name" if u in ("NAME", "품명", "PART", "DESCRIPTION", "PART NAME") else
                "qty" if u in ("QTY", "수량", "Q'TY") else
                "material" if u in ("MAT", "MATERIAL", "재질") else u.lower())
        cols.append((h["at"][0], name))
    out = []
    for r in rows[:head_i] + rows[head_i + 1:]:
        rec = {}
        for x in r:
            k = min(range(len(cols)), key=lambda i: abs(cols[i][0] - x["at"][0]))
            rec[cols[k][1]] = x["text"].strip()
        if re.match(r"^\d{1,3}[A-Z]?$", rec.get("no", "")) and len(rec) >= 2:
            rec["_texts"] = list(r) + (head_texts if not out else [])
            out.append(rec)
    return out
