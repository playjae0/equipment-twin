"""D2 지저분한 mock 묶음: 실제 도면 폴더처럼 섞인 경우. prep 채점(eval-prep)용.

묶음 폴더 `<kind>_d2_s<seed:03d>/` (기본 루트 mock/out_d2):
- 본 설비 도면(D1 그대로) — 단 외형도(GA) 파일은 한 장에 다른 설비 GA 도곽이 옆에 붙고, 도곽 밖에
  메모 글자·개정 표·손 스케치(상세도 흉내)가 더해진다(본 설비 도형의 id·좌표는 그대로).
- 다른 설비 도면 1장(관계없는 파일, 다른 도번 묶음)
- 같은 설비의 일반 주기 도면 1장(글자뿐, 3D화 어려움)
- labels.json·spec.json: 본 설비 D1 정답 그대로(범위를 맞게 자르면 D1과 같은 결과가 나와야 한다)
- prep_labels.json: 파일별 정답(use, feasibility, crop), 정답 prep.json
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import ezdxf
from ezdxf import bbox as ebbox
from ezdxf.addons import Importer

from .build import _dumps, _fix_class_order, _normalize_floats, render_bundle

OTHER = {"m1": "m2", "m2": "m1"}
D2_ROOT = Path(__file__).resolve().parent / "out_d2"


def bundle_name_d2(kind: str, seed: int) -> str:
    return f"{kind}_d2_s{seed:03d}"


def _doc(text: str):
    return ezdxf.read(io.StringIO(text))


def _text(doc) -> str:
    _fix_class_order(doc)
    buf = io.StringIO()
    doc.write(buf)
    return _normalize_floats(buf.getvalue())


def _ext(doc) -> Tuple[float, float, float, float]:
    e = ebbox.extents(doc.modelspace(), fast=True)
    return (e.extmin.x, e.extmin.y, e.extmax.x, e.extmax.y)


def _ga(files: Dict[str, str], lab: dict) -> str:
    return next(sh["file"] for sh in lab["sheets"] if sh["type"] == "ga")


def _table(msp, x0, y0, widths, rows, rh, layer, h):
    xs = [x0]
    for w in widths:
        xs.append(xs[-1] + w)
    for i in range(len(rows) + 1):
        msp.add_line((x0, y0 - i * rh), (xs[-1], y0 - i * rh), dxfattribs={"layer": layer})
    for x in xs:
        msp.add_line((x, y0), (x, y0 - len(rows) * rh), dxfattribs={"layer": layer})
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            if cell:
                msp.add_text(cell, height=h, dxfattribs={"layer": layer}).set_placement((xs[j] + 8, y0 - i * rh - rh + 12))


def compose_ga(main_text: str, foreign_text: Optional[str], seed: int) -> Tuple[str, dict]:
    """본 GA 문서에 (있으면) 다른 설비 GA를 오른쪽에 붙이고, 도곽 밖에 메모·개정 표·스케치를 더한다."""
    doc = _doc(main_text)
    main_box = _ext(doc)
    msp = doc.modelspace()
    foreign_box = None
    if foreign_text is not None:
        src = _doc(foreign_text)
        fb = _ext(src)
        before = {e.dxf.handle for e in msp}
        imp = Importer(src, doc)
        imp.import_modelspace()
        imp.finalize()
        dx = main_box[2] + 1500.0 - fb[0]
        dy = main_box[1] - fb[1]
        for e in msp:
            if e.dxf.handle not in before:
                e.translate(dx, dy, 0)
        foreign_box = [fb[0] + dx, fb[1] + dy, fb[2] + dx, fb[3] + dy]
    if "MEMO" not in doc.layers:
        doc.layers.add("MEMO")
    h = 40.0
    x0, y0 = main_box[0], main_box[1] - 600.0
    memo = ["메모: 2019 개조 때 유닛 위치 변경 검토 (현장 확인 필요)",
            "NOTE: CHECK INTERFERENCE WITH NEIGHBOR LINE",
            f"참고 도면 REF-{seed:03d} 별도 보관"]
    for i, s in enumerate(memo):
        msp.add_text(s, height=h, dxfattribs={"layer": "MEMO"}).set_placement((x0, y0 - i * 80))
    # 개정 표(도곽 밖)
    _table(msp, x0 + 3200, y0 + 40, [150, 400, 300], [["REV", "DESC", "DATE"], ["A", "INITIAL", "2018-03-02"],
                                                      ["B", "UNIT MOVE", "2019-11-20"]], 60, "MEMO", 30)
    # 손 스케치(상세도 흉내): 원·사각형·선 몇 개
    sx, sy = main_box[0] + 400, main_box[1] - 1500
    msp.add_circle((sx, sy), 150, dxfattribs={"layer": "MEMO"})
    msp.add_lwpolyline([(sx + 300, sy - 120), (sx + 700, sy - 120), (sx + 700, sy + 120), (sx + 300, sy + 120)],
                       close=True, dxfattribs={"layer": "MEMO"})
    for k in range(4):
        msp.add_line((sx + 800 + 60 * k, sy - 150), (sx + 860 + 60 * k, sy + 150), dxfattribs={"layer": "MEMO"})
    msp.add_text("DETAIL A (1:2)", height=35, dxfattribs={"layer": "MEMO"}).set_placement((sx - 150, sy - 260))
    return _text(doc), {"main_box": list(main_box), "foreign_box": foreign_box}


def notes_sheet(drawing_no: str, eq_name: str) -> str:
    """글자뿐인 일반 주기 도면(도곽·표제란 있음)."""
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    doc.layers.add("FRAME")
    doc.layers.add("TXT")
    msp.add_lwpolyline([(0, 0), (4200, 0), (4200, 2970), (0, 2970)], close=True, dxfattribs={"layer": "FRAME"})
    lines = ["GENERAL NOTES", "1. ALL DIMENSIONS IN MM.", "2. 도장: 지정 색상 따름.", "3. 용접부는 사상 처리.",
             "4. 볼트 체결 토크는 표준서 따름.", "5. 안전 커버 별도 도면 참조."]
    for i, s in enumerate(lines):
        msp.add_text(s, height=60 if i == 0 else 40, dxfattribs={"layer": "TXT"}).set_placement((300, 2600 - i * 120))
    _table(msp, 3000, 600, [250, 700], [["DWG NO", drawing_no], ["TITLE", "GENERAL NOTES"],
                                        ["EQUIPMENT", eq_name]], 60, "FRAME", 30)
    return _text(doc)


def render_messy(kind: str, seed: int) -> Dict[str, str]:
    main = render_bundle(kind, "d1", seed)
    lab = json.loads(main["labels.json"])
    eq = lab["meta"]["equipment_id"]
    spec = json.loads(main["spec.json"])
    ok = OTHER[kind]
    foreign = render_bundle(ok, "d1", seed + 50)
    flab = json.loads(foreign["labels.json"])
    unrel = render_bundle(ok, "d1", seed + 70)
    ulab = json.loads(unrel["labels.json"])
    ga = _ga(main, lab)
    files = {k: v for k, v in main.items() if k.endswith(".dxf")}
    with_foreign = seed % 3 != 2      # 3묶음 중 2개는 다른 설비 GA가 옆에 붙고, 1개는 메모·스케치만
    files[ga], boxes = compose_ga(main[ga], foreign[_ga(foreign, flab)] if with_foreign else None, seed)
    ugf = _ga(unrel, ulab)
    files[ugf] = unrel[ugf]
    notes = f"{eq}-900.dxf"
    files[notes] = notes_sheet(f"{eq}-900", spec["equipment"]["name"])
    truth: Dict[str, dict] = {}
    for sh in lab["sheets"]:
        truth[sh["file"]] = {"use": True, "feasibility": "auto", "crop": None}
    truth[ga] = {"use": True, "feasibility": "needs_region", "crop": [round(v, 3) for v in boxes["main_box"]],
                 "foreign_box": [round(v, 3) for v in boxes["foreign_box"]] if with_foreign else None,
                 "foreign_drawing_no": next(s["sheet_no"] for s in flab["sheets"] if s["type"] == "ga")
                 if with_foreign else None}
    truth[ugf] = {"use": False, "feasibility": "auto", "crop": None}
    truth[notes] = {"use": False, "feasibility": "hard", "crop": None}
    prep = {"version": 1, "group": eq,
            "sheets": [{"file": f, "crop": t["crop"], "name": None} for f, t in sorted(truth.items()) if t["use"]]}
    files["labels.json"] = main["labels.json"]
    files["spec.json"] = main["spec.json"]
    files["prep_labels.json"] = _dumps({"meta": {"generator": "messy-1", "kind": kind, "seed": seed,
                                                 "equipment_id": eq, "base": "d1"},
                                        "group": eq, "files": dict(sorted(truth.items())), "prep": prep})
    return files


def write_messy(root: Path, kind: str, seed: int) -> Path:
    d = Path(root) / bundle_name_d2(kind, seed)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.iterdir():
        if old.is_file():
            old.unlink()
    old = ezdxf.options.write_fixed_meta_data_for_testing
    ezdxf.options.write_fixed_meta_data_for_testing = True
    try:
        files = render_messy(kind, seed)
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = old
    for name, content in files.items():
        (d / name).write_bytes(content.encode("utf-8"))
    return d


def gen_all(root: Path = D2_ROOT, seeds: List[int] = list(range(20)), kinds=("m1", "m2")) -> List[Path]:
    return [write_messy(root, k, s) for k in kinds for s in seeds]
