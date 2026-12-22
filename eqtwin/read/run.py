"""DXF 한 장 → 읽기 결과(drawing.json, regions.json, 부품별 summary·dwg)."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List

from ..io.sheet import load
from . import entities as EN
from . import pre as PR
from . import sheet as SH

KIND_TO_UI = {"view": "view", "section": "section", "detail": "detail", "iso": "iso", "title": "title",
              "table": "table"}


def read_doc(doc) -> dict:
    """읽기 결과. code: READ_OK(부품 1개 이상)·READ_EMPTY(형상 없음·부품 없음). warnings: 파일·시트 단위 경고.

    선택 정보·보조 계산의 실패는 경고로 바꾸고 끝까지 간다(계획서 09 원칙 8)."""
    s0 = EN.read_doc(doc)
    s1 = SH.read_sheets(s0)
    tol = s1["tol"]
    ext = s1.get("extent") or [0, 0, 1, 1]
    touch = 0.002 * math.hypot(ext[2] - ext[0], ext[3] - ext[1])
    warns: List[dict] = list(s1.get("warnings", []))
    for sh in s1["sheets"]:
        warns += [dict(w, sheet=sh["id"]) for w in sh.get("warnings", [])]
    if not any(e["type"] in ("line", "arc", "circle") for e in s0["entities"]) and s0.get("paper_n", 0) > 0:
        warns.append({"code": "paperspace_only"})
    parts = []
    for sh in s1["sheets"]:
        for step, fn in (("balloon_error", lambda: PR.attach_balloons(sh, touch)),
                         ("text_error", lambda: PR.sheet_texts(sh, sh.get("texts", []), touch))):
            try:
                fn()
            except Exception as e:   # noqa: BLE001 - 풍선·표제란 문자는 선택 정보
                warns.append({"code": step, "sheet": sh["id"], "error": type(e).__name__})
        for p in sh["parts"]:
            try:
                a = PR.analyse_part(sh, p, tol, s0)
            except Exception as e:   # noqa: BLE001 - 부품 하나의 분석 실패는 그 부품만 비움
                a = PR.empty_part(sh, p, f"{type(e).__name__}")
            parts.append({"sheet": sh["id"], "part": p["id"], "summary": a["summary"], "dwg": a["dwg"],
                          "geom": a["geom"], "views": p["views"]})
    code = "READ_OK" if parts else "READ_EMPTY"
    return {"s0": s0, "s1": s1, "parts": parts, "code": code, "warnings": warns}


def read_file(path) -> dict:
    return read_doc(load(path))


def regions(res: dict) -> List[dict]:
    """UI 영역 형식 {box, kind, label, part}."""
    out = []
    for sh in res["s1"]["sheets"]:
        for p in sh["parts"]:
            for n, v in p["views"].items():
                out.append({"box": [round(x, 4) for x in v["box"]], "kind": KIND_TO_UI.get(v["kind"], "other"),
                            "label": n, "part": f"{sh['id']}.{p['id']}"})
        for r in sh["regions"]:
            out.append({"box": [round(x, 4) for x in r["box"]], "kind": KIND_TO_UI.get(r["kind"], "other"),
                        "label": r["kind"], "part": ""})
    return out


def drawing_json(res: dict) -> dict:
    """S0·S1 결과에서 기하 원본을 뺀 요약(그림 그리기·검토용)."""
    s0 = res["s0"]
    from collections import Counter
    roles = Counter((e["type"], e["role"]) for e in s0["entities"])
    sheets = []
    for sh in res["s1"]["sheets"]:
        sheets.append({"id": sh["id"], "box": [round(x, 4) for x in sh["box"]], "whole": sh["whole"],
                       "method": sh["method"], "method_evidence": sh["method_evidence"],
                       "parts": [{"id": p["id"], "views": {n: {"kind": v["kind"], "box": [round(x, 4) for x in v["box"]],
                                                               "scale": v["scale"], "scale_why": v["scale_why"]}
                                                           for n, v in p["views"].items()}} for p in sh["parts"]],
                       "regions": sh["regions"], "bom": sh["bom"],
                       "balloons": [b.get("link") for b in sh["balloons"]], "align": sh["align"]})
    return {"code": res.get("code", "READ_OK"), "warnings": res.get("warnings", []),
            "entities": len(s0["entities"]), "skipped": s0["skipped"],
            "roles": {f"{t}/{r}": n for (t, r), n in sorted(roles.items())}, "sheets": sheets}


def write(res: dict, out_dir) -> Dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    (out / "drawing.json").write_text(json.dumps(drawing_json(res), ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "regions.json").write_text(json.dumps(regions(res), ensure_ascii=False, indent=1), encoding="utf-8")
    summ = {f"{p['sheet']}.{p['part']}": p["summary"] for p in res["parts"]}
    dwg = {f"{p['sheet']}.{p['part']}": p["dwg"] for p in res["parts"]}
    (out / "summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "dwg.json").write_text(json.dumps(dwg, ensure_ascii=False, indent=1), encoding="utf-8")
    for k in ("drawing", "regions", "summary", "dwg"):
        files[k] = str(out / f"{k}.json")
    return files
