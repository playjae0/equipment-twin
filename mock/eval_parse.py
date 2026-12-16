"""파서(R3) 측정: mock 묶음의 정답과 DrawingIR을 비교한다.

측정 항목 (도면 1장 단위로 세고 묶음·전체로 합산)
- entities: DXF에 있는 그래픽 엔티티 id(모형 공간 + 블록 전개) 중 IR에 회수된 비율
- s07: 정답 레이블 S07이 가리키는 엔티티 id가 IR.entities에 있는 비율
- dims: DIMENSION 회수 + S14로 연결된 치수의 측정값이 정답 명세 값과 일치(0.01 mm)
- balloons: 풍선 번호 집합 일치 + 지시선 끝이 해당 유닛 정면 뷰 경계 상자 안(1 mm 여유)
- tables: BOM 표 행이 S09 정답과 일치, 표제란이 S06 정답과 일치
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

import ezdxf

from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.spec.schema import EquipmentSpec

from .draw import BOM_COLS, _num

NON_GRAPHIC = {"ATTDEF", "VIEWPORT", "SEQEND", "VERTEX"}
TITLE_KEYS = [("DWG NO", "drawing_no"), ("TITLE", "title"), ("EQUIPMENT", "equipment_name"), ("REV", "revision"),
              ("SCALE", "scale"), ("DATE", "date")]


def _truth_ids(doc) -> Dict[str, str]:
    out: Dict[str, str] = {}

    def walk(entity_iter, prefix: str, depth: int):
        for e in entity_iter:
            t = e.dxftype()
            if t in NON_GRAPHIC:
                continue
            eid = f"{prefix}{e.dxf.handle}"
            out[eid] = t
            if t == "INSERT" and depth < 8:
                walk(doc.blocks.get(e.dxf.name), f"{eid}/", depth + 1)

    walk(doc.modelspace(), "", 0)
    return out


def _spec_value(spec: EquipmentSpec, unit_key: str, param: str) -> float:
    u = spec.unit(unit_key.split("@")[0])
    p = u.shape.params
    if param.startswith("size["):
        return float(p["size"][int(param[5])])
    if param == "radius":
        return 2.0 * float(p["radius"])  # 원 뷰 지름 치수
    return float(p[param])


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return _num(v)
    return str(v)


def eval_sheet(d: Path, sh: dict, labels: dict, spec: EquipmentSpec) -> Dict[str, List[int]]:
    """항목 → [맞음, 전체]."""
    f = d / sh["file"]
    ir = parse_dxf(f).ir
    doc = ezdxf.readfile(f)
    truth = _truth_ids(doc)
    got = ({e.id for e in ir.entities} | {t.id for t in ir.texts} | {x.id for x in ir.dimensions}
           | {b.id for b in ir.blocks})
    m: Dict[str, List[int]] = {}
    m["entities"] = [sum(1 for i in truth if i in got), len(truth)]
    sid = f"sheet:{sh['sheet_no']}"
    ent_ids = {e.id for e in ir.entities}
    s07 = [eid for u in labels["sites"]["S07"][sid]["units"] for lst in u["view_entities"].values() for eid in lst]
    m["s07"] = [sum(1 for i in s07 if i in ent_ids), len(s07)]

    dim_truth = [i for i, t in truth.items() if t == "DIMENSION"]
    dim_by_id = {x.id: x for x in ir.dimensions}
    ok = sum(1 for i in dim_truth if i in dim_by_id)
    n = len(dim_truth)
    s14 = labels["sites"]["S14"].items() if sh["type"] == "ga" else []  # S14 치수 id는 외형도 handle
    for scope, val in s14:
        for link in val["links"]:
            if link["dim_id"] in truth:
                n += 1
                x = dim_by_id.get(link["dim_id"])
                want = _spec_value(spec, link["unit_key"], link["param"])
                ok += int(x is not None and x.measurement is not None and abs(x.measurement - want) < 0.01)
    m["dims"] = [ok, n]

    links = labels["sites"]["S10"][sid]["links"]
    rects = {u["unit_key"]: u["view_bbox"].get("front") for u in labels["sites"]["S07"][sid]["units"]}
    leaders = {l.label: l for l in ir.leaders if l.label}
    ok = 0
    for ln in links:
        ld = leaders.get(ln["balloon"])
        r = rects.get(ln["unit_key"])
        if ld is not None and ld.tip is not None and r is not None:
            x, y = ld.tip
            ok += int(r[0] - 1 <= x <= r[2] + 1 and r[1] - 1 <= y <= r[3] + 1)
    extra = len([l for l in ir.leaders if l.label]) - len(links)
    m["balloons"] = [ok, len(links) + max(0, extra)]

    bom = labels["sites"]["S09"][sid]["rows"]
    want_rows = [[c for c, _ in BOM_COLS]] + [[_cell(r[k]) for k in
                                                ("item", "part_no", "name", "spec", "qty", "material", "maker")]
                                               for r in bom]
    tb = labels["sites"]["S06"][sid]
    want_title = [[k, tb[f]] for k, f in TITLE_KEYS]
    found = [t.rows for t in ir.tables]
    m["tables"] = [int(want_rows in found) + int(want_title in found), 2]
    return m


def eval_bundle(d: Path) -> Dict[str, List[int]]:
    d = Path(d)
    labels = json.loads((d / "labels.json").read_text(encoding="utf-8"))
    spec = EquipmentSpec.model_validate_json((d / "spec.json").read_text(encoding="utf-8"))
    total: Dict[str, List[int]] = {}
    for sh in labels["sheets"]:
        for k, (a, b) in eval_sheet(d, sh, labels, spec).items():
            t = total.setdefault(k, [0, 0])
            t[0] += a
            t[1] += b
    return total
