"""판단 자리 입력(context) 만들기. pipeline-1.0

통로(run.py)와 자리별 단독 채점(mock/eval_sites.py)이 같은 함수를 쓴다. 앞 자리 결과는 Board에서 읽는다.
Board 값은 출력 모델의 dict(model_dump) 형태다. 단독 채점은 Board를 정답 레이블로 채운다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..ir.drawing_ir import DrawingIR
from ..sites.rules import geom2d as g
from ..sites.rules.sheet_rules import TITLE_KEYS, unit_id_from_item
from ..sites.rules.unit_rules import IDX, REF_KO, REF_RX, ROT_RX, STROKE_RX, shape_origin, unit_world

GEOM_KINDS = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "SPLINE", "ELLIPSE"}
CENTER_LT = re.compile(r"CENTER|CENTRE|DASHDOT", re.I)
HIDDEN_LT = re.compile(r"HIDDEN|DASHED", re.I)


class Board:
    """(자리, 범위) → 채택된 출력 dict. 범위 id 예: sheet:M1-0000-001, unit:U03, equip:M1-0000"""

    def __init__(self):
        self.data: Dict[str, Dict[str, dict]] = {}
        self.calls: Dict[Tuple[str, str], str] = {}

    def put(self, site: str, scope: str, out: Optional[dict], call_id: Optional[str] = None) -> None:
        if out is None:
            return
        self.data.setdefault(site, {})[scope] = out
        if call_id:
            self.calls[(site, scope)] = call_id

    def get(self, site: str, scope: str, default=None):
        return self.data.get(site, {}).get(scope, default)

    @classmethod
    def from_labels(cls, sites: Dict[str, Dict[str, dict]]) -> "Board":
        b = cls()
        for s, d in sites.items():
            for sc, out in d.items():
                b.put(s, sc, out)
        return b


@dataclass
class SheetData:
    path: Path
    ir: DrawingIR
    _cache: Dict[str, Any] = field(default_factory=dict)

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def scope(self) -> str:
        return f"sheet:{self.stem}"


def equipment_id(stems: List[str]) -> str:
    if not stems:
        return ""                      # 읽은 도면이 없을 때(전부 건너뜀)
    parts = [s.split("-") for s in stems]
    common = []
    for xs in zip(*parts):
        if len(set(xs)) == 1:
            common.append(xs[0])
        else:
            break
    if len(stems) == 1 or len(common) == len(parts[0]):
        common = parts[0][:-1] or parts[0]
    return "-".join(common)


# ---- 도면 요약 ----------------------------------------------------------------------
def layer_stats(ir: DrawingIR) -> Dict[str, dict]:
    lt_of = {l.name: (l.linetype or "") for l in ir.layers}
    st = {l.name: {"total": 0, "dims": 0, "geom": 0, "texts": 0, "leaders": 0, "center_lt": False,
                   "hidden_lt": False, "in_tables": 0} for l in ir.layers}

    def s(name):
        return st.setdefault(name, {"total": 0, "dims": 0, "geom": 0, "texts": 0, "leaders": 0,
                                    "center_lt": False, "hidden_lt": False, "in_tables": 0})
    tables = [t.bbox for t in ir.tables]
    for e in ir.entities:
        x = s(e.layer)
        x["total"] += 1
        if e.kind in GEOM_KINDS:
            x["geom"] += 1
            if e.bbox and any(g.inside(e.bbox, tb) for tb in tables):
                x["in_tables"] += 1
        lt = e.linetype if e.linetype and e.linetype.upper() not in ("BYLAYER", "BYBLOCK") else lt_of.get(e.layer, "")
        if lt and CENTER_LT.search(lt):
            x["center_lt"] = True
        if lt and HIDDEN_LT.search(lt):
            x["hidden_lt"] = True
    for d in ir.dimensions:
        s(d.layer)["dims"] += 1
        s(d.layer)["total"] += 1
    for t in ir.texts:
        s(t.layer)["texts"] += 1
        s(t.layer)["total"] += 1
    for ld in ir.leaders:
        s(ld.layer)["leaders"] += 1
        s(ld.layer)["total"] += 1
    return st


def title_rows(ir: DrawingIR) -> List[List[str]]:
    """2열 표 중 첫 열이 표제란 항목 이름인 행이 가장 많은 표의 행."""
    best, n_best = [], 0
    for t in ir.tables:
        rows = [r for r in t.rows if len(r) >= 2]
        n = sum(1 for r in rows if any(rx.search((r[0] or "").strip().upper()) for _, rx in TITLE_KEYS))
        if n > n_best:
            best, n_best = rows, n
    return best


def table_bboxes(ir: DrawingIR) -> List[tuple]:
    return [tuple(t.bbox) for t in ir.tables]


def roles_of(sd: SheetData, board: Board) -> Dict[str, str]:
    key = "roles"
    lr = board.get("S05", sd.scope)
    if lr is None:
        return {}
    sig = tuple(sorted(lr["layer_roles"].items()))
    if sd._cache.get("roles_sig") != sig:
        sd._cache["roles"] = g.entity_roles(sd.ir, lr["layer_roles"])
        sd._cache["roles_sig"] = sig
        sd._cache.pop("groups", None)
    return sd._cache[key]


def view_groups(sd: SheetData, board: Board) -> Tuple[Dict[str, List[dict]], List[str]]:
    """S02 뷰 영역 안 형상(S05 선 역할 기준) → {view: [형상 dict]}, 미할당 엔티티."""
    roles = roles_of(sd, board)
    views = board.get("S02", sd.scope)
    if views is None:
        return {}, []
    sig = tuple((v["view_id"], tuple(v["bbox"])) for v in views["views"])
    if sd._cache.get("groups_sig") == sig and "groups" in sd._cache:
        return sd._cache["groups"]
    out, left = {}, []
    for v in views["views"]:
        if v["kind"] not in g.VIEW_AXES:
            continue
        shapes, lo = g.extract_shapes(sd.ir, roles, v["view_id"], v["bbox"])
        out[v["view_id"]] = [{"gid": s.gid, "kind": s.kind, "bbox": [float(x) for x in s.bbox],
                              "entities": s.all_entities, "order": list(s.order)} for s in shapes]
        left += lo
    sd._cache["groups"] = (out, left)
    sd._cache["groups_sig"] = sig
    return out, left


def outline_kinds(units: List[dict], groups: Dict[str, List[dict]]) -> Dict[str, Dict[str, str]]:
    """유닛 뷰별 외형 종류(rect|circle). 엔티티가 겹치는 형상으로 판정하고, 엔티티 정보가 없으면 영역으로."""
    out: Dict[str, Dict[str, str]] = {}
    for u in units:
        for v, bb in u["view_bbox"].items():
            ents = set(u.get("view_entities", {}).get(v, []))
            kind = None
            for s in groups.get(v, []):
                if ents and ents & set(s["entities"]):
                    kind = s["kind"]
                    break
            if kind is None:
                for s in groups.get(v, []):
                    if all(abs(a - b) <= 0.5 for a, b in zip(s["bbox"], bb)):
                        kind = s["kind"]
                        break
            out.setdefault(u["unit_key"], {})[v] = kind or "rect"
    return out


def unit_order(u: dict) -> Tuple[int, ...]:
    ids = [e for lst in u["view_entities"].values() for e in lst]
    return min((g.order_key(e) for e in ids), default=(1 << 30,))


def shape_signature(u: dict, kinds: Dict[str, str]) -> str:
    parts = []
    for v in sorted(u["view_bbox"]):
        b = u["view_bbox"][v]
        parts.append(f"{v}:{kinds.get(v, 'rect')}:{b[2] - b[0]:.1f}x{b[3] - b[1]:.1f}")
    return "|".join(parts)


# ---- 시트 범위 자리 입력 ---------------------------------------------------------------
def ctx_s05(sd: SheetData, board: Board) -> dict:
    return {"layers": [l.name for l in sd.ir.layers], "layer_stats": layer_stats(sd.ir)}


def ctx_s02(sd: SheetData, board: Board) -> dict:
    roles = roles_of(sd, board)
    cl = g.cluster_entities(sd.ir, roles, exclude=table_bboxes(sd.ir))
    return {"ir": sd.ir, "entity_clusters": [{"bbox": list(c.bbox), "full_bbox": list(c.full_bbox),
                                              "n": len(c.ids)} for c in cl]}


def ctx_s01(sd: SheetData, board: Board) -> dict:
    rows = title_rows(sd.ir)
    texts = [r[1] for r in rows if re.search(r"TITLE|도\s*명|도면\s*명", (r[0] or "").upper())]
    views = board.get("S02", sd.scope) or {"views": []}
    return {"title_texts": texts, "ir_summary": {"n_views": len(views["views"]), "n_dims": len(sd.ir.dimensions)}}


def ctx_s06(sd: SheetData, board: Board) -> dict:
    return {"title_texts": title_rows(sd.ir)}


def ctx_s04(sd: SheetData, board: Board) -> dict:
    views = (board.get("S02", sd.scope) or {"views": []})["views"]
    return {"views": views, "dimensions": [d.model_dump() for d in sd.ir.dimensions],
            "insunits": sd.ir.sheet.insunits}


def ctx_s03(sd: SheetData, board: Board) -> dict:
    groups, _ = view_groups(sd, board)
    return {"views": (board.get("S02", sd.scope) or {"views": []})["views"], "view_groups": groups}


def ctx_s07(sd: SheetData, board: Board, use_pairs: bool = True) -> dict:
    groups, left = view_groups(sd, board)
    ctx = {"ir": sd.ir, "views": (board.get("S02", sd.scope) or {"views": []})["views"],
           "line_roles": (board.get("S05", sd.scope) or {}).get("layer_roles", {}),
           "view_groups": groups, "leftover": left}
    if use_pairs and board.get("S03", sd.scope):
        ctx["pairs"] = board.get("S03", sd.scope)["pairs"]
    return ctx


def ctx_s09(sd: SheetData, board: Board) -> dict:
    return {"tables": [{"id": t.id, "rows": t.rows} for t in sd.ir.tables]}


def ctx_s10(sd: SheetData, board: Board) -> dict:
    units = (board.get("S07", sd.scope) or {"units": []})["units"]
    groups, _ = view_groups(sd, board)
    bom = (board.get("S09", sd.scope) or {"rows": []})["rows"]
    return {"leaders": [l.model_dump() for l in sd.ir.leaders], "units": units, "bom_rows": bom,
            "unit_outline_kinds": outline_kinds(units, groups)}


def ctx_s12(sd: SheetData, board: Board) -> dict:
    units = (board.get("S07", sd.scope) or {"units": []})["units"]
    groups, _ = view_groups(sd, board)
    kinds = outline_kinds(units, groups)
    return {"units": units, "shape_signatures": {u["unit_key"]: shape_signature(u, kinds.get(u["unit_key"], {}))
                                                 for u in units},
            "view_scales": (board.get("S04", sd.scope) or {}).get("view_scales", {}),
            "balloon_links": (board.get("S10", sd.scope) or {"links": []})["links"]}


# ---- 설비 범위 ---------------------------------------------------------------------
@dataclass
class Bundle:
    sheets: List[SheetData]

    @property
    def eq_id(self) -> str:
        return equipment_id([s.stem for s in self.sheets])

    @property
    def eq_scope(self) -> str:
        return f"equip:{self.eq_id}"

    def sheet(self, stem: str) -> Optional[SheetData]:
        for s in self.sheets:
            if s.stem == stem:
                return s
        return None


def sheet_type(b: Bundle, sd: SheetData, board: Board) -> str:
    t = board.get("S01", sd.scope)
    return t["sheet_type"] if t else "other"


def ga_sheet(b: Bundle, board: Board) -> Optional[SheetData]:
    gas = [s for s in b.sheets if sheet_type(b, s, board) == "ga"]
    if gas:
        return gas[0]
    # 외형도 판정이 없으면 뷰 3개 이상 + 유닛 수 최대인 도면
    def n_units(s):
        return len((board.get("S07", s.scope) or {"units": []})["units"])
    return max(b.sheets, key=n_units) if b.sheets else None


def ctx_s11(b: Bundle, board: Board) -> dict:
    texts = []
    for s in b.sheets:
        for t in s.ir.texts:
            if REF_RX.search(t.text) or REF_KO.search(t.text):
                texts.append({"sheet": s.stem, "id": t.id, "text": t.text, "insert": list(t.insert)})
    names = [s.stem for s in b.sheets]
    for s in b.sheets:
        tb = board.get("S06", s.scope)
        if tb and tb.get("drawing_no"):
            names.append(tb["drawing_no"])
    return {"sheets": sorted(set(names)), "ref_texts": texts}


def units_of(sd: SheetData, board: Board) -> List[dict]:
    return (board.get("S07", sd.scope) or {"units": []})["units"]


def first_instance(units: List[dict], uid: str) -> Optional[dict]:
    cands = [u for u in units if u["unit_key"].split("@")[0] == uid]
    if not cands:
        return None
    cands.sort(key=lambda u: (int(u["unit_key"].split("@")[1]) if "@" in u["unit_key"] else -1))
    return cands[0]


def unit_ids(b: Bundle, board: Board) -> List[str]:
    ids = set()
    for s in b.sheets:
        for u in units_of(s, board):
            k = u["unit_key"].split("@")[0]
            if re.fullmatch(r"U\w+", k):
                ids.add(k)
    return sorted(ids)


def scales_of(sd: SheetData, board: Board) -> Dict[str, float]:
    return (board.get("S04", sd.scope) or {}).get("view_scales", {})


def ctx_s13(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    ga = ga_sheet(b, board)
    for sd in ([ga] if ga else []) + [s for s in b.sheets if s is not ga]:
        u = first_instance(units_of(sd, board), uid)
        if u is None:
            continue
        groups, _ = view_groups(sd, board)
        kinds = outline_kinds([u], groups).get(u["unit_key"], {})
        ctx = {"unit_key": uid, "view_outlines": {v: {"kind": kinds.get(v, "rect"), "bbox": bb}
                                                   for v, bb in u["view_bbox"].items()},
               "view_scales": scales_of(sd, board), "sheet": sd.stem}
        ctx.update(shape_candidates(sd, board, u))
        return ctx
    return None


def shape_candidates(sd: SheetData, board: Board, u: dict) -> dict:
    """유닛 뷰 윤곽(국소 mm)과 형상 후보(R15, outline-1.0). 엔티티 정보가 없으면 빈 dict."""
    from ..sites.rules import outline as OL
    ents = u.get("view_entities") or {}
    if not ents:
        return {}
    key = ("outline", u["unit_key"], id(board))
    if key in sd._cache:
        return sd._cache[key]
    try:
        outl = OL.extract(sd.ir, roles_of(sd, board), ents, scales_of(sd, board))
        cands = OL.candidates(outl)
        OL.score_candidates(outl, cands)
    except Exception as e:         # 윤곽을 못 만들면 상자 방식(이전 규칙)으로
        out = {"outline_error": f"{type(e).__name__}: {e}"[:120]}
    else:
        out = {"outlines": outl, "candidates": cands, "candidate_summary": OL.summary(cands),
               "outline_summary": OL.outline_summary(outl), "llm_hide": ["candidates", "outlines"]}
    sd._cache[key] = out
    return out


def ga_dim_links(b: Bundle, board: Board) -> List[dict]:
    """외형도 치수 전체를 유닛 변수에 한 번에 배정(S14 규칙의 전역 배정)."""
    from ..sites.rules.unit_rules import assign_dims, dim_candidates
    ga = ga_sheet(b, board)
    if ga is None:
        return []
    key = ("dimlinks", id(board))
    if key in ga._cache:
        return ga._cache[key]
    units = [dict(u, order=unit_order(u)) for u in units_of(ga, board)]
    groups, _ = view_groups(ga, board)
    kinds = outline_kinds(units, groups)
    shapes = {}
    for u in units:
        sh = board.get("S13", f"unit:{u['unit_key'].split('@')[0]}")
        if sh:
            shapes[u["unit_key"]] = sh["shape"]
    links = assign_dims(dim_candidates([d.model_dump() for d in ga.ir.dimensions], units, shapes, kinds))
    ga._cache[key] = links
    return links


def ctx_s14(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    ga = ga_sheet(b, board)
    sh = board.get("S13", f"unit:{uid}")
    if ga is None or sh is None:
        return None
    links = ga_dim_links(b, board)
    return {"unit_key": uid, "dimensions": [d.model_dump() for d in ga.ir.dimensions], "shape": sh["shape"],
            "all_links": links}


def ctx_s15(b: Bundle, board: Board, uid: str) -> dict:
    rows = []
    for s in b.sheets:
        rows += (board.get("S09", s.scope) or {"rows": []})["rows"]
    row = next((r for r in rows if unit_id_from_item(r["item"]) == uid), None)
    return {"unit_key": uid, "bom_rows": rows, "bom_row": row}


def ctx_s16(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    sh = board.get("S13", f"unit:{uid}")
    if sh is None:
        return None
    links = (board.get("S14", f"unit:{uid}") or {"links": []})["links"]
    ga = ga_sheet(b, board)
    return {"unit_key": uid, "shape": sh["shape"], "dim_links": links,
            "view_scales": scales_of(ga, board) if ga else {}}


def ctx_s17(b: Bundle, board: Board) -> Optional[dict]:
    ga = ga_sheet(b, board)
    if ga is None:
        return None
    views = (board.get("S02", ga.scope) or {"views": []})["views"]
    return {"views": views, "frame_outline": {"units": units_of(ga, board)}, "view_scales": scales_of(ga, board)}


def frame_root(b: Bundle, board: Board) -> Optional[str]:
    """S17 결과 원점과 바닥 최소 모서리가 같은 외형도 유닛 = 설비 기준 유닛."""
    ga = ga_sheet(b, board)
    fr = board.get("S17", b.eq_scope)
    if ga is None or fr is None:
        return None
    best = None
    for u in units_of(ga, board):
        d = 0.0
        for v, o in fr["origin_view"].items():
            bb = u["view_bbox"].get(v)
            if bb is None:
                d = None
                break
            d += abs(bb[0] - o[0]) + abs(bb[1] - o[1])
        if d is None:
            continue
        lo, hi, _ = unit_world(u["view_bbox"], {v: tuple(p) for v, p in fr["origin_view"].items()},
                               scales_of(ga, board))
        vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
        if d <= 1.0 and (best is None or vol > best[0]):
            best = (vol, u["unit_key"].split("@")[0])
    return best[1] if best else None


def world_boxes(b: Bundle, board: Board) -> Dict[str, Tuple[List[float], List[float]]]:
    ga = ga_sheet(b, board)
    fr = board.get("S17", b.eq_scope)
    if ga is None or fr is None:
        return {}
    origin = {v: tuple(p) for v, p in fr["origin_view"].items()}
    out = {}
    for u in units_of(ga, board):
        lo, hi, _ = unit_world(u["view_bbox"], origin, scales_of(ga, board))
        out[u["unit_key"]] = ([round(x, 3) for x in lo], [round(x, 3) for x in hi])
    return out


def assemblies(b: Bundle, board: Board) -> Dict[str, List[str]]:
    """조립도 기준 유닛 → 그 조립도의 유닛 id 목록. 기준 유닛은 S11 참조 표기가 놓인 유닛(표기는 유닛
    정면 외형 왼쪽 위 근처), 참조가 없으면 조립도에서 부피가 가장 큰 유닛."""
    refs = (board.get("S11", b.eq_scope) or {"refs": []})["refs"]
    out: Dict[str, List[str]] = {}
    for sd in b.sheets:
        if sheet_type(b, sd, board) != "assembly":
            continue
        members = sorted({u["unit_key"].split("@")[0] for u in units_of(sd, board)})
        root = None
        for r in refs:
            if r.get("target_sheet") not in (sd.stem, (board.get("S06", sd.scope) or {}).get("drawing_no")):
                continue
            src = b.sheet(r["source_sheet"])
            if src is None:
                continue
            t = next((t for t in src.ir.texts if t.id == r["marker"]), None)
            if t is None:
                continue
            best = None
            for u in units_of(src, board):
                bb = u["view_bbox"].get("front")
                if bb is None:
                    continue
                d = abs(t.insert[0] - bb[0]) + abs(t.insert[1] - bb[3])
                if best is None or d < best[0]:
                    best = (d, u["unit_key"].split("@")[0])
            if best and best[1] in members:
                root = best[1]
                break
        if root is None and members:
            scal = scales_of(sd, board)
            vols = []
            for u in units_of(sd, board):
                lo, hi, _ = unit_world(u["view_bbox"], {v: (0.0, 0.0) for v in u["view_bbox"]}, scal)
                vol = 1.0
                for i in range(3):
                    if hi[i] == hi[i] and lo[i] == lo[i]:
                        vol *= hi[i] - lo[i]
                vols.append((vol, u["unit_key"].split("@")[0]))
            root = max(vols)[1]
        if root:
            out[root] = members
    return out


def ctx_s19(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    boxes = world_boxes(b, board)
    root = frame_root(b, board)
    ga = ga_sheet(b, board)
    if not boxes or root is None or ga is None:
        return None
    u = first_instance(units_of(ga, board), uid)
    if u is None:
        return None
    return {"unit_key": u["unit_key"], "units": boxes, "contacts": boxes, "root": root,
            "assemblies": assemblies(b, board)}


def ctx_s18(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    ga = ga_sheet(b, board)
    fr = board.get("S17", b.eq_scope)
    sh = board.get("S13", f"unit:{uid}")
    if ga is None or fr is None or sh is None:
        return None
    units = units_of(ga, board)
    u = first_instance(units, uid)
    if u is None:
        return None
    ctx = {"unit_key": uid, "correspondence": u["view_bbox"], "frame": fr, "view_scales": scales_of(ga, board),
           "shape": sh["shape"]}
    j = board.get("S20", f"unit:{uid}")
    s21 = board.get("S21", f"unit:{uid}")
    if j:
        ctx["joint"] = {"type": j["type"], "axis": j.get("axis"), "home": (s21 or {}).get("home", 0.0)}
    par = (board.get("S19", f"unit:{uid}") or {}).get("parent")
    if par:
        pu = first_instance(units, par)
        psh = board.get("S13", f"unit:{par}")
        if pu is not None and psh is not None:
            ctx.update(parent_key=par, parent_correspondence=pu["view_bbox"], parent_shape=psh["shape"])
            pj = board.get("S20", f"unit:{par}")
            if pj and pj["type"] == "prismatic":
                ctx["parent_joint"] = {"axis": pj.get("axis"),
                                       "home": (board.get("S21", f"unit:{par}") or {}).get("home", 0.0)}
    return ctx


def ctx_s21(b: Bundle, board: Board, uid: str) -> Optional[dict]:
    j = board.get("S20", f"unit:{uid}")
    if not j or j["type"] == "fixed":
        return None
    notes = []
    for sd in b.sheets:
        units = units_of(sd, board)
        for t in sd.ir.texts:
            if not (STROKE_RX.search(t.text) or ROT_RX.search(t.text)):
                continue
            best = None
            for u in units:
                bb = u["view_bbox"].get("front")
                if bb is None or t.insert[0] < bb[2] - 1:
                    continue
                d = abs(t.insert[0] - bb[2]) + abs(t.insert[1] - bb[3])
                if best is None or d < best[0]:
                    best = (d, u["unit_key"].split("@")[0])
            if best and best[1] == uid:
                notes.append(t.text)
    hanging = False
    boxes = world_boxes(b, board)
    par = (board.get("S19", f"unit:{uid}") or {}).get("parent")
    me = next((v for k, v in boxes.items() if k.split("@")[0] == uid), None)
    pb = next((v for k, v in boxes.items() if par and k.split("@")[0] == par), None)
    if me and pb and j.get("axis") and abs(j["axis"][2]) > 0.9:
        # 수직 축이 부모 아래로 매달림: 위쪽이 원위치, 행정은 아래(−)로
        hanging = me[0][2] < pb[0][2] - 0.5 * (me[1][2] - me[0][2]) and me[1][2] <= pb[1][2] + 0.5
    return {"unit_key": uid, "joint": j, "phantom_positions": [], "notes": sorted(set(notes)), "hanging": hanging}


def ctx_s08(b: Bundle, board: Board, uid: str) -> dict:
    row = ctx_s15(b, board, uid)["bom_row"]
    return {"unit_key": uid, "nearby_texts": [], "bom_rows": [row] if row else [], "bom_row": row}


def ctx_s20(b: Bundle, board: Board, uid: str) -> dict:
    s08 = board.get("S08", f"unit:{uid}") or {}
    row = ctx_s15(b, board, uid)["bom_row"]
    return {"unit_key": uid, "function_class": s08.get("function_class", "other"),
            "bom_rows": [row] if row else []}
