"""S5 투영 대조와 치수 재측정(계획서 09 4.4·T2).

모델 솔리드를 도면의 정투상 뷰마다 HLR로 투영해 뷰 국소 좌표(외곽 왼쪽 아래 = 0,0, mm)로 옮기고,
도면에서 읽은 같은 뷰의 선(보이는 선·숨은선)과 길이 단위로 겹침을 잰다. 선을 자른 위치가 달라도 같은 선이면 겹친다.
치수는 도면의 치수 연결 결과(D 번호)를 모델 투영에서 다시 잰다.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from ..read import geom as RG

ROLES = ("outline", "hidden")
ROLE_KO = {"outline": "보이는 선", "hidden": "숨은선"}


# ---- 모델 투영 ------------------------------------------------------------------------------------------
def model_views(shape, views: List[str]) -> Dict[str, dict]:
    """솔리드(외곽 최소점 = 원점) → 뷰별 {merged: {outline, hidden}, extent}."""
    from ..cad.hlr import item_bbox, project_clean, shift
    from ..testset.gen import read_truth, view_items
    out = {}
    for n in views:
        it, (x0, y0) = view_items(shape, n, with_offset=True)
        rt = read_truth(it["visible"], it["hidden"])
        bb = item_bbox(it["visible"] + it["hidden"]) if (it["visible"] or it["hidden"]) else [0, 0, 0, 0]
        # 접선 모서리(둥근 면이 이어지는 곳): 도면 CAD가 그리기도 하고 안 그리기도 한다 → 도면 선을 덮는 데만 쓴다
        try:
            tv = shift(project_clean(shape, n, tangent=True)["visible"], -x0, -y0)
            tan = read_truth(tv, [])["merged"].get("outline", [])
        except Exception:   # noqa: BLE001 - 보조 정보, 없으면 빈 채로
            tan = []
        out[n] = {"merged": {r: rt["merged"].get(r, []) for r in ROLES}, "tangent": tan,
                  "extent": [bb[2] - bb[0], bb[3] - bb[1]]}
    return out


# ---- 거리·길이 ------------------------------------------------------------------------------------------
def _seg_len(s: dict) -> float:
    if s["type"] == "line":
        p = s["p"]
        return math.hypot(p[2] - p[0], p[3] - p[1])
    if s["type"] == "circle":
        return 2 * math.pi * s["r"]
    span = (s["a1"] - s["a0"]) % 360.0 or 360.0
    return math.radians(span) * s["r"]


def _samples(s: dict, step: float) -> List[Tuple[float, float]]:
    n = max(2, min(200, int(math.ceil(_seg_len(s) / max(step, 1e-6))) + 1))
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        return [(x0 + (x1 - x0) * i / (n - 1), y0 + (y1 - y0) * i / (n - 1)) for i in range(n)]
    cx, cy = s["c"]
    a0 = 0.0 if s["type"] == "circle" else s["a0"]
    span = 360.0 if s["type"] == "circle" else ((s["a1"] - s["a0"]) % 360.0 or 360.0)
    return [(cx + s["r"] * math.cos(math.radians(a0 + span * i / (n - 1))),
             cy + s["r"] * math.sin(math.radians(a0 + span * i / (n - 1)))) for i in range(n)]


def _dist(q: Tuple[float, float], s: dict) -> float:
    if s["type"] == "line":
        x0, y0, x1, y1 = s["p"]
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((q[0] - x0) * dx + (q[1] - y0) * dy) / L2))
        return math.hypot(q[0] - (x0 + t * dx), q[1] - (y0 + t * dy))
    cx, cy = s["c"]
    d = math.hypot(q[0] - cx, q[1] - cy)
    if s["type"] == "circle":
        return abs(d - s["r"])
    a = math.degrees(math.atan2(q[1] - cy, q[0] - cx)) % 360.0
    if RG._in_arc(s, a, 1e-6) is not None:
        return abs(d - s["r"])
    ends = [RG.arc_point(s, s["a0"]), RG.arc_point(s, s["a1"])]
    return min(math.hypot(q[0] - e[0], q[1] - e[1]) for e in ends)


def coverage(a: List[dict], b: List[dict], tol: float) -> Tuple[float, float, List[dict]]:
    """a의 길이 중 b 위(거리 ≤ tol)에 놓인 비율. (덮인 길이, 전체 길이, 덮이지 않은 조각)."""
    tot = cov = 0.0
    miss = []
    step = max(tol * 2, 0.5)
    for s in a:
        L = _seg_len(s)
        pts = _samples(s, step)
        ok = [any(_dist(q, t) <= tol for t in b) for q in pts]
        frac = sum(ok) / len(ok)
        tot += L
        cov += L * frac
        if frac < 0.98:
            miss.append({"seg": s, "frac": round(frac, 3), "len": round(L, 3)})
    return cov, tot, miss


def _where(s: dict) -> str:
    if s["type"] == "line":
        p = [round(x, 2) for x in s["p"]]
        return f"선 ({p[0]}, {p[1]})–({p[2]}, {p[3]})"
    c = [round(x, 2) for x in s["c"]]
    return f"{'원' if s['type'] == 'circle' else '호'} 중심 ({c[0]}, {c[1]}) 반지름 {round(s['r'], 3)}"


# ---- 치수 재측정 ----------------------------------------------------------------------------------------
def _verts(m: Dict[str, List[dict]]) -> List[Tuple[float, float]]:
    out = []
    for role in ROLES:
        for s in m.get(role, []):
            if s["type"] == "line":
                out += [(s["p"][0], s["p"][1]), (s["p"][2], s["p"][3])]
            else:
                out.append(tuple(s["c"]))
                for q in (0.0, 90.0, 180.0, 270.0):
                    if s["type"] == "circle" or RG._in_arc(s, q, 1e-6) is not None:
                        out.append(RG.arc_point(s, q))
                if s["type"] == "arc":
                    out += [RG.arc_point(s, s["a0"]), RG.arc_point(s, s["a1"])]
    return out


def recheck_dims(dims: List[dict], mv: Dict[str, dict], tol_of) -> List[dict]:
    """도면 치수(연결된 것)를 모델 투영에서 다시 잼. 행: {id, view, kind, value, model, ok, why}."""
    rows = []
    for d in dims:
        lk = d.get("link") or {}
        row = {"id": d["id"], "view": d["view"], "kind": lk.get("type") or d["kind"], "value": d["value"],
               "model": None, "ok": None, "why": ""}
        m = mv.get(d["view"])
        if not lk.get("ok") or m is None:
            row["why"] = "not_linked" if not lk.get("ok") else "no_view"
            rows.append(row)
            continue
        tol = tol_of(d["view"])
        segs = [s for r in ROLES for s in m["merged"].get(r, [])]
        if lk["type"] in ("circle", "arc"):
            want = d["value"] / 2 if lk["type"] == "circle" and d["kind"] != "radius" else d["value"]
            c = lk.get("c")
            cand = [s for s in segs if s["type"] in ("circle", "arc") and
                    (c is None or math.hypot(s["c"][0] - c[0], s["c"][1] - c[1]) <= tol * 3)]
            best = min(cand, key=lambda s: abs(s["r"] - want), default=None)
            row["model"] = None if best is None else round(best["r"] * (2 if want == d["value"] / 2 and
                                                                        lk["type"] == "circle" else 1), 4)
            row["ok"] = best is not None and abs(best["r"] - want) <= tol
            row["why"] = "" if row["ok"] else ("no_circle" if best is None else "value")
        elif lk["type"] == "span" and lk.get("a") and lk.get("b") and lk.get("axis") in ("u", "v"):
            k = 0 if lk["axis"] == "u" else 1
            a, b = lk["a"][k], lk["b"][k]
            sign = 1.0 if b >= a else -1.0
            vs = _verts(m["merged"])
            qa = min((v[k] for v in vs), key=lambda x: abs(x - a), default=None)
            qb = min((v[k] for v in vs), key=lambda x: abs(x - (a + sign * d["value"])), default=None)
            if qa is None or qb is None:
                row.update(ok=False, why="no_vertex")
            else:
                row["model"] = round(abs(qb - qa), 4)
                row["ok"] = abs(qa - a) <= tol and abs(abs(qb - qa) - d["value"]) <= tol
                row["why"] = "" if row["ok"] else "value"
                if not row["ok"] and d.get("override") and abs(d.get("measured", -1) - d["value"]) > tol:
                    qm = min((v[k] for v in vs), key=lambda x: abs(x - (a + sign * d["measured"])), default=None)
                    if qm is not None and abs(abs(qm - qa) - d["measured"]) <= tol:
                        # 덮어쓴 치수 문자와 도면 형상이 서로 다름: 모델은 형상을 따름 → 사람 확인(실패 아님)
                        row.update(ok=True, why="override_conflict", model=round(abs(qm - qa), 4))
        else:
            row["why"] = "unchecked"
        rows.append(row)
    return rows


# ---- 대조 ---------------------------------------------------------------------------------------------
def verify(part: dict, shape, max_notes: int = 12) -> dict:
    """part: read.run 결과의 부품 항목(summary·geom). shape: 모델 솔리드(외곽 최소점 = 원점).

    반환 verify.json: pass, score(0~1), views(뷰·역할별 재현·정밀), dims(재측정 표), notes(LLM에 돌려줄 문장)."""
    from ..read.pre import ORTHO
    sm = part["summary"]
    ext = {v["name"]: v["extent"] for v in sm["views"]}
    names = [n for n in ext if n in ORTHO and n in part["geom"]]
    mv = model_views(shape, names)

    def tol_of(n):
        e = ext.get(n) or [1, 1]
        return max(0.05, 0.002 * max(e))
    views, notes = {}, []
    ok_all = True
    scores = []
    # 부품 전체에 숨은선이 하나도 없으면 도면이 숨은선을 생략한 것(작도 관습) → 모델 숨은선은 정밀도에서 뺀다
    hidden_omitted = not any(part["geom"][n]["merged"].get("hidden") for n in names)
    for n in names:
        dm = part["geom"][n]["merged"]
        cm = mv[n]["merged"]
        tol = tol_of(n)
        vrow = {"extent_drawing": [round(x, 3) for x in ext[n]], "extent_model": [round(x, 3) for x in mv[n]["extent"]]}
        for r in ROLES:
            d, c = dm.get(r, []), cm.get(r, [])
            cd, td, miss = coverage(d, c + (mv[n].get("tangent", []) if r == "outline" else []), tol)
            cc, tc, extra = coverage(c, d, tol)
            rec = 1.0 if td <= 0 else cd / td
            prec = 1.0 if tc <= 0 else cc / tc
            omitted = r == "hidden" and hidden_omitted and bool(c)
            if omitted:
                prec, extra = 1.0, []
            vrow[r] = {"recall": round(rec, 4), "precision": round(prec, 4), "missing": len(miss), "extra": len(extra)}
            if omitted:
                vrow[r]["omitted_in_drawing"] = True
            scores.append((rec + prec) / 2)
            if rec < 0.99 or prec < 0.99:
                ok_all = False
            other = cm.get("hidden" if r == "outline" else "outline", [])
            for x in sorted(miss, key=lambda x: -x["len"]):
                swap = coverage([x["seg"]], other, tol)
                kind = "역할 다름" if swap[1] > 0 and swap[0] / swap[1] > 0.9 else "없음"
                tail = (f"모델에서는 {ROLE_KO['hidden' if r == 'outline' else 'outline']}으로 나옴"
                        if kind == "역할 다름" else "모델 투영에 없음")
                notes.append({"kind": "missing", "view": n, "role": r, "len": x["len"],
                              "text": f"{n} 뷰: 도면의 {ROLE_KO[r]} {_where(x['seg'])}가 {tail}"})
            for x in sorted(extra, key=lambda x: -x["len"]):
                notes.append({"kind": "extra", "view": n, "role": r, "len": x["len"],
                              "text": f"{n} 뷰: 모델의 {ROLE_KO[r]} {_where(x['seg'])}가 도면에 없음"})
        de = [abs(a - b) for a, b in zip(ext[n], mv[n]["extent"])]
        if max(de) > tol_of(n):
            ok_all = False
            notes.insert(0, {"kind": "extent", "view": n, "len": max(de),
                             "text": f"{n} 뷰 외곽 크기: 도면 {vrow['extent_drawing']} / 모델 {vrow['extent_model']}"})
        views[n] = vrow
    dims = recheck_dims(sm.get("dimensions", []), mv, tol_of)
    conflicts = [r for r in dims if r.get("why") == "override_conflict"]
    for r in conflicts:
        notes.append({"kind": "conflict", "view": r["view"], "len": 0,
                      "text": f"치수 {r['id']}({r['view']} 뷰): 치수 문자 {r['value']}와 도면 형상 {r['model']}이 다름(사람 확인)"})
    checked = [r for r in dims if r["ok"] is not None]
    bad = [r for r in checked if not r["ok"]]
    for r in bad:
        notes.insert(0, {"kind": "dim", "view": r["view"], "len": 0,
                         "text": f"치수 {r['id']}({r['view']} 뷰, {r['kind']}): 도면 {r['value']} / 모델 "
                                 f"{r['model'] if r['model'] is not None else '못 찾음'}"})
    geom_score = sum(scores) / len(scores) if scores else 0.0
    dim_score = 1.0 if not checked else (len(checked) - len(bad)) / len(checked)
    passed = ok_all and not bad and bool(names)
    return {"pass": passed, "score": round(0.7 * geom_score + 0.3 * dim_score, 4),
            "geom_score": round(geom_score, 4), "dims_ok": len(checked) - len(bad), "dims_checked": len(checked),
            "views": views, "dims": dims, "notes": [x["text"] for x in notes[:max_notes]],
            "conflicts": [r["id"] for r in conflicts],
            "n_notes": len(notes)}
