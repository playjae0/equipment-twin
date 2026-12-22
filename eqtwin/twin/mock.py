"""mock 설비 1대(R30): 조립 시험 세트의 레일 유닛(가이드 레일·베어링 하우징·모터·스토퍼)을 배치해 glb와
태그 연결표 예시를 만든다. 연결표에는 일부러 태그 없는 노드 1개와 장면에 없는 노드의 태그 1개를 넣는다."""
from __future__ import annotations

import csv
from pathlib import Path

MOCK = "a02_rail_unit"
TAGS = [("U1.P1", "RAIL_TEMP", "레일 온도", "70", "85"),
        ("U1.P2", "BRG_VIB", "베어링 진동", "60", "80"),
        ("U1.P3", "MTR_CURRENT", "모터 전류", "", ""),
        ("U1.P9", "OLD_SENSOR", "철거된 센서", "", "")]


def make_mock(out: Path) -> dict:
    from ..assy import run as AR
    from ..testset import assy as TA
    out = Path(out)
    work = out / "_work"
    TA.make_assembly(MOCK, out / "drawings", work)
    TA.write_part_models(MOCK, out / "models", work)
    folder = out / "drawings" / MOCK
    ans = folder / "assembly.answer.json"
    if ans.exists():
        ans.rename(out / "assembly.answer.json")
    rep = AR.assemble(folder, out / "assembly", models=out / "models")
    tags = out / "tags.csv"
    with open(tags, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["node_id", "tag", "label", "warn", "alarm"])
        w.writerows(TAGS)
    return {"glb": out / "assembly" / "assembly.glb", "tags": tags, "drawings": folder, "report": rep}


def make_photo_trial(out: Path, px: int = 900) -> dict:
    """mock 설비 정면 그림(사진 대신) + 정답 부위 상자(mm)."""
    import cadquery as cq

    from ..cad import export as E
    from ..testset import assy as TA
    from .photo import render_front
    out = Path(out)
    work = out / "_work"
    cache: dict = {}
    spec = TA.ASSEMBLIES[MOCK]
    cols = [(0.55, 0.6, 0.68), (0.75, 0.55, 0.35), (0.35, 0.45, 0.75), (0.6, 0.7, 0.5)]
    parts, truth = [], []
    for k, (no, model, name, dwg, rev, typ, has, poss) in enumerate(spec["parts"]):
        s = TA._solid(model, work, cache)
        for pz in poss:
            t = s.translate(cq.Vector(*pz[:3]))
            parts.append((name, t, cols[k % len(cols)]))
            bb = t.BoundingBox()
            truth.append({"name": name, "box": [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax]})
    comp = cq.Compound.makeCompound([p[1] for p in parts]).BoundingBox()
    for t in truth:
        t["box"] = [round(t["box"][i] - (comp.xmin, comp.ymin, comp.zmin)[i % 3], 3) for i in range(6)]
    img, info = render_front(parts, out / "front.png", px)
    _ = E
    return {"image": img, "truth": truth, "width_mm": round(comp.xlen, 3), "render": info}
