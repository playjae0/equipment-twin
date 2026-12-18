"""코드 선계산(계획서 09 11.1)과 S2 입력 요약 JSON(11.2), dwg 도우미 자료.

뷰 국소 좌표: 뷰 외곽(보이는 선·숨은선) 왼쪽 아래 = (0, 0), mm(뷰 축척으로 나눈 값).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from . import geom as G
from .sheet import box_in, ent_bbox

ORTHO = ("front", "top", "right", "left", "bottom", "back")
# 뷰 → 세계 축(국소 u, v가 각각 어느 축 크기인지)
WORLD_AXES = {"front": ("x", "z"), "back": ("x", "z"), "top": ("x", "y"), "bottom": ("x", "y"),
              "right": ("y", "z"), "left": ("y", "z")}


# ---- 좌표 -------------------------------------------------------------------------------------------
def to_local(s: dict, o: Tuple[float, float], k: float) -> dict:
    t = s["type"]
    out = {kk: s[kk] for kk in ("type", "a0", "a1", "ccw") if kk in s}
    out["ids"] = s.get("ids", [s["id"]] if "id" in s else [])
    if "role" in s:
        out["role"] = s["role"]
    if t == "line":
        x0, y0, x1, y1 = s["p"]
        out["p"] = [(x0 - o[0]) / k, (y0 - o[1]) / k, (x1 - o[0]) / k, (y1 - o[1]) / k]
    else:
        out["c"] = [(s["c"][0] - o[0]) / k, (s["c"][1] - o[1]) / k]
        out["r"] = s["r"] / k
    return out


def pt_local(p, o, k) -> List[float]:
    return [(p[0] - o[0]) / k, (p[1] - o[1]) / k]


def _r(x: float, n: int = 4) -> float:
    return round(x, n) + 0.0


def _seg_out(s: dict) -> dict:
    if s["type"] == "line":
        return {"type": "line", "p": [_r(x) for x in s["p"]]}
    out = {"type": s["type"], "c": [_r(x) for x in s["c"]], "r": _r(s["r"])}
    if s["type"] == "arc":
        out.update(a0=_r(s["a0"]), a1=_r(s["a1"]))
        if "ccw" in s:
            out["ccw"] = s["ccw"]
    return out


# ---- 뷰 기하 ------------------------------------------------------------------------------------------
def view_geometry(v: dict, tol: float) -> dict:
    """뷰 하나: 역할별로 합친 국소 기하, 닫힌 외형, 원, 중심선."""
    o, k = v["origin"], v["scale"]
    by = defaultdict(list)
    for e in v["ents"]:
        if e["type"] not in ("line", "arc", "circle"):
            continue
        role = e["role"] if e["role"] in ("hidden", "center", "phantom") else "outline"
        s = to_local({kk: e[kk] for kk in ("type", "p", "c", "r", "a0", "a1") if kk in e} | {"ids": [e["id"]]}, o, k)
        by[role].append(s)
    ltol = max(tol / k, 1e-6)
    merged = {role: G.merge(segs, ltol) for role, segs in by.items()}
    out = merged.get("outline", [])
    lps = G.loops(out, ltol) if out else []
    return {"merged": merged, "loops": lps, "tol": ltol,
            "circles": {role: [s for s in merged.get(role, []) if s["type"] == "circle"]
                        for role in ("outline", "hidden")},
            "axes": [s for s in merged.get("center", []) if s["type"] == "line"]}


def _const_lines(segs: List[dict], axis: str, val: float, tol: float) -> List[dict]:
    """국소 u(세로선) 또는 v(가로선)가 val인 선분."""
    out = []
    for s in segs:
        if s["type"] != "line":
            continue
        x0, y0, x1, y1 = s["p"]
        if axis == "u" and abs(x0 - x1) <= tol and abs((x0 + x1) / 2 - val) <= tol:
            out.append(s)
        elif axis == "v" and abs(y0 - y1) <= tol and abs((y0 + y1) / 2 - val) <= tol:
            out.append(s)
    return out


def circle_pairs(views: Dict[str, dict], align: List[dict], gv: Dict[str, dict]) -> List[dict]:
    """원 ↔ 정렬된 이웃 뷰의 평행선 두 줄(c ± r). 숨은선이면 구멍 후보, 보이는 선이면 보스·바깥 원통 후보."""
    out = []
    nb = defaultdict(list)
    for a in align:
        nb[a["a"]].append((a["b"], a["kind"]))
        nb[a["b"]].append((a["a"], a["kind"]))
    for vname, g in gv.items():
        if vname not in ORTHO:
            continue
        for role_c in ("outline", "hidden"):
            for ci, c in enumerate(g["circles"][role_c]):
                for other, kind in nb.get(vname, []):
                    if other not in gv or other not in ORTHO:
                        continue
                    og = gv[other]
                    tol = max(g["tol"], og["tol"]) * 50 + 1e-3 * c["r"]
                    axis, val = ("u", c["c"][0]) if kind == "col" else ("v", c["c"][1])
                    for role in ("hidden", "outline"):
                        segs = og["merged"].get(role, [])
                        lo = _const_lines(segs, axis, val - c["r"], tol)
                        hi = _const_lines(segs, axis, val + c["r"], tol)
                        if lo and hi:
                            ax = _const_lines(og["merged"].get("center", []), axis, val, tol)
                            out.append({"view": vname, "circle": c, "circle_role": role_c, "partner": other,
                                        "line_role": role, "kind": "hole" if role == "hidden" else "boss",
                                        "axis_line": bool(ax),
                                        "ids": sorted(set(c["ids"] + [i for s in lo + hi for i in s["ids"]]))})
                            break
    return out


# ---- 치수 연결 ---------------------------------------------------------------------------------------
def link_dims(vname: str, v: dict, g: dict) -> List[dict]:
    o, k = v["origin"], v["scale"]
    ext = v["extent"]
    tol = max(g["tol"] * 50, 1e-3 * max(ext))
    out = []
    circles = g["circles"]["outline"] + g["circles"]["hidden"]
    arcs = [s for role in ("outline", "hidden") for s in g["merged"].get(role, []) if s["type"] == "arc"]
    verts = []
    for role in ("outline", "hidden"):
        for s in g["merged"].get(role, []):
            if s["type"] == "line":
                verts += [(s["p"][0], s["p"][1]), (s["p"][2], s["p"][3])]
                continue
            verts.append(tuple(s["c"]))
            for q in (0.0, 90.0, 180.0, 270.0):
                if s["type"] == "circle" or G._in_arc(s, q, 1e-6) is not None:
                    verts.append(G.arc_point(s, q))
            if s["type"] == "arc":
                verts += [G.arc_point(s, s["a0"]), G.arc_point(s, s["a1"])]
    for d in v.get("dims", []):
        pref = d["prefix"]["kind"]
        meas = d["measured"]
        rec = {"dim": d, "view": vname, "type": None, "target": None, "ok": False, "why": ""}
        if d["dimtype"] in ("diameter", "radius") or pref in ("dia", "radius", "thread"):
            want_r = meas / 2 if (d["dimtype"] == "diameter" or pref in ("dia", "thread")) else meas
            cen = pt_local(d["center"], o, k) if "center" in d else None
            pool = circles + (arcs if d["dimtype"] == "radius" or pref == "radius" else [])
            best = None
            for c in pool:
                if abs(c["r"] - want_r) > tol:
                    continue
                dc = math.hypot(c["c"][0] - cen[0], c["c"][1] - cen[1]) if cen else 0.0
                if cen and dc > tol * 5:
                    continue
                if best is None or dc < best[0]:
                    best = (dc, c)
            rec["type"] = "circle" if (d["dimtype"] == "diameter" or pref in ("dia", "thread")) else "arc"
            if best:
                c = best[1]
                rec.update(target={"c": [_r(x) for x in c["c"]], "r": _r(c["r"]), "ids": c["ids"]}, ok=True)
                cnt = d["prefix"]["count"]
                if cnt > 1:
                    same = [x for x in pool if abs(x["r"] - c["r"]) <= tol]
                    rec["count_ok"] = len(same) == cnt
            else:
                rec["why"] = "no_circle"
        elif d["dimtype"] in ("linear", "aligned"):
            pts = [pt_local(p, o, k) for p in (d["defpoints"].get("defpoint2"), d["defpoints"].get("defpoint3")) if p]
            if len(pts) == 2:
                a = math.radians(d.get("angle", 0.0))
                axis = "u" if abs(math.cos(a)) > 0.99 else ("v" if abs(math.sin(a)) > 0.99 else "other")
                snaps = []
                for p in pts:
                    if axis == "other":
                        pool = [q for q in verts if math.hypot(q[0] - p[0], q[1] - p[1]) <= tol * 5]
                    else:
                        k_ = 0 if axis == "u" else 1
                        pool = [q for q in verts if abs(q[k_] - p[k_]) <= tol]
                    q = min(pool, key=lambda q: math.hypot(q[0] - p[0], q[1] - p[1]), default=None)
                    snaps.append(q)
                rec["type"] = "span"
                span = None
                if axis == "u" and abs(abs(pts[1][0] - pts[0][0]) - ext[0]) <= tol and \
                        min(pts[0][0], pts[1][0]) <= tol:
                    span = "extent_u"
                elif axis == "v" and abs(abs(pts[1][1] - pts[0][1]) - ext[1]) <= tol and \
                        min(pts[0][1], pts[1][1]) <= tol:
                    span = "extent_v"
                rec.update(target={"axis": axis, "span": span, "a": [_r(x) for x in snaps[0]] if snaps[0] else None,
                                   "b": [_r(x) for x in snaps[1]] if snaps[1] else None},
                           ok=bool(snaps[0] and snaps[1]))
                if not rec["ok"]:
                    rec["why"] = "no_vertex"
        else:
            rec["type"] = d["dimtype"]
            rec["ok"] = True
        out.append(rec)
    return out


# ---- 일관성 -------------------------------------------------------------------------------------------
def world_size(views: Dict[str, dict]) -> Tuple[List[float], Dict[str, List[Tuple[str, float]]]]:
    per = defaultdict(list)
    for name, v in views.items():
        if name not in WORLD_AXES:
            continue
        au, av = WORLD_AXES[name]
        per[au].append((name, v["extent"][0]))
        per[av].append((name, v["extent"][1]))
    size = []
    for ax in "xyz":
        vals = sorted(x for _, x in per.get(ax, []))
        size.append(vals[len(vals) // 2] if vals else 0.0)
    return size, per


def consistency(sheet: dict, part: dict, per, dims_linked) -> List[dict]:
    w = []
    for ax, lst in per.items():
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                (na, a), (nb, b) = lst[i], lst[j]
                if abs(a - b) > max(0.05, 0.002 * max(a, b)):
                    w.append({"code": "extent_mismatch", "axis": ax, "views": [na, nb], "values": [_r(a), _r(b)]})
    for r in dims_linked:
        d = r["dim"]
        if d["override"] is not None and abs(d["value"] - d["measured"]) > max(1e-3, 1e-4 * abs(d["measured"])):
            w.append({"code": "dim_override", "view": r["view"], "shown": d["shown"], "measured": _r(d["measured"])})
        if not r["ok"]:
            w.append({"code": "dim_target_missing", "view": r["view"], "shown": d["shown"], "why": r["why"]})
        if r.get("count_ok") is False:
            w.append({"code": "count_mismatch", "view": r["view"], "shown": d["shown"]})
    ev = sheet.get("method_evidence", {})
    if ev.get("symbol") and ev.get("text") and ev["symbol"] != ev["text"]:
        w.append({"code": "projection_disagree", "symbol": ev["symbol"], "text": ev["text"]})
    return w


# ---- 부품 요약 -----------------------------------------------------------------------------------------
def analyse_part(sheet: dict, part: dict, tol: float, s0_meta: dict) -> dict:
    views = part["views"]
    gv = {n: view_geometry(v, tol) for n, v in views.items()}
    align = sheet["align"].get(part["id"], [])
    pairs = circle_pairs(views, align, gv)
    linked = []
    for n, v in views.items():
        if v["kind"] == "view":
            linked += link_dims(n, v, gv[n])
    ortho = {n: v for n, v in views.items() if n in ORTHO}
    size, per = world_size(ortho)
    warns = consistency(sheet, part, per, linked)
    # 번호
    L, C, A, D = {}, {}, {}, {}
    loops_out, circ_out, axes_out = {}, {}, {}
    for n in views:
        g = gv[n]
        if n not in ORTHO:
            continue
        base = len(L)
        for lp in g["loops"]:
            lid = f"L{base + lp['id'] + 1}"
            L[lid] = {"view": n, "segs": [_seg_out(s) for s in lp["segs"]]}
            loops_out[lid] = {"view": n, "kind": lp["kind"], "area": _r(lp["area"], 3), "n_segs": len(lp["segs"]),
                              "parent": None if lp["parent"] is None else f"L{base + lp['parent'] + 1}",
                              "in_outer": None if lp["in_outer"] is None else f"L{base + lp['in_outer'] + 1}",
                              "bbox": [_r(x) for x in lp["bbox"]]}
        for role in ("outline", "hidden"):
            for c in g["circles"][role]:
                cid = f"C{len(C) + 1}"
                C[cid] = {"view": n, "c": [_r(x) for x in c["c"]], "r": _r(c["r"])}
                circ_out[cid] = dict(C[cid], role="visible" if role == "outline" else "hidden")
                c["_cid"] = cid
        for a in g["axes"]:
            aid = f"A{len(A) + 1}"
            axes_out[aid] = {"view": n, "p": [_r(x) for x in a["p"]]}
    dims_out = []
    for r in linked:
        d = r["dim"]
        did = f"D{len(D) + 1}"
        D[did] = {"value": _r(d["value"], 6)}
        tgt = r["target"]
        if tgt and "ids" in tgt:
            tgt = {kk: vv for kk, vv in tgt.items() if kk != "ids"}
            for cid, c in C.items():
                if c["view"] == r["view"] and c["c"] == tgt["c"] and c["r"] == tgt["r"]:
                    tgt["circle"] = cid
                    break
        dims_out.append({"id": did, "view": r["view"], "kind": d["dimtype"], "measured": _r(d["measured"], 6),
                         "value": _r(d["value"], 6), "shown": d["shown"], "prefix": d["prefix"]["kind"],
                         "count": d["prefix"]["count"], "override": d["override"] is not None,
                         "link": {"type": r["type"], "ok": r["ok"], **(tgt or {})}})
    cands = []
    for p in pairs:
        cands.append({"kind": p["kind"], "view": p["view"], "circle": p["circle"].get("_cid"),
                      "partner": p["partner"], "line_role": "hidden" if p["line_role"] == "hidden" else "visible",
                      "axis_line": p["axis_line"], "r": _r(p["circle"]["r"])})
    roles = defaultdict(Counter)
    for v in views.values():
        for e in v["ents"]:
            roles[e["role"]][e["why"]] += 1
    vlist = []
    for n, v in views.items():
        vlist.append({"name": n, "kind": v["kind"], "extent": [_r(x) for x in v["extent"]], "scale": _r(v["scale"], 6),
                      "scale_why": v["scale_why"], "label": v["label"],
                      "aligned_with": sorted({a["b"] if a["a"] == n else a["a"] for a in align if n in (a["a"], a["b"])}),
                      "n_visible": len(gv[n]["merged"].get("outline", [])),
                      "n_hidden": len(gv[n]["merged"].get("hidden", []))})
    hatch = {}
    for n, v in views.items():
        if v["kind"] == "section":
            hatch[n] = {"view": n}
    summary = {
        "part": part["id"], "sheet": sheet["id"],
        "sheet_info": {"units": s0_meta.get("units", 0), "scale_title": sheet.get("scale_title"),
                       "title_text": sheet.get("title_text", []), "notes": sheet.get("notes", [])},
        "projection": {"method": sheet["method"], "evidence": sheet.get("method_evidence", {})},
        "size": [_r(x) for x in size],
        "views": vlist,
        "align": align,
        "line_roles": {k: dict(v) for k, v in roles.items()},
        "loops": loops_out, "circles": circ_out, "axes": axes_out, "hatch": hatch,
        "dimensions": dims_out,
        "callouts": [d["shown"] for d in dims_out if d["prefix"] in ("thread", "chamfer")],
        "sections": [n for n, v in views.items() if v["kind"] in ("section", "detail")],
        "parts": part.get("bom", []), "balloons": part.get("balloons", []),
        "candidates": cands, "consistency": warns,
    }
    dwg = {"size": [_r(x) for x in size],
           "views": {n: {"w": _r(v["extent"][0]), "h": _r(v["extent"][1])} for n, v in ortho.items()},
           "profiles": L, "dims": D, "circles": C}
    return {"summary": summary, "dwg": dwg, "geom": gv}


def attach_balloons(sheet: dict, touch: float) -> None:
    """풍선 지시선 끝 → 부품·뷰, 풍선 번호 → 부품표 행."""
    bom = {r.get("no", "").strip(): r for r in sheet.get("bom", [])}
    for b in sheet.get("balloons", []):
        tip = b["tip"]
        hit = None
        for p in sheet["parts"]:
            for n, v in p["views"].items():
                if box_in((tip[0], tip[1], tip[0], tip[1]), tuple(v["box"]), touch):
                    hit = (p, n)
                    break
            if hit:
                break
        rec = {"label": b["label"], "part": hit[0]["id"] if hit else None, "view": hit[1] if hit else None,
               "bom": bom.get(b["label"])}
        b["link"] = rec
        if hit:
            hit[0].setdefault("balloons", []).append(rec)
            if rec["bom"]:
                hit[0].setdefault("bom", []).append(rec["bom"])


def sheet_texts(sheet: dict, texts: List[dict], tol: float) -> None:
    title, notes = [], []
    tboxes = [tuple(r["box"]) for r in sheet["regions"] if r["kind"] == "title"]
    for t in texts:
        b = ent_bbox(t)
        if any(box_in(b, tb, tol) for tb in tboxes):
            title.append(t["text"])
    sheet["title_text"] = title
    sheet["notes"] = notes
