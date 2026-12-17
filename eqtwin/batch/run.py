"""일괄 실행: 기준 폴더 아래 설비 폴더(설비 1대 = DXF·DWG 폴더 1개)를 차례로 돌린다.

설비마다 CLI `pipeline`과 같은 파일을 <출력>/<설비 폴더 이름>/에 쓰고, 결과를 batch.json 한 파일로 모은다.
설비 1대가 실패해도(예외 포함) 기록만 남기고 다음 설비로 넘어간다. batch.json은 사내 보관용이며
반출은 `export-summary`가 batch.json에서 숫자·코드만 골라 만든다(eqtwin.batch.export).
"""
from __future__ import annotations

import json
import platform
import sys
import time
import traceback
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .. import __version__
from ..pipeline.session import RunOptions, run_bundle, write_outputs
from .codes import EQUIPMENT_CODES, LLM_OUTCOME, exception_code

BATCH_FILE = "batch.json"
ITEM_FILE = "batch_item.json"
LABELS = "labels.json"


def _has_drawings(p: Path) -> bool:
    return p.is_dir() and any(f.suffix.lower() in (".dxf", ".dwg") for f in p.iterdir() if f.is_file())


def find_equipment(root: Path) -> List[Path]:
    """root 자체에 도면이 있으면 [root], 아니면 도면이 든 하위 폴더(이름순). 빈 하위 폴더도 실패 기록용으로 포함."""
    root = Path(root)
    if _has_drawings(root):
        return [root]
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def site_stats(res, trace: Optional[List[dict]]) -> Dict[str, dict]:
    """자리별 호출 수·채택·임시값·사람 큐·주체별·LLM 결과 코드. 범위(scope) 이름은 남기지 않는다."""
    st: Dict[str, dict] = {}

    def row(site: str) -> dict:
        return st.setdefault(site, {"calls": 0, "accepted": 0, "provisional": 0, "human": 0, "by_resolver": {},
                                    "llm": {}, "conf_sum": 0.0, "conf_n": 0})

    for o in res.outcomes:
        r = row(o.site)
        r["calls"] += 1
        r["accepted"] += int(bool(o.accepted))
        r["provisional"] += int(bool(o.provisional))
        if o.confidence is not None:
            r["conf_sum"] += float(o.confidence)
            r["conf_n"] += 1
    for c in res.runner.log.calls:
        r = row(c.site_id)
        r["by_resolver"][c.resolver] = r["by_resolver"].get(c.resolver, 0) + 1
    for v in res.runner.queue.items.values():
        row(v.site_id)["human"] += 1
    for t in trace or []:
        code = LLM_OUTCOME.get(t.get("outcome") or "", None)
        if code:
            r = row(t["site"])
            r["llm"][code] = r["llm"].get(code, 0) + 1
    return st


def score_labels(res, lab: dict) -> Dict[str, dict]:
    """정답 레이블(labels.json 형식)과 통로 결과 비교. 자리별 n·점수 합·일치·불일치·없음."""
    from ..pipeline import context as C
    from ..score.site_scorers import score_labeled
    out: Dict[str, dict] = {}
    for site, scopes in (lab.get("sites") or {}).items():
        for scope, truth in scopes.items():
            pred = res.board.get(site, scope)
            ctx = None
            if site == "S03" and pred is not None:
                sd = res.bundle.sheet(scope.split(":", 1)[1])
                if sd is not None:
                    groups, _ = C.view_groups(sd, res.board)
                    ctx = {"view_groups": groups}
            try:
                sc = score_labeled(site, pred, truth, lab, scope, ctx)
            except Exception:  # noqa: BLE001 - 채점 실패는 불일치로 센다
                sc = 0.0
            r = out.setdefault(site, {"n": 0, "score_sum": 0.0, "correct": 0, "wrong": 0, "missing": 0})
            r["n"] += 1
            r["score_sum"] += sc
            if pred is None:
                r["missing"] += 1
            elif sc >= 1.0 - 1e-9:
                r["correct"] += 1
            else:
                r["wrong"] += 1
    return out


def _codes(summ: dict, ses, eq_out: Path) -> List[str]:
    codes: List[str] = []
    conv = ses.convert
    if conv:
        codes += sorted(conv.get("codes", {}))
    if summ.get("skipped_sheets"):
        codes.append("DXF_SKIPPED")
    if summ.get("no_units"):
        codes.append("NO_UNITS")
    elif ses.result.spec is None or summ.get("error") and not str(summ["error"]).startswith("glb:"):
        codes.append("PIPELINE_ERROR")
    if ses.result.spec is not None and not summ.get("no_units") and not (eq_out / "model.glb").exists():
        codes.append("GLB_FAIL")
    if summ.get("validation_errors"):
        codes.append("SPEC_INVALID")
    if summ.get("edit_error"):
        codes.append("EDIT_ERROR")
    if summ.get("verify_sheets") and summ.get("verify_ok", 0) < summ["verify_sheets"]:
        codes.append("VERIFY_FAIL")
    if summ.get("diag"):
        codes.append("DIAG_PASS" if summ["diag"].get("status") == "pass" else "DIAG_HANDOFF")
    if summ.get("human_queue"):
        codes.append("HUMAN_PENDING")
    if ses.result.spec is not None and not any(c in codes for c in ("PIPELINE_ERROR", "SPEC_INVALID", "VERIFY_FAIL",
                                                                    "GLB_FAIL", "NO_UNITS")):
        codes.insert(0, "OK")
    return codes


def auto_prep(src: Path, eq_out: Path, cfg: dict, opts: RunOptions) -> dict:
    """설비 폴더 조사 → 제안 prep.json(eq_out). 반환: 숫자만(고른 도면·범위·어려움·사람 확인)."""
    from ..cli import _llm_resolver
    from ..io.dwg import prepare_drawings
    from ..pipeline.prep import PREP_FILE, save_prep
    from ..pipeline.survey import survey, write_survey
    eq_out.mkdir(parents=True, exist_ok=True)
    dxf_dir, _ = prepare_drawings(src, eq_out, cfg.get("dwg") or {})
    sv = survey(dxf_dir, cfg, llm=_llm_resolver(cfg, opts.llm, eq_out / "prep", None, None))
    write_survey(sv, eq_out)
    if sv["prep"]["sheets"]:
        save_prep(eq_out / PREP_FILE, sv["prep"])
    c = sv["counts"]
    return {"files": c["files"], "selected": c["selected"], "needs_region": c["needs_region"], "hard": c["hard"],
            "cropped": sum(1 for x in sv["prep"]["sheets"] if x.get("crop")), "queue": len(sv["queue"])}


def run_one(src: Path, eq_out: Path, cfg: dict, opts: RunOptions, fixture_auto: bool,
            prep_auto: bool = False) -> dict:
    t0 = time.time()
    item: dict = {"name": src.name, "codes": [], "seconds": 0.0, "summary": None, "sites": {}, "score": None,
                  "labeled": (src / LABELS).exists(), "error": None, "exception": None}
    lab = None
    if item["labeled"]:
        try:
            lab = json.loads((src / LABELS).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            lab = None
            item["labeled"] = False
    o = opts
    if fixture_auto and item["labeled"]:
        o = replace(opts, fixture=str(src / LABELS))
        if (opts.llm or cfg["llm"].get("client")) == "mock":
            o = replace(o, fixture_sites="")       # mock LLM: 정답은 oracle로만, 자리를 직접 채우지 않음
    try:
        if prep_auto:
            from ..io.dwg import explain, scan_input
            from ..pipeline.session import NoDrawingsError
            sc = scan_input(src)
            if sc["reason"]:
                raise NoDrawingsError(explain(sc), sc["reason"])
            item["prep"] = auto_prep(src, eq_out, cfg, o)
            if not item["prep"]["selected"]:
                raise NoDrawingsError(f"도면 조사: 3D로 만들 도면을 고르지 못함(어려움 {item['prep']['hard']}장)",
                                      "PREP_EMPTY")
            o = replace(o, prep=str(eq_out / "prep.json"))
        ses = run_bundle(src, cfg, o, out=eq_out)
        summ = write_outputs(ses, eq_out)
        item["summary"] = {k: summ.get(k) for k in ("units", "site_calls", "accepted", "provisional", "human_queue",
                                                     "open_issues", "verify_ok", "verify_sheets", "min_view_iou",
                                                     "diag", "validation_errors", "skipped_sheets", "error", "no_units")}
        item["summary"]["sheets"] = len(summ.get("sheets") or [])
        item["codes"] = _codes(summ, ses, eq_out)
        item["sites"] = site_stats(ses.result, getattr(ses.resolver, "trace", None))
        if lab is not None:
            item["score"] = score_labels(ses.result, lab)
        if ses.convert:
            item["convert"] = {"converter": ses.convert.get("converter"), "codes": ses.convert.get("codes")}
    except FileNotFoundError as e:
        msg = str(e)
        code = getattr(e, "code", "NO_DRAWINGS")
        if code == "NOT_DRAWING_FILE":
            code = "NO_DRAWINGS"
        item["codes"] = [code if code in EQUIPMENT_CODES else "NO_DRAWINGS"]
        item["error"] = msg
    except Exception as e:  # noqa: BLE001 - 설비 1대의 실패가 일괄 실행을 멈추지 않게
        item["codes"] = ["EXCEPTION"]
        item["exception"] = exception_code(e)
        item["error"] = "".join(traceback.format_exception_only(type(e), e)).strip()[:2000]
        (eq_out / "error.txt").parent.mkdir(parents=True, exist_ok=True)
        (eq_out / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    item["seconds"] = round(time.time() - t0, 2)
    return item


def run_batch(root: Path, out: Path, cfg: dict, opts: RunOptions, fixture_auto: bool = False,
              limit: Optional[int] = None, only: Optional[List[str]] = None, resume: bool = False,
              log: Callable[[str], None] = print, prep_auto: bool = False) -> dict:
    root, out = Path(root), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    eqs = find_equipment(root)
    # 결과 폴더(--out)가 기준 폴더 안에 있으면 설비로 세지 않는다
    outr = out.resolve()
    eqs = [p for p in eqs if p.resolve() != outr and outr not in p.resolve().parents]
    if only:
        eqs = [p for p in eqs if p.name in set(only)]
    if limit:
        eqs = eqs[:limit]
    t0 = time.time()
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    items: List[dict] = []
    for i, src in enumerate(eqs, 1):
        eq_out = out / src.name
        prev = eq_out / ITEM_FILE
        item = None
        if resume and prev.exists():
            try:
                item = json.loads(prev.read_text(encoding="utf-8"))
                if "EXCEPTION" in item.get("codes", []):
                    item = None
            except Exception:  # noqa: BLE001
                item = None
        if item is None:
            item = run_one(src, eq_out, cfg, opts, fixture_auto, prep_auto)
            eq_out.mkdir(parents=True, exist_ok=True)
            prev.write_text(json.dumps(item, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
            reused = ""
        else:
            reused = " (이전 결과)"
        item["alias"] = f"E{i:03d}"
        items.append(item)
        s = item.get("summary") or {}
        log(f"[{i}/{len(eqs)}] {item['alias']} {src.name}: {' '.join(item['codes'])} "
            f"유닛 {s.get('units', 0)}, 사람 확인 {s.get('human_queue', 0)}, "
            f"대조 {s.get('verify_ok', 0)}/{s.get('verify_sheets', 0)}, {item['seconds']} s{reused}"
            + (f" | 도면 조사: {item['prep']['selected']}/{item['prep']['files']}장 고름, 범위 {item['prep']['cropped']}, "
               f"어려움 {item['prep']['hard']}" if item.get("prep") else ""))
        if not item.get("summary") and item.get("error") and "EXCEPTION" not in item["codes"]:
            log(f"    {item['error']}")
        elif "NO_UNITS" in item["codes"] and s.get("error"):
            log(f"    {s['error']}")
    counts: Dict[str, int] = {}
    for it in items:
        for c in it["codes"]:
            counts[c] = counts.get(c, 0) + 1
    rep = {
        "format": "eqtwin-batch/1", "tool_version": __version__, "started": started,
        "seconds": round(time.time() - t0, 1), "root": str(root),
        "environment": {"python": f"{sys.version_info.major}.{sys.version_info.minor}", "os": platform.system()},
        "run": {"llm_client": opts.llm or cfg["llm"].get("client", "none"),
                "dwg_converter": (cfg.get("dwg") or {}).get("converter", "none"),
                "diag": bool((cfg.get("diag") or {}).get("enabled", False)) if opts.diag is None else bool(opts.diag),
                "fixture": bool(fixture_auto), "prep_auto": bool(prep_auto)},
        "counts": {"equipment": len(items), "completed": sum(1 for it in items if it.get("summary") and not {"PIPELINE_ERROR", "NO_UNITS"} & set(it.get("codes", []))),
                   "by_code": counts},
        "items": items,
    }
    (out / BATCH_FILE).write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    return rep
