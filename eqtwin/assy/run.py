"""조립(R29, T3·T4): 조립도 한 장 + 같은 폴더 부품도 → 부품 배치 → 설비→유닛→부품 노드 glb.

1. 폴더의 도면을 읽어 부품표와 풍선이 있는 장을 조립도, 나머지를 부품도로 본다.
2. 부품표 행 → 부품도: 표제란 도면번호, 파일 이름 = 도면번호, 파일 이름 = 품명, 표제란 글자 = 품명 순.
3. 부품 솔리드: models 폴더의 <도면 이름>/model.step(이전 model 결과·사람이 고친 코드) → 없으면 LLM으로 model →
   없으면 외곽 상자. 구매품은 purchased 폴더의 <도면번호 또는 품명>.step, 없으면 상자 + OUT_PURCHASED.
4. 배치: 풍선 뷰에서 부품 투영 꼭짓점과 조립도 꼭짓점을 맞대어 이동량 후보를 모으고(투표), 다른 뷰로 남은 축을
   정한 뒤, 부품 투영선이 조립도 선에 덮이는 비율로 고른다. 수량만큼 겹치지 않는 자리를 더 찾는다.
5. 상자: 풍선 끝을 품은 가장 작은 닫힌 외형 + 다른 뷰에서 같은 가로 범위의 외형으로 깊이.
선택 정보(도면번호·개정번호·부품도·구매품 STEP)가 없으면 비우고 경고(원칙 8).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..model import reasons as RS

DWG_RE = re.compile(r"(?:DWG\.?\s*NO\.?|DRAWING\s*NO\.?|도면\s*번호|도번)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9_\-./]*)", re.I)
REV_RE = re.compile(r"(?:\bREV\.?|\bREVISION|개정(?:번호)?)\s*[:：]?\s*([A-Za-z0-9]{1,4})\b", re.I)
ACCEPT = 0.9      # 덮임 비율 이상이면 실솔리드 배치
LOW = 0.6         # 이 아래면 상자
AXES = {"front": ("x", "z"), "top": ("x", "y"), "right": ("y", "z")}


def norm(s: str) -> str:
    return re.sub(r"[\s_\-./]+", "", str(s or "")).upper()


def title_info(sheet: dict) -> dict:
    """표제란 글자에서 도면번호·개정번호. 없으면 빈 값."""
    texts = [str(t) for t in (sheet.get("title_text") or [])]
    dwg = rev = ""
    for t in texts:
        m = DWG_RE.search(t)
        if m and not dwg:
            dwg = m.group(1)
        m = REV_RE.search(t)
        if m and not rev:
            rev = m.group(1)
    return {"dwg_no": dwg, "rev": rev, "title": texts[0] if texts else ""}


# ---- 기하 보조 ------------------------------------------------------------------------------------------
def _segs(merged: dict) -> List[dict]:
    return list(merged.get("outline", [])) + list(merged.get("hidden", []))


def _pts(segs: Sequence[dict]) -> List[Tuple[str, float, float]]:
    out = []
    for s in segs:
        if s["type"] == "line":
            p = s["p"]
            out += [("p", p[0], p[1]), ("p", p[2], p[3])]
        elif s["type"] == "circle":
            out.append(("c", s["c"][0], s["c"][1]))
        else:
            from ..read import geom as RG
            out += [("p",) + tuple(RG.arc_point(s, s["a0"])), ("p",) + tuple(RG.arc_point(s, s["a1"])),
                    ("c", s["c"][0], s["c"][1])]
    return out


def _shift(segs: Sequence[dict], du: float, dv: float) -> List[dict]:
    out = []
    for s in segs:
        t = dict(s)
        if s["type"] == "line":
            p = s["p"]
            t["p"] = [p[0] + du, p[1] + dv, p[2] + du, p[3] + dv]
        else:
            t["c"] = [s["c"][0] + du, s["c"][1] + dv]
        out.append(t)
    return out


def _cover(part_segs: Sequence[dict], dwg_segs: Sequence[dict], tol: float) -> float:
    from ..model.verify import coverage
    if not part_segs:
        return 0.0
    c, t, _ = coverage(list(part_segs), list(dwg_segs), tol)
    return 0.0 if t <= 0 else c / t


def _votes(P, D, q: float, ok: Callable[[float, float], bool]) -> Counter:
    grid: Dict[Tuple[str, int, int], List[Tuple[float, float]]] = defaultdict(list)
    for k, u, v in D:
        grid[(k, round(u / q), round(v / q))].append((u, v))
    votes: Counter = Counter()
    seen = set()
    for kd, ud, vd in D:
        for kp, up, vp in P:
            if kd != kp:
                continue
            du, dv = ud - up, vd - vp
            key = (round(du / q), round(dv / q))
            if (key, up, vp) in seen or not ok(du, dv):
                continue
            seen.add((key, up, vp))
            votes[key] += 1
    return votes


def _rot_z(shape, k: int):
    import cadquery as cq

    from ..cad import export as E
    if k % 4 == 0:
        return shape
    return E.to_origin(shape.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 90 * k))


class Matcher:
    """조립도 부품(읽기 결과 parts 하나)의 뷰 기하에 부품 솔리드를 맞춘다. 좌표는 조립 외곽 최소점 기준(mm)."""

    def __init__(self, apart: dict):
        self.ap = apart
        g = apart["geom"]
        self.views = [v for v in ("front", "top", "right") if v in g]
        self.dwg = {v: _segs(g[v]["merged"]) for v in self.views}
        self.dpts = {v: _pts(self.dwg[v]) for v in self.views}
        ext = {v["name"]: v["extent"] for v in apart["summary"]["views"]}
        fx, fz = ext.get("front", (0, 0))
        ty = ext.get("top", (0, 0))[1] if "top" in ext else (ext.get("right", (0, 0))[0])
        self.size = (fx, ty, fz)
        self.q = max(0.05, 0.002 * max(self.size))
        self.tol = max(0.05, 0.002 * max(self.size))

    def _proj(self, shape):
        from ..model.verify import model_views
        mv = model_views(shape, self.views)
        return {v: _segs(mv[v]["merged"]) for v in self.views}, {v: mv[v]["extent"] for v in self.views}

    def score(self, psegs: dict, corner: Tuple[float, float, float]) -> float:
        sc = []
        for v in self.views:
            a, b = AXES[v]
            du, dv = corner["xyz".index(a)], corner["xyz".index(b)]
            sc.append(_cover(_shift(psegs[v], du, dv), self.dwg[v], self.tol))
        return sum(sc) / len(sc) if sc else 0.0

    def candidates(self, psegs: dict, pext: dict, view: str, tip: Optional[Tuple[float, float]],
                   taken: Sequence[Sequence[float]], top_n: int = 12) -> List[Tuple[float, Tuple[float, float, float]]]:
        """(점수, 외곽 최소점) 후보, 점수 높은 순."""
        if view not in self.views:
            view = self.views[0]
        a, b = AXES[view]
        eu, ev = pext[view]
        q = self.q
        slack = max(2 * q, 0.02 * max(eu, ev))

        def ok(du, dv):
            if tip is None:
                return True
            return du - slack <= tip[0] <= du + eu + slack and dv - slack <= tip[1] <= dv + ev + slack
        prim = _votes(_pts(psegs[view]), self.dpts[view], q, ok).most_common(top_n)
        out = []
        third = ({"x", "y", "z"} - {a, b}).pop()
        for (ku, kv), _n in prim:
            du, dv = ku * q, kv * q
            known = {a: du, b: dv}
            tv: Counter = Counter()
            for w in self.views:
                if w == view:
                    continue
                wa, wb = AXES[w]
                if third not in (wa, wb):
                    continue
                fixed = wa if wa != third else wb
                if fixed not in known:
                    continue
                fi = 0 if fixed == wa else 1
                ti = 1 - fi
                for kd, *dp in self.dpts[w]:
                    for kp, *pp in _pts(psegs[w]):
                        if kd == kp and abs((dp[fi] - pp[fi]) - known[fixed]) <= q:
                            tv[round((dp[ti] - pp[ti]) / q)] += 1
            thirds = [k * q for k, _ in tv.most_common(4)] or [0.0]
            for t in thirds:
                corner = [0.0, 0.0, 0.0]
                corner["xyz".index(a)], corner["xyz".index(b)], corner["xyz".index(third)] = du, dv, t
                c3 = tuple(corner)
                if any(max(abs(c3[i] - tk[i]) for i in range(3)) <= 2 * q for tk in taken):
                    continue
                out.append((self.score(psegs, c3), c3))
        out.sort(key=lambda x: -x[0])
        return out

    def refine(self, psegs: dict, corner: Tuple[float, float, float]) -> Tuple[float, float, float]:
        """투표 격자(q) 단위 위치를 맞닿은 꼭짓점 차이의 중앙값으로 다듬는다."""
        diffs: Dict[str, List[float]] = {"x": [], "y": [], "z": []}
        for v in self.views:
            a, b = AXES[v]
            ca, cb = corner["xyz".index(a)], corner["xyz".index(b)]
            grid = defaultdict(list)
            for k, u, w in self.dpts[v]:
                grid[(k, round(u / self.q), round(w / self.q))].append((u, w))
            for k, u, w in _pts(psegs[v]):
                uu, ww = u + ca, w + cb
                best = None
                for du in (-1, 0, 1):
                    for dw in (-1, 0, 1):
                        for (x, y) in grid.get((k, round(uu / self.q) + du, round(ww / self.q) + dw), []):
                            d = math.hypot(x - uu, y - ww)
                            if d <= 1.5 * self.q and (best is None or d < best[0]):
                                best = (d, x - u, y - w)
                if best:
                    diffs[a].append(best[1])
                    diffs[b].append(best[2])
        out = list(corner)
        for i, ax in enumerate("xyz"):
            if diffs[ax]:
                vals = sorted(diffs[ax])
                out[i] = round(vals[len(vals) // 2], 4)
        return tuple(out)

    def place(self, shape, view: str, tip: Optional[Tuple[float, float]], qty: int = 1) -> List[dict]:
        best_rot, best = 0, []
        for k in range(4):
            s = _rot_z(shape, k)
            psegs, pext = self._proj(s)
            ext3 = _ext3(s)
            got, taken = [], []
            for i in range(max(1, qty)):
                cands = self.candidates(psegs, pext, view, tip if i == 0 else None, taken)
                cands = [c for c in cands if not any(_overlap(c[1], ext3, g["corner"], ext3) for g in got)]
                if not cands:
                    break
                sc, c3 = cands[0]
                c3 = self.refine(psegs, c3)
                got.append({"corner": list(c3), "score": round(sc, 4), "rot_z": 90 * k, "size": ext3})
                taken.append(c3)
            if got and (not best or sum(g["score"] for g in got) > sum(g["score"] for g in best)):
                best, best_rot = got, k
            if best and best[0]["score"] >= ACCEPT:
                break
        return best

    def box(self, view: str, tip: Tuple[float, float]) -> Tuple[Optional[List[float]], List[str]]:
        """풍선 끝을 품은 가장 작은 닫힌 외형 + 다른 뷰 → [x0,y0,z0,x1,y1,z1]. 못 찾으면 (None, 경고)."""
        from ..read import geom as RG
        warns = []
        g = self.ap["geom"]
        if view not in g:
            return None, ["box_view_missing"]
        inside = [lp for lp in g[view]["loops"]
                  if lp["bbox"][0] - self.tol <= tip[0] <= lp["bbox"][2] + self.tol and
                  lp["bbox"][1] - self.tol <= tip[1] <= lp["bbox"][3] + self.tol and
                  _in_poly(tip, lp.get("pts") or []) and
                  not all(sg["type"] in ("arc", "circle") for sg in lp.get("segs", []))]   # 구멍·보스 원은 뺀다
        if not inside:
            return None, ["box_no_loop"]
        lp = min(inside, key=lambda x: x["area"])
        a, b = AXES[view]
        rng = {a: (lp["bbox"][0], lp["bbox"][2]), b: (lp["bbox"][1], lp["bbox"][3])}
        third = ({"x", "y", "z"} - {a, b}).pop()
        for w in self.views:
            if w == view or third not in AXES[w]:
                continue
            wa, wb = AXES[w]
            fixed = wa if wa != third else wb
            fi = 0 if fixed == wa else 1
            m = [l2 for l2 in g[w]["loops"]
                 if abs(l2["bbox"][fi] - rng[fixed][0]) <= 3 * self.tol and
                 abs(l2["bbox"][fi + 2] - rng[fixed][1]) <= 3 * self.tol]
            if m:
                l2 = min(m, key=lambda x: x["area"])
                ti = 1 - fi
                rng[third] = (l2["bbox"][ti], l2["bbox"][ti + 2])
                break
        if third not in rng:
            warns.append("box_depth_unknown")
            full = self.size["xyz".index(third)]
            rng[third] = (0.0, full)
        _ = RG
        return [rng["x"][0], rng["y"][0], rng["z"][0], rng["x"][1], rng["y"][1], rng["z"][1]], warns


def _ext3(shape) -> List[float]:
    bb = shape.BoundingBox()
    return [round(bb.xlen, 4), round(bb.ylen, 4), round(bb.zlen, 4)]


def _overlap(c1, e1, c2, e2) -> bool:
    inter = 1.0
    for i in range(3):
        lo, hi = max(c1[i], c2[i]), min(c1[i] + e1[i], c2[i] + e2[i])
        if hi <= lo:
            return False
        inter *= hi - lo
    v = min(e1[0] * e1[1] * e1[2], e2[0] * e2[1] * e2[2])
    return v > 0 and inter / v > 0.5


def _in_poly(pt, poly) -> bool:
    if len(poly) < 3:
        return True
    x, y = pt
    ins = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i][0], poly[i][1]
        xj, yj = poly[j][0], poly[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            ins = not ins
        j = i
    return ins


# ---- 폴더 → 조립 ---------------------------------------------------------------------------------------
def scan(folder: Path) -> Tuple[List[dict], List[dict]]:
    """(조립도 목록, 부품도 목록). 각 {path, res}. 읽기 실패한 장은 부품도 목록에 code와 함께."""
    from ..read import run as RR
    asm, parts = [], []
    for p in sorted(list(Path(folder).glob("*.dxf")) + list(Path(folder).glob("*.DXF")), key=lambda x: x.name.lower()):
        try:
            res = RR.read_file(p)
        except Exception as e:   # noqa: BLE001 - 장별 실패를 코드로
            parts.append({"path": p, "res": None, "error": type(e).__name__})
            continue
        bom = [r for s in res["s1"]["sheets"] for r in s.get("bom", [])]
        bal = [b for s in res["s1"]["sheets"] for b in s.get("balloons", [])]
        (asm if bom and bal else parts).append({"path": p, "res": res})
    return asm, parts


def link_rows(rows: List[dict], parts: List[dict]) -> List[dict]:
    """부품표 행마다 부품도 연결 {row, part(파일 dict 또는 None), by}."""
    info = []
    for p in parts:
        if p.get("res") is None:
            continue
        sh = p["res"]["s1"]["sheets"][0] if p["res"]["s1"]["sheets"] else {}
        info.append((p, title_info(sh), [norm(t) for t in (sh.get("title_text") or [])]))
    out = []
    for r in rows:
        dwg, name = norm(r.get("dwg_no", "")), norm(r.get("name", ""))
        hit, by = None, ""
        for test, tag in ((lambda p, ti, tt: dwg and norm(ti["dwg_no"]) == dwg, "title_dwg_no"),
                          (lambda p, ti, tt: dwg and norm(p["path"].stem) == dwg, "file_dwg_no"),
                          (lambda p, ti, tt: name and norm(p["path"].stem) == name, "file_name"),
                          (lambda p, ti, tt: name and name in tt, "title_name")):
            m = [p for p, ti, tt in info if test(p, ti, tt)]
            if m:
                hit, by = m[0], tag
                break
        out.append({"row": r, "part": hit, "by": by})
    return out


def _model_for(stem: str, models: Optional[Path]):
    from ..cad import export as E
    if not models:
        return None, ""
    d = Path(models) / stem
    for c in [d / "model.step"] + sorted(d.glob("*/model.step")):
        if c.exists():
            return E.to_origin(E.load(c)), "models"
    return None, ""


def _purchased_for(row: dict, purchased: Optional[Path]):
    from ..cad import export as E
    if not purchased:
        return None
    for key in (row.get("dwg_no", ""), row.get("name", "")):
        if not key:
            continue
        for c in Path(purchased).glob("*"):
            if c.suffix.lower() in (".step", ".stp") and norm(c.stem) == norm(key):
                return E.to_origin(E.load(c))
    return None


def assemble(folder: Path, out: Path, models: Optional[Path] = None, purchased: Optional[Path] = None,
             model_fn: Optional[Callable[[dict, Path], Optional[object]]] = None,
             log: Callable[[str], None] = lambda s: None) -> dict:
    """폴더 하나(설비 1대) → out/assembly.json·assembly.glb·assembly.step. model_fn(부품도 읽기 결과 part, 폴더)는
    models에 없을 때 부르는 LLM 모델링(없으면 상자)."""
    import cadquery as cq

    from ..cad import export as E
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    asm, parts = scan(folder)
    rep: dict = {"format": "eqtwin-assembly-1", "units": [], "warnings": [], "parts_files": len(parts)}
    eq_children = []
    if not asm:
        rep["warnings"].append({"code": "no_assembly_sheet"})
    for ui, a in enumerate(asm, 1):
        res = a["res"]
        sh = res["s1"]["sheets"][0]
        ti = title_info(sh)
        uid = f"U{ui}"
        unit = {"id": uid, "sheet": a["path"].stem, "title": ti["title"], "dwg_no": ti["dwg_no"], "rev": ti["rev"], "items": [],
                "warnings": []}
        for k in ("dwg_no", "rev"):
            if not ti[k]:
                unit["warnings"].append({"code": f"unit_{k}_missing"})
        rows = [{k: v for k, v in r.items() if k != "_texts"} for r in sh.get("bom", [])]
        links = link_rows(rows, parts)
        bal = {str(b["label"]): b for b in sh.get("balloons", [])}
        apart = next((p for p in res["parts"] if p["part"] == (next(iter(bal.values()))["link"].get("part")
                                                                 if bal else "P1")), res["parts"][0])
        mt = Matcher(apart)
        unit["size"] = [round(x, 4) for x in mt.size]
        nodes = []
        for ln in links:
            r = ln["row"]
            no = str(r.get("no", ""))
            qty = int(r["qty"]) if str(r.get("qty", "")).isdigit() else 1
            item = {"no": no, "name": r.get("name", ""), "dwg_no": r.get("dwg_no", ""), "rev": r.get("rev", ""),
                    "qty": qty, "purchased": RS.is_purchased(r), "link_by": ln["by"], "instances": [],
                    "warnings": [], "reasons": []}
            for k in ("dwg_no", "rev"):
                if not item[k]:
                    item["warnings"].append({"code": f"{k}_missing"})
            b = bal.get(no)
            view, tip = "front", None
            if b is None:
                item["warnings"].append({"code": "balloon_missing"})
            else:
                view = b["link"].get("view") or "front"
                vw = apart["views"].get(view)
                if vw:
                    tip = ((b["tip"][0] - vw["origin"][0]) / vw["scale"], (b["tip"][1] - vw["origin"][1]) / vw["scale"])
            shape, src = None, ""
            pr = ln["part"]
            if pr is not None:
                item["drawing"] = pr["path"].stem      # 화면이 부품도별 모델 상태를 찾는 데만 씀
            if item["purchased"]:
                shape = _purchased_for(r, purchased)
                src = "purchased_step" if shape is not None else ""
                item["reasons"].append({"code": "OUT_PURCHASED", "why": "model_file_needed" if shape is None
                                        else "purchased_step"})
            elif pr is None:
                item["warnings"].append({"code": "part_drawing_missing"})
                item["reasons"].append({"code": "OUT_MISSING_INFO", "why": "part_drawing_missing"})
            else:
                pp = pr["res"]["parts"][0] if pr["res"]["parts"] else None
                if pp is not None:
                    item["reasons"] += RS.part_reasons(pp, pr["res"]["s1"]["sheets"][0])
                shape, src = _model_for(pr["path"].stem, models)
                if shape is None and model_fn is not None and pp is not None:
                    try:
                        s = model_fn(pp, out / "parts" / pr["path"].stem)
                    except Exception as e:   # noqa: BLE001 - 모델링 실패는 상자로
                        item["warnings"].append({"code": "model_error", "error": type(e).__name__})
                        s = None
                    if s is not None:
                        shape, src = E.to_origin(s), "llm"
                if shape is None:
                    item["warnings"].append({"code": "no_model"})
            placed = []
            if shape is not None:
                got = mt.place(shape, view, tip, qty)
                for gi in got:
                    if gi["score"] < LOW:
                        continue
                    if gi["score"] < ACCEPT:
                        item["warnings"].append({"code": "low_match", "score": gi["score"]})
                    s = _rot_z(shape, gi["rot_z"] // 90)
                    placed.append({"source": src or "solid", "corner": gi["corner"], "size": gi["size"],
                                   "score": gi["score"], "rot_z": gi["rot_z"], "shape": s})
            if not placed and tip is not None:
                bx, w = mt.box(view, tip)
                item["warnings"] += [{"code": c} for c in w]
                if bx is not None:
                    size = [bx[3] - bx[0], bx[4] - bx[1], bx[5] - bx[2]]
                    s = cq.Workplane("XY").box(max(size[0], 0.1), max(size[1], 0.1), max(size[2], 0.1),
                                               centered=False).val()
                    placed.append({"source": "purchased_box" if item["purchased"] else "box", "corner": bx[:3],
                                   "size": [round(x, 4) for x in size], "score": None, "rot_z": 0, "shape": s})
                    if not item["purchased"]:
                        item["reasons"].append({"code": "OUT_ASSEMBLY_EXACT", "why": "box"})
            if len(placed) < qty:
                item["warnings"].append({"code": "qty_short", "placed": len(placed)})
            item["reasons"] = RS.merge(item["reasons"])
            for k, pl in enumerate(placed, 1):
                pid = f"{uid}.P{no}" + (f".{k}" if qty > 1 else "")
                item["instances"].append({k2: v for k2, v in pl.items() if k2 != "shape"} | {"id": pid})
                nodes.append({"name": item["name"] or pid, "translation": pl["corner"], "shape": pl["shape"],
                              "extras": {"id": pid, "item_no": no, "name": item["name"], "dwg_no": item["dwg_no"],
                                         "rev": item["rev"], "qty": qty, "instance": k, "source": pl["source"],
                                         "reasons": [x["code"] for x in item["reasons"]]}})
            log(f"  {pid if placed else uid + '.P' + no} {item['name']}: " +
                (", ".join(f"{p['source']}({p['score']})" for p in placed) or "배치 못 함") +
                (" " + ",".join(x["code"] for x in item["reasons"]) if item["reasons"] else ""))
            unit["items"].append(item)
        rep["units"].append(unit)
        eq_children.append({"name": ti["title"] or uid, "extras": {"id": uid, "dwg_no": ti["dwg_no"], "rev": ti["rev"],
                                                                   "kind": "unit"}, "children": nodes})
        shapes = [n["shape"].translate(cq.Vector(*n["translation"])) for n in nodes]
        if shapes:
            E.write_step(cq.Compound.makeCompound(shapes), out / f"{uid}.step")
    root = {"name": Path(folder).name, "extras": {"id": "EQ", "kind": "equipment", "units_m": True},
            "children": eq_children}
    E.write_glb_tree(root, out / "assembly.glb")
    (out / "assembly.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def numbers(rep: dict) -> dict:
    """반출용 숫자·코드만(이름·도면번호·좌표 없음)."""
    items = [it for u in rep["units"] for it in u["items"]]
    inst = [i for it in items for i in it["instances"]]
    return {"units": len(rep["units"]), "items": len(items),
            "linked": sum(1 for it in items if it["link_by"]),
            "link_by": dict(Counter(it["link_by"] or "none" for it in items)),
            "instances": len(inst), "qty_total": sum(it["qty"] for it in items),
            "source": dict(Counter(i["source"] for i in inst)),
            "reasons": dict(Counter(r["code"] for it in items for r in it["reasons"])),
            "warnings": dict(Counter(w["code"] for it in items for w in it["warnings"]) +
                             Counter(w["code"] for u in rep["units"] for w in u["warnings"])),
            "score_min": min([i["score"] for i in inst if i["score"] is not None] or [0.0])}


def evaluate(rep: dict, ans: dict) -> dict:
    """정답 대비: 부품표 연결, 실솔리드 배치(부품도 있는 부품), 위치 오차(외곽 최소점·최대점, 조립 대각선 대비)."""
    unit = rep["units"][0]
    diag = math.sqrt(sum(x * x for x in ans["size"]))
    rows = []
    for tp in ans["parts"]:
        it = next((x for x in unit["items"] if x["no"] == tp["no"]), None)
        got = [] if it is None else [i["corner"] + [i["corner"][k] + i["size"][k] for k in range(3)]
                                     for i in it["instances"]]
        errs = []
        for tb in tp["boxes"]:
            if not got:
                errs.append(None)
                continue
            e = min(max(abs(g[k] - tb[k]) for k in range(6)) for g in got)
            errs.append(e)
        want_link = tp["has_drawing"] and tp["type"] == "MAKE"
        rows.append({"no": tp["no"], "linked": bool(it and it["link_by"]) if want_link else None,
                     "solid": (all(i["source"] in ("models", "llm", "solid") for i in it["instances"]) and
                               len(it["instances"]) == tp["qty"]) if (want_link and it) else None,
                     "err": errs, "err_rel": [None if e is None else round(e / diag, 5) for e in errs],
                     "instances": len(got)})
    rel = [e for r in rows for e in r["err_rel"]]
    return {"rows": rows, "link_ok": all(r["linked"] for r in rows if r["linked"] is not None),
            "solid_ok": all(r["solid"] for r in rows if r["solid"] is not None),
            "err_rel_max": None if any(e is None for e in rel) else max(rel),
            "pos_ok": all(e is not None and e <= 0.01 for e in rel)}
