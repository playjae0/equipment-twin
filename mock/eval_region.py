"""R12 상자 지정·제안 카드 채점(mock eval-region). 계획서 docs/plan/04 5장.

사람 손 대신 정답(labels.json)의 bbox를 "사람이 그린 상자"로 쓴다.

- S02 상자: 정답 뷰 bbox를 하나씩 그려 만든 답이 정답 뷰(종류·범위)와 같은 도면 비율
- S07 상자: 정답 유닛·뷰 bbox를 하나씩 그려 만든 엔티티 목록이 정답과 같은 (유닛, 뷰) 비율, 판정 불가(ties) 수
- 상자 흐름: S02·S07을 사람 자리로 돌려(resolver_override) 상자로만 답한 명세 = 규칙으로 만든 명세(출처 칸 제외)
- 카드 흐름: mock LLM이 맞는 값을 낮은 신뢰도로(right_low) 낸 제안을 [OK]만 눌러 큐 0, 명세 = 기준 명세
"""
from __future__ import annotations

import collections
import copy
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.pipeline.prep import iou
from eqtwin.pipeline.session import RunOptions
from eqtwin.ui.regions import apply_s02, apply_s07
from eqtwin.ui.workbench import Workbench


def _spec(wb: Workbench) -> Optional[dict]:
    """비교용 명세(출처 칸 제외: 호출 번호는 실행마다 달라짐)."""
    sp = wb.res.spec
    if sp is None:
        return None
    d = sp.model_dump(mode="json")
    for u in d.get("units") or []:
        u.pop("provenance", None)
    return d


def s02_boxes(lab: dict) -> Dict[str, bool]:
    out = {}
    for sc, v in (lab["sites"].get("S02") or {}).items():
        cur = None
        for vv in v["views"]:
            cur = apply_s02(cur, vv["bbox"], vv["kind"], vv.get("label"))
        got = sorted((x["kind"], tuple(round(c, 2) for c in x["bbox"])) for x in cur["views"])
        want = sorted((x["kind"], tuple(round(c, 2) for c in x["bbox"])) for x in v["views"])
        out[sc] = got == want
    return out


def s07_boxes(bundle: Path, lab: dict) -> dict:
    c = collections.Counter()
    for sc, v in (lab["sites"].get("S07") or {}).items():
        ir = parse_dxf(bundle / f"{sc[6:]}.dxf").ir
        views = lab["sites"]["S02"][sc]["views"]
        cur = None
        ties = set()
        for u in v["units"]:
            for vid, bb in u["view_bbox"].items():
                cur = apply_s07(cur, ir, views, bb, u["unit_key"], vid)
                ties |= {k for t in cur.pop("_ties") for k in t}
        got = {u["unit_key"]: u["view_entities"] for u in cur["units"]}
        for u in v["units"]:
            for vid, ents in u["view_entities"].items():
                c["total"] += 1
                c["ok"] += sorted(ents) == sorted(got[u["unit_key"]].get(vid, []))
        c["ties"] += len(ties)
    return dict(c)


def box_flow(bundle: Path, cfg: dict, work: Path, base: Optional[dict]) -> dict:
    """S02·S07을 사람 자리로 → 상자로만 답 → 명세 비교."""
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    c = copy.deepcopy(cfg)
    c.setdefault("sites", {})["resolver_override"] = {"S02": ["human"], "S07": ["human"]}
    wb = Workbench(c, work)
    wb.open(bundle, RunOptions(llm="none", fixture=str(bundle / "labels.json")))
    n_box, rounds, ties = 0, 0, 0
    for site in ("S02", "S07"):
        keys = [q["key"] for q in wb.queue() if q["site"] == site and not q["answered"]]
        for key in keys:
            sc = key.split("|", 1)[1]
            if site == "S02":
                for vv in lab["sites"]["S02"][sc]["views"]:
                    r = wb.box_answer(key, vv["bbox"], vv["kind"], vv.get("label"))
                    n_box += 1
            else:
                for u in lab["sites"]["S07"][sc]["units"]:
                    for bb in u["view_bbox"].values():
                        r = wb.box_answer(key, bb, unit_key=u["unit_key"])     # 뷰는 상자 중심으로 찾게 둔다
                        n_box += 1
                        ties += len(r["ties"])
        if keys:
            wb.rerun()
            rounds += 1
    left = wb.open_items()
    spec = _spec(wb)
    return {"boxes": n_box, "rounds": rounds, "ties": ties, "left": left, "spec_ok": spec is not None and spec == base}


def ok_flow(bundle: Path, cfg: dict, work: Path, base: Optional[dict]) -> dict:
    """LLM 자리가 맞는 값을 낮은 신뢰도로 → 큐 → [OK]만."""
    c = copy.deepcopy(cfg)
    c["llm"].setdefault("mock", {}).update(error_rate=1.0, kinds=["right_low"])
    wb = Workbench(c, work)
    wb.open(bundle, RunOptions(llm="mock", fixture=str(bundle / "labels.json"), fixture_sites=""))
    q = wb.queue()
    n_q, n_ok = len(q), sum(1 for x in q if x["can_ok"])
    reran = False
    for x in q:
        if x["can_ok"]:
            reran = wb.answer_ok(x["key"])["rerun"] or reran
    spec = _spec(wb)
    return {"queue": n_q, "can_ok": n_ok, "reran": reran, "left": wb.open_items(),
            "spec_ok": spec is not None and spec == base}


def eval_bundle(bundle: Path, cfg: dict) -> dict:
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    td = Path(tempfile.mkdtemp(prefix="eqtwin_region_"))
    try:
        wb = Workbench(cfg, td / "base")
        wb.open(bundle, RunOptions(llm="none", fixture=str(bundle / "labels.json")))
        base = _spec(wb)
        s02 = s02_boxes(lab)
        return {"bundle": bundle.name, "diff": bundle.name.split("_")[1],
                "s02": {"sheets": len(s02), "ok": sum(s02.values())}, "s07": s07_boxes(bundle, lab),
                "box_flow": box_flow(bundle, cfg, td / "box", base), "ok_flow": ok_flow(bundle, cfg, td / "ok", base)}
    finally:
        shutil.rmtree(td, ignore_errors=True)


def eval_all(root: Path, cfg: dict, limit: int = 0) -> dict:
    t = time.time()
    dirs = sorted(p for p in Path(root).iterdir() if (p / "labels.json").exists())
    if limit:
        dirs = dirs[:limit]
    rows = [eval_bundle(d, cfg) for d in dirs]
    summ: dict = {"bundles": len(rows)}
    for d in sorted({r["diff"] for r in rows}):
        rs = [r for r in rows if r["diff"] == d]
        summ[d] = {
            "bundles": len(rs),
            "s02_sheets": sum(r["s02"]["sheets"] for r in rs), "s02_ok": sum(r["s02"]["ok"] for r in rs),
            "s07_unit_views": sum(r["s07"].get("total", 0) for r in rs),
            "s07_ok": sum(r["s07"].get("ok", 0) for r in rs), "s07_ties": sum(r["s07"].get("ties", 0) for r in rs),
            "box_flow_spec_ok": sum(r["box_flow"]["spec_ok"] for r in rs),
            "box_flow_left": sum(r["box_flow"]["left"] for r in rs),
            "ok_flow_queue": sum(r["ok_flow"]["queue"] for r in rs),
            "ok_flow_can_ok": sum(r["ok_flow"]["can_ok"] for r in rs),
            "ok_flow_left": sum(r["ok_flow"]["left"] for r in rs),
            "ok_flow_spec_ok": sum(r["ok_flow"]["spec_ok"] for r in rs),
        }
    summ["seconds"] = round(time.time() - t, 1)
    return {"summary": summ, "bundles": rows}


def passed(rep: dict) -> Dict[str, bool]:
    """통과 기준(계획서): S02 상자 전부, D0 S07 상자 전부·상자 흐름 명세 전부, 카드 흐름 큐 0·명세 전부."""
    s = rep["summary"]
    d0 = s.get("d0") or {}
    allv = [v for k, v in s.items() if isinstance(v, dict)]
    return {
        "S02 상자 = 정답 뷰": all(v["s02_ok"] == v["s02_sheets"] for v in allv),
        "D0 S07 상자 = 정답 유닛 요소": bool(d0) and d0["s07_ok"] == d0["s07_unit_views"],
        "D0 상자만으로 명세 = 기준": bool(d0) and d0["box_flow_spec_ok"] == d0["bundles"],
        "제안 카드 OK만으로 큐 0": all(v["ok_flow_left"] == 0 and v["ok_flow_can_ok"] == v["ok_flow_queue"] for v in allv),
        "제안 카드 OK만으로 명세 = 기준": all(v["ok_flow_spec_ok"] == v["bundles"] for v in allv),
    }


def lines(rep: dict) -> List[str]:
    s = rep["summary"]
    out = [f"묶음 {s['bundles']}개, {s['seconds']} s"]
    for d, v in s.items():
        if not isinstance(v, dict):
            continue
        out.append(f"[{d}] S02 상자 {v['s02_ok']}/{v['s02_sheets']} 도면 · S07 상자 {v['s07_ok']}/{v['s07_unit_views']}"
                   f" (판정 불가 표시 {v['s07_ties']}) · 상자 흐름 명세 {v['box_flow_spec_ok']}/{v['bundles']}"
                   f" (남은 큐 {v['box_flow_left']}) · 카드 OK {v['ok_flow_can_ok']}/{v['ok_flow_queue']}"
                   f" → 남은 큐 {v['ok_flow_left']}, 명세 {v['ok_flow_spec_ok']}/{v['bundles']}")
    return out
