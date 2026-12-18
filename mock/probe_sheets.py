"""llm-probe 문제용 도면(정답 붙음): M1·M2 GA·조립, M4 단품 4종, 배치도 2, 주기 도면 2.

eqtwin.llm.probe.build_cases(..., sheets_fn=make_sheets)로 넘긴다(eqtwin은 mock을 import하지 않는 규칙).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List

from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.llm.probe import FlowSheet, Sheet

from .build import write_bundle
from .layout import layout_sheet
from .messy import notes_sheet


def make_sheets(work: Path) -> List[Sheet]:
    """mock 도면: M1·M2 GA·조립, M4 단품 4종, 배치도 2, 주기 도면 2."""
    out: List[Sheet] = []
    for kind, diff, seed in (("m1", "d0", 0), ("m2", "d1", 1), ("m4", "d0", 0), ("m4", "d0", 1), ("m4", "d1", 2),
                             ("m4", "d1", 3)):
        b = write_bundle(work, kind, diff, seed)
        lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
        for sh in lab["sheets"]:
            if kind != "m4" and len([s for s in out if s.sid.startswith(b.name)]) >= 2:
                break
            ir = parse_dxf(b / sh["file"]).ir
            views = lab["sites"]["S02"][f"sheet:{sh['sheet_no']}"]["views"]
            out.append(Sheet(f"{b.name}:{sh['sheet_no']}", sh["type"], ir, views))
    for seed in (0, 1):
        text, _ = layout_sheet(seed)
        p = work / f"layout_s{seed:03d}.dxf"
        p.write_text(text, encoding="utf-8")
        out.append(Sheet(f"layout_s{seed:03d}", "layout", parse_dxf(p).ir, []))
    for i, (no, name) in enumerate((("N1-0000-009", "GANTRY TRANSFER"), ("N2-0001-009", "CONVEYOR LINE"))):
        p = work / f"notes_{i}.dxf"
        p.write_text(notes_sheet(no, name), encoding="utf-8")
        out.append(Sheet(f"notes_{i}", "excluded", parse_dxf(p).ir, []))
    return out


FLOW_KINDS_QUICK = ("cone", "tube")
FLOW_KINDS = ("cone", "tube", "shaft", "plate", "flange", "bracket")


def make_flow_sheets(work: Path, quick: bool = False) -> List[FlowSheet]:
    """pick·agree용 단품(set-a, 시드 90번대라 G2 채점 도면과 겹치지 않음). 영역은 정답 영역으로 고정해 S2만 잰다."""
    from eqtwin.flow import regions as RG
    from eqtwin.flow.index import build_index

    from .set_a import gen_one, resolve_plan
    out: List[FlowSheet] = []
    for i, kind in enumerate(FLOW_KINDS_QUICK if quick else FLOW_KINDS):
        rec = gen_one(kind, 90 + i, Path(work) / "flow")
        name = rec["truth"]["name"]
        dxf = Path(work) / "flow" / name / f"{name}.dxf"
        ir = parse_dxf(dxf).ir
        idx = build_index(ir, name, regions=RG.given_regions({"regions": rec["truth"]["regions"]}))
        out.append(FlowSheet(name, ir, idx, resolve_plan(rec["oracle"], idx)))
    return out
