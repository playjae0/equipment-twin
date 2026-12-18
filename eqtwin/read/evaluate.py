"""도면 읽기 채점: 합성 시험 세트(answer.json)와 읽기 결과를 항목별로 비교한다.

항목(모두 시트 단위 통과/실패, 목표 100%):
  borders 도곽 수, parts 부품 수·짝, views 뷰 이름·종류, scale 축척·외형 크기(1%), circles 보이는 원,
  hidden 숨은 원, merged 합친 선 수, loops 닫힌 외형 수, dims 치수 값·측정값·덮어쓰기,
  links 치수↔형상 연결, method 투영법, align 뷰 정렬 쌍, pairs 원↔선 짝(재현율), pair_kind 구멍/보스 판정,
  balloons 풍선↔부품표, warnings 예상 경고(오경고 0), summary 요약 JSON, crops 크롭 PNG.
"""
from __future__ import annotations

import json
import math
import tempfile
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from . import crop as CR
from . import run as RN

GATES = ("borders", "parts", "views", "scale", "circles", "hidden", "merged", "loops", "dims", "links", "method",
         "align", "pairs", "pair_kind", "balloons", "warnings", "summary", "crops")
ORTHO = ("front", "top", "right", "left", "bottom", "back")


def _iou(a, b) -> float:
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _near(a, b, tol) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _circ_match(want: List[dict], got: List[dict], tol: float = 1e-3) -> bool:
    if len(want) != len(got):
        return False
    used = set()
    for w in want:
        k = next((i for i, g in enumerate(got) if i not in used and abs(g["r"] - w["r"]) <= tol * max(1, w["r"])
                  and _near(g["c"], w["c"], tol * max(1, w["r"]) * 10)), None)
        if k is None:
            return False
        used.add(k)
    return True


def _match_parts(ans_parts: List[dict], res: dict) -> Dict[int, dict]:
    """정답 부품 → 읽은 부품(정면도 상자 겹침이 가장 큰 것)."""
    out = {}
    for i, ap in enumerate(ans_parts):
        fb = ap["view_boxes"]["front"]
        best, bi = None, 0.0
        for p in res["parts"]:
            v = p["views"].get("front")
            if v is None:
                continue
            s = _iou(fb, v["box"])
            if s > bi:
                best, bi = p, s
        if best is not None and bi >= 0.5:
            out[i] = best
    return out


def score_sheet(dxf: Path, ans: dict, crop_dir: Optional[Path] = None) -> dict:
    res = RN.read_file(dxf)
    g: Dict[str, bool] = {}
    why: Dict[str, List[str]] = {k: [] for k in GATES}
    borders = {tuple(p["border"]) for p in ans["parts"]}
    g["borders"] = len(res["s1"]["sheets"]) == len(borders)
    if not g["borders"]:
        why["borders"].append(f"{len(res['s1']['sheets'])}≠{len(borders)}")
    mp = _match_parts(ans["parts"], res)
    g["parts"] = len(mp) == len(ans["parts"]) == len(res["parts"])
    if not g["parts"]:
        why["parts"].append(f"matched {len(mp)}/{len(ans['parts'])}, read {len(res['parts'])}")
    for k in GATES[2:]:
        g.setdefault(k, True)
    sheet_of = {s["id"]: s for s in res["s1"]["sheets"]}
    for i, ap in enumerate(ans["parts"]):
        rp = mp.get(i)
        tag = ap["name"]
        if rp is None:
            for k in GATES[2:]:
                g[k] = False
            continue
        sm = rp["summary"]
        rv = {v["name"]: v for v in sm["views"]}
        # 뷰 이름·종류
        want_o = sorted(n for n, v in ap["views"].items() if v["kind"] == "ortho")
        got_o = sorted(n for n, v in rv.items() if v["kind"] == "view")
        want_k = sorted(v["kind"] for v in ap["views"].values() if v["kind"] != "ortho")
        got_k = sorted(v["kind"] for v in rv.values() if v["kind"] != "view")
        if want_o != got_o or want_k != got_k:
            g["views"] = False
            why["views"].append(f"{tag}: {got_o}{got_k} ≠ {want_o}{want_k}")
        circ = sm["circles"]
        loops = Counter(l["view"] for l in sm["loops"].values())
        for n in want_o:
            if n not in rv:
                continue
            av, r = ap["views"][n], rv[n]
            if abs(r["scale"] - av["scale"]) > 1e-6 or not all(
                    abs(x - y) <= 0.01 * max(y, 1e-6) for x, y in zip(r["extent"], av["extent"])):
                g["scale"] = False
                why["scale"].append(f"{tag}.{n}: {r['scale']} {r['extent']} ≠ {av['scale']} {av['extent']}")
            vis = [c for c in circ.values() if c["view"] == n and c["role"] == "visible"]
            hid = [c for c in circ.values() if c["view"] == n and c["role"] == "hidden"]
            if not _circ_match(av["circles"], vis):
                g["circles"] = False
                why["circles"].append(f"{tag}.{n}: {len(vis)}≠{len(av['circles'])}")
            if not _circ_match(av["read"]["hidden_circles"], hid):
                g["hidden"] = False
                why["hidden"].append(f"{tag}.{n}: {len(hid)}≠{len(av['read']['hidden_circles'])}")
            if (r["n_visible"], r["n_hidden"]) != (av["read"]["n_visible"], av["read"]["n_hidden"]):
                g["merged"] = False
                why["merged"].append(f"{tag}.{n}: {r['n_visible']}/{r['n_hidden']} ≠ "
                                     f"{av['read']['n_visible']}/{av['read']['n_hidden']}")
            if loops.get(n, 0) != av["read"]["n_loops"]:
                g["loops"] = False
                why["loops"].append(f"{tag}.{n}: {loops.get(n, 0)}≠{av['read']['n_loops']}")
        # 치수
        dims = sm["dimensions"]
        want_d = Counter((d["view"], round(d["value"], 3), round(d["measured"], 3), bool(d["override"]))
                         for d in ap["dims"])
        got_d = Counter((d["view"], round(d["value"], 3), round(d["measured"], 3), bool(d["override"])) for d in dims)
        if want_d != got_d:
            g["dims"] = False
            why["dims"].append(f"{tag}: 빠짐 {list((want_d - got_d).elements())} 더함 {list((got_d - want_d).elements())}")
        for d in dims:
            lk = d["link"]
            ok = lk.get("ok")
            if d["kind"] in ("linear", "rotated", "aligned") and ok and lk.get("span") not in ("extent_u", "extent_v"):
                ok = False
            if d["kind"] in ("diameter", "radius") and ok and not lk.get("circle"):
                ok = False
            if not ok:
                g["links"] = False
                why["links"].append(f"{tag}.{d['view']} {d['shown']}: {lk}")
        # 투영법
        shp = sheet_of[rp["sheet"]]
        if shp["method"] != ap["method"]:
            g["method"] = False
            why["method"].append(f"{tag}: {shp['method']}≠{ap['method']}")
        # 정렬 쌍
        want_a = {(frozenset((a["a"], a["b"])), a["kind"]) for a in ap["align"]}
        got_a = {(frozenset((a["a"], a["b"])), a["kind"]) for a in sm["align"] if a["a"] in ORTHO and a["b"] in ORTHO}
        if want_a != got_a:
            g["align"] = False
            why["align"].append(f"{tag}: {sorted(map(str, got_a ^ want_a))}")
        # 원↔선 짝
        cands = []
        for c in sm["candidates"]:
            cc = circ.get(c["circle"], {})
            cands.append({**c, "c": cc.get("c"), "r": cc.get("r")})
        for w in ap["pairs"]:
            hit = next((c for c in cands if c["view"] == w["view"] and c["partner"] == w["partner"]
                        and c["line_role"] == w["line_role"] and c["c"] and abs(c["r"] - w["r"]) <= 1e-3
                        and _near(c["c"], w["c"], 1e-2)), None)
            if hit is None:
                g["pairs"] = False
                why["pairs"].append(f"{tag}.{w['view']} r{w['r']}→{w['partner']}")
            elif w["concave"] is not None and (hit["kind"] == "hole") != w["concave"]:
                g["pair_kind"] = False
                why["pair_kind"].append(f"{tag}.{w['view']} r{w['r']}: {hit['kind']} concave={w['concave']}")
        # 풍선
        if ap.get("balloon"):
            b = ap["balloon"]
            got = [x for x in sm["balloons"] if x.get("label") == b["label"]]
            if not got or got[0].get("view") != b["view"] or not got[0].get("bom") \
                    or got[0]["bom"].get("name") != ap["name"].upper():
                g["balloons"] = False
                why["balloons"].append(f"{tag}: {got}")
        # 경고
        got_w = sorted({w["code"] for w in sm["consistency"]})
        if got_w != ap["warnings"]:
            g["warnings"] = False
            why["warnings"].append(f"{tag}: {got_w}≠{ap['warnings']}")
    # 요약·크롭
    try:
        with tempfile.TemporaryDirectory() as td:
            files = RN.write(res, td)
            g["summary"] = all(Path(f).stat().st_size > 2 for f in files.values()) and bool(res["parts"])
            cdir = Path(crop_dir) if crop_dir else Path(td) / "crops"
            crops = CR.write_crops(res, cdir)
            g["crops"] = all(len(v) == len(p["views"]) for v, p in zip(crops.values(), res["parts"])) \
                and all(Path(f).stat().st_size > 100 for v in crops.values() for f in v)
    except Exception as e:  # noqa: BLE001 - 채점은 실패를 기록하고 계속
        g["summary"] = g["crops"] = False
        why["summary"].append(repr(e))
    return {"sheet": ans["sheet"], "gates": g, "why": {k: v for k, v in why.items() if v}}


def evaluate(ts_dir, crop_dir=None) -> dict:
    ts = Path(ts_dir)
    out = []
    for af in sorted(ts.glob("*.answer.json")):
        ans = json.loads(af.read_text(encoding="utf-8"))
        dxf = ts / (ans["sheet"] + ".dxf")
        try:
            out.append(score_sheet(dxf, ans, Path(crop_dir) / ans["sheet"] if crop_dir else None))
        except Exception as e:  # noqa: BLE001
            out.append({"sheet": ans["sheet"], "gates": {k: False for k in GATES}, "why": {"error": [repr(e)]}})
    n = len(out)
    rate = {k: (sum(1 for r in out if r["gates"].get(k)) / n if n else 0.0) for k in GATES}
    return {"n_sheets": n, "rate": rate, "all_pass": n > 0 and all(v == 1.0 for v in rate.values()),
            "sheets": out}


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="도면 읽기 채점(합성 시험 세트)")
    ap.add_argument("testset")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    r = evaluate(a.testset)
    txt = json.dumps(r, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
    for k, v in r["rate"].items():
        print(f"{k:10s} {v * 100:6.1f}%")
    return 0 if r["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
