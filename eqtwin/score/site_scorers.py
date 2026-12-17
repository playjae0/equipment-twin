"""자리별 채점 함수. (출력 모델 인스턴스, 정답 dict) → 0~1 점수. R5에서 자리별로 세분화한다."""
from __future__ import annotations

import math
from typing import Any, Iterable


def _plain(x: Any) -> Any:
    return x.model_dump() if hasattr(x, "model_dump") else x


def exact(out, truth) -> float:
    """전체 일치 1, 불일치 0."""
    return 1.0 if _plain(out) == truth else 0.0


def verdict(out, truth) -> float:
    """S26: 판정(auto·needs_region·hard)만 맞으면 1. 이유 문장·범위 후보는 채점하지 않는다(범위는 eval-prep에서 IoU로)."""
    return 1.0 if _plain(out).get("verdict") == truth.get("verdict") else 0.0


def field_ratio(out, truth) -> float:
    """정답에 있는 필드 중 일치한 비율."""
    o = _plain(out)
    keys = [k for k, v in truth.items() if v is not None]
    if not keys:
        return 1.0
    return sum(1 for k in keys if o.get(k) == truth[k]) / len(keys)


def set_f1(pred: Iterable, true: Iterable) -> float:
    p, t = set(pred), set(true)
    if not p and not t:
        return 1.0
    tp = len(p & t)
    if tp == 0:
        return 0.0
    prec, rec = tp / len(p), tp / len(t)
    return 2 * prec * rec / (prec + rec)


def list_f1(key: str):
    """출력의 리스트 필드 `key`를 항목 단위로 비교하는 F1 채점기."""
    def _score(out, truth) -> float:
        o = _plain(out)
        to_t = lambda xs: [tuple(sorted((k, str(v)) for k, v in x.items())) for x in xs]
        return set_f1(to_t(o.get(key, [])), to_t(truth.get(key, [])))
    return _score


def joint(out, truth) -> float:
    o = _plain(out)
    if o.get("type") != truth.get("type"):
        return 0.0
    if o.get("type") == "fixed":
        return 1.0
    a, b = o.get("axis"), truth.get("axis")
    if not a or not b:
        return 0.0
    cos = sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))
    return 1.0 if cos >= 0.99 else 0.0


def stroke(out, truth) -> float:
    o = _plain(out)
    lo, hi = o["range"]
    tlo, thi = truth["range"]
    tl = max(thi - tlo, 1e-9)
    return 1.0 if abs((hi - lo) - tl) / tl <= 0.05 else 0.0


def position(out, truth, tol_mm: float = 5.0) -> float:
    o = _plain(out)
    d = math.dist(o["pos"], truth["pos"])
    return 1.0 if d <= tol_mm else 0.0


# ---- R5: 허용 오차를 둔 자리별 채점기 (계획서 5장 기준) ------------------------------------
def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else (1.0 if all(abs(x - y) <= 1e-6 for x, y in zip(a, b)) else 0.0)


def _match_f1(pred: list, truth: list, same) -> float:
    """pred·truth 항목을 same(p, t)로 한 번씩만 짝지은 F1."""
    if not pred and not truth:
        return 1.0
    used = set()
    tp = 0
    for p in pred:
        for j, t in enumerate(truth):
            if j not in used and same(p, t):
                used.add(j)
                tp += 1
                break
    if tp == 0:
        return 0.0
    pr, rc = tp / len(pred), tp / len(truth)
    return 2 * pr * rc / (pr + rc)


def views_match(out, truth) -> float:
    """S02: 뷰 종류가 같고 영역 IoU ≥ 0.9이면 일치."""
    o = _plain(out)
    return _match_f1(o.get("views", []), truth.get("views", []),
                     lambda p, t: p["kind"] == t["kind"] and _iou(p["bbox"], t["bbox"]) >= 0.9)


def units_match(out, truth) -> float:
    """S07: 유닛 키는 보지 않고, 같은 뷰 묶음에서 뷰별 영역 IoU ≥ 0.8이면 일치."""
    o = _plain(out)

    def same(p, t):
        if set(p["view_bbox"]) != set(t["view_bbox"]):
            return False
        return all(_iou(p["view_bbox"][v], t["view_bbox"][v]) >= 0.8 for v in t["view_bbox"])
    return _match_f1(o.get("units", []), truth.get("units", []), same)


def bom_cells(out, truth) -> float:
    """S09: 정답 행의 칸 중 일치 비율(행은 item으로 짝)."""
    o = _plain(out)
    rows = {str(r.get("item")): r for r in o.get("rows", [])}
    n = ok = 0
    for t in truth.get("rows", []):
        p = rows.get(str(t.get("item")), {})
        for k, v in t.items():
            n += 1
            pv = p.get(k)
            if isinstance(v, (int, float)) and isinstance(pv, (int, float)):
                ok += abs(v - pv) <= 1e-6
            else:
                ok += pv == v
    extra = max(0, len(rows) - len(truth.get("rows", [])))
    return ok / (n + extra * 7) if n else (1.0 if not rows else 0.0)


def groups_match(out, truth) -> float:
    """S12: 대표 유닛·인스턴스 목록이 같고 간격이 0.5 mm 안이면 일치."""
    o = _plain(out)
    return _match_f1(o.get("groups", []), truth.get("groups", []),
                     lambda p, t: p["template"] == t["template"] and list(p["instances"]) == list(t["instances"])
                     and all(abs(a - b) <= 0.5 for a, b in zip(p["pitch"], t["pitch"])))


def shape_close(out, truth, rel: float = 0.01) -> float:
    """S13: 형상 종류·축이 같고 치수 변수 상대 오차 ≤ 1%."""
    o = _plain(out)["shape"]
    t = truth["shape"]
    if o["kind"] != t["kind"]:
        return 0.0
    if t["kind"] in ("prism", "lathe", "hull"):
        # 윤곽 형상(R15): 부피 IoU ≥ 0.99 (경계 상자 최소 모서리를 맞춘 격자 표본)
        from ..geom.parts import volume_iou
        try:
            return 1.0 if volume_iou(o, t) >= 0.99 else 0.0
        except Exception:
            return 0.0
    op, tp = o["params"], t["params"]
    for k, v in tp.items():
        if isinstance(v, list):
            if any(abs(a - b) > rel * max(abs(b), 1.0) for a, b in zip(op.get(k, []), v)):
                return 0.0
        elif isinstance(v, (int, float)):
            if abs(op.get(k, math.inf) - v) > rel * max(abs(v), 1.0):
                return 0.0
        elif op.get(k) != v:
            return 0.0
    return 1.0


def values_tol(rel: float = 0.02):
    """S16: 변수 집합이 같고 값 상대 오차 ≤ rel(실측 오차 2%)."""
    def _score(out, truth) -> float:
        o = _plain(out)
        return _match_f1(o.get("values", []), truth.get("values", []),
                         lambda p, t: p["param"] == t["param"] and p["method"] == t["method"]
                         and (p["value"] is None) == (t["value"] is None)
                         and (t["value"] is None or abs(p["value"] - t["value"]) <= rel * max(abs(t["value"]), 1.0)))
    return _score


def frame_tol(tol: float = 0.5):
    """S17: 뷰별 원점이 tol mm 안이고 축 대응이 같으면 1."""
    def _score(out, truth) -> float:
        o = _plain(out)
        if set(o["origin_view"]) != set(truth["origin_view"]):
            return 0.0
        for v, p in truth["origin_view"].items():
            if math.dist(o["origin_view"][v], p) > tol:
                return 0.0
        return 1.0 if o["axis_map"] == truth["axis_map"] else 0.0
    return _score


def position_tol(tol: float = 5.0):
    def _score(out, truth) -> float:
        return position(out, truth, tol)
    return _score


def stroke_ends(out, truth) -> float:
    """S21: 행정 양 끝과 원위치가 정답 행정 길이의 5% 안."""
    o = _plain(out)
    tlo, thi = truth["range"]
    tl = max(thi - tlo, 1e-9)
    lo, hi = o["range"]
    return 1.0 if (abs(lo - tlo) <= 0.05 * tl and abs(hi - thi) <= 0.05 * tl
                   and abs(o.get("home", 0.0) - truth.get("home", 0.0)) <= 0.05 * tl) else 0.0


def scale_close(out, truth) -> float:
    """S04: 단위가 같고 뷰별 축척이 0.1% 안."""
    o = _plain(out)
    if o.get("unit") != truth.get("unit") or set(o["view_scales"]) != set(truth["view_scales"]):
        return 0.0
    return 1.0 if all(abs(o["view_scales"][k] - v) <= 1e-3 * max(v, 1e-9)
                      for k, v in truth["view_scales"].items()) else 0.0


def pairs_bbox(out, truth, pred_bbox: dict, truth_bbox: dict) -> float:
    """S03: 형상 묶음 id 대신 묶음 영역으로 짝을 비교(정답은 유닛 키, 규칙은 형상 id를 씀)."""
    o = _plain(out)

    def key(p, bb, is_truth):
        a = bb.get((p["view_a"], p["group_a"]) if is_truth else p["group_a"])
        c = bb.get((p["view_b"], p["group_b"]) if is_truth else p["group_b"])
        if a is None or c is None:
            return None
        return (p["view_a"], tuple(round(x, 1) for x in a), p["view_b"], tuple(round(x, 1) for x in c))
    pk = [key(p, pred_bbox, False) for p in o.get("pairs", [])]
    tk = [key(t, truth_bbox, True) for t in truth.get("pairs", [])]
    return set_f1([k for k in pk if k], [k for k in tk if k])


def refs_match(out, truth) -> float:
    o = _plain(out)
    k = lambda r: (r["source_sheet"], r["marker"], r.get("target_sheet"))
    return set_f1([k(r) for r in o.get("refs", [])], [k(r) for r in truth.get("refs", [])])


_BY_SITE = {
    "S01": exact, "S02": views_match, "S04": scale_close, "S05": exact, "S06": field_ratio, "S07": units_match,
    "S09": bom_cells, "S10": list_f1("links"), "S11": refs_match, "S12": groups_match, "S13": shape_close,
    "S14": list_f1("links"), "S15": exact, "S16": values_tol(0.02), "S17": frame_tol(0.5),
    "S18": position_tol(5.0), "S19": exact, "S20": joint, "S21": stroke_ends,
}


def by_site(site_id: str):
    return _BY_SITE.get(site_id, exact)


def score_labeled(site: str, pred, truth: dict, lab: dict, scope: str, ctx: dict | None = None) -> float:
    """정답 레이블(labels.json 형식) 기준 자리 점수. S03은 뷰 그룹 bbox(ctx["view_groups"]), S18은 난이도별 허용 오차."""
    if pred is None:
        return 0.0
    if site == "S03":
        units = lab["sites"]["S07"][scope]["units"]
        tb = {(v, u["unit_key"]): bb for u in units for v, bb in u["view_bbox"].items()}
        gb = {x["gid"]: x["bbox"] for lst in (ctx or {}).get("view_groups", {}).values() for x in lst}
        return pairs_bbox(pred, truth, pred_bbox=gb, truth_bbox=tb)
    if site == "S18":
        tol = 5.0 if (lab.get("meta") or {}).get("difficulty", "d0") == "d0" else 10.0
        return position_tol(tol)(pred, truth)
    return by_site(site)(pred, truth)
