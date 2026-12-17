"""도면 조사(작업대 흐름 ①②): 폴더 도면마다 숫자 + 처리 가능성(S26) + 묶음 제안. prep-1

CLI `python run.py prep <폴더>`와 작업대 '도면 고르기'가 같은 함수를 쓴다(같은 입력 → 같은 survey.json·prep.json).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from ..io.dxf_parser import parse_dxf
from ..sites.base import SiteInput
from .prep import (PREP_VERSION, find_frames, frame_title, group_key, iter_drawings, prep_from_survey,
                   sheet_stats)

SURVEY_FILE = "survey.json"
SURVEY_VERSION = "survey-1"


def _runner(llm=None, answers: Optional[Dict[str, dict]] = None, overrides: Optional[dict] = None):
    from .run import default_runner
    r = default_runner(None, llm=llm)
    for s, kinds in (overrides or {}).items():
        r.overrides[s] = list(kinds)
    r.queue.answers.update(answers or {})
    return r


def judge(runner, stem: str, stats: dict, ir=None) -> dict:
    """S26 한 장. 반환: {verdict, reasons, regions, by, confidence, queued}."""
    ctx = {"stats": stats}
    if ir is not None:
        ctx["ir"] = ir       # LLM 그림 첨부용(규칙은 쓰지 않음)
    key = f"S26|sheet:{stem}"
    if key in runner.queue.answers:      # 사람이 판정·범위를 정했으면 규칙·LLM보다 먼저(R12: 사람이 그린 범위가 이김)
        return {**runner.queue.answers[key], "by": "human", "confidence": 1.0, "queued": False}
    d = runner.run(SiteInput(site_id="S26", scope_id=f"sheet:{stem}", context=ctx))
    out, by, conf = None, None, None
    if d.accepted:
        out = d.output.model_dump(mode="json")
        by = d.call.resolver if d.call is not None else "human"
        conf = d.call.confidence if d.call is not None else None
    else:
        call = next((c for c in reversed(runner.log.calls) if c.site_id == "S26" and c.scope_id == f"sheet:{stem}"
                     and c.output is not None and not c.errors), None)
        if call is not None:
            out, by, conf = dict(call.output), call.resolver + "(임시)", call.confidence
    out = out or {"verdict": "auto", "reasons": ["판정 없음 — 사람 확인 필요"], "regions": []}
    return {**out, "by": by, "confidence": conf, "queued": not d.accepted}


def survey(folder: Path, cfg: Optional[dict] = None, llm=None, answers: Optional[Dict[str, dict]] = None) -> dict:
    """DXF 폴더 조사. 파일마다 숫자·도곽·도번·S26 판정, 도번 묶음별 도곽 수, 제안 묶음·선택·범위."""
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    cfg = cfg or {}
    pcfg = cfg.get("prep") or {}
    pattern = pcfg.get("group_regex") or None
    runner = _runner(llm, answers, ((cfg.get("sites") or {}).get("resolver_override") or {}))
    files: List[dict] = []
    for p in iter_drawings(Path(folder)):
        row: dict = {"file": p.name, "stem": p.stem}
        try:
            ir = parse_dxf(p).ir
        except Exception as e:  # noqa: BLE001
            row.update({"error": f"{type(e).__name__}: {e}", "verdict": "hard", "reasons": ["도면을 읽지 못함"],
                        "regions": [], "frames": [], "selected": False, "crops": []})
            files.append(row)
            continue
        frames = find_frames(ir)
        st = sheet_stats(ir, frames)
        whole = frame_title(ir) if not frames else {"drawing_no": None, "title": None}
        for f in st["frames"]:
            f["group"] = group_key(f["drawing_no"], pattern)
        row["stats"] = {k: v for k, v in st.items() if k != "frames"}
        row["frames"] = st["frames"]
        row["drawing_no"] = whole["drawing_no"] if not frames else (st["frames"][0]["drawing_no"] if len(frames) == 1 else None)
        row["group"] = group_key(row["drawing_no"], pattern) if row["drawing_no"] else None
        row.update(judge(runner, p.stem, st, ir))
        files.append(row)
    # 묶음: 도번 앞부분별 도곽(또는 도곽 없는 파일) 수 — 처리 어려움(hard) 파일은 세지 않는다
    groups: Dict[str, dict] = {}
    for f in files:
        if f.get("verdict") == "hard" or f.get("error"):
            continue
        keys = [fr.get("group") for fr in f["frames"]] if f["frames"] else [f.get("group")]
        for k in keys:
            if not k:
                continue
            g = groups.setdefault(k, {"key": k, "frames": 0, "files": []})
            g["frames"] += 1
            if f["file"] not in g["files"]:
                g["files"].append(f["file"])
    order = sorted(groups.values(), key=lambda g: (-g["frames"], -len(g["files"]), g["key"]))
    proposed = order[0]["key"] if order else None
    for f in files:
        f["crops"] = []
        if f.get("error") or f.get("verdict") == "hard":
            f["selected"] = False
            f["why"] = "처리 어려움(hard) — 제외 제안" if not f.get("error") else "읽기 실패"
            continue
        if proposed is None:          # 도번을 하나도 못 읽음: 처리 가능한 도면 전부
            f["selected"] = True
            f["why"] = "도번을 읽지 못해 묶음 제안 없음 — 처리 가능한 도면 전부 선택"
        elif f["frames"]:
            mine = [fr for fr in f["frames"] if fr.get("group") == proposed]
            f["selected"] = bool(mine)
            f["why"] = (f"도번 묶음 {proposed}" if mine else
                        f"다른 묶음({', '.join(sorted({str(fr.get('group')) for fr in f['frames']}))})")
            if mine and f.get("verdict") == "needs_region":
                f["crops"] = [fr["bbox"] for fr in mine]
        else:
            f["selected"] = f.get("group") == proposed
            f["why"] = f"도번 묶음 {proposed}" if f["selected"] else f"다른 묶음({f.get('group') or '도번 없음'})"
        if f.get("by") == "human" and f.get("verdict") == "needs_region" and f.get("regions"):
            f["selected"] = True              # 사람이 범위를 그린 도면은 그 범위로 고른다(R12)
            f["crops"] = [list(r) for r in f["regions"]]
            f["why"] = "사람이 범위를 지정함"
        if f["selected"] and f.get("verdict") == "needs_region" and not f["crops"]:
            f["crops"] = [list(r) for r in (f.get("regions") or [])][:1]
    sv = {"version": SURVEY_VERSION, "folder": str(folder), "files": files, "groups": order,
          "proposed_group": proposed,
          "queue": [{"key": f"S26|sheet:{f['stem']}", "file": f["file"]} for f in files if f.get("queued")],
          "counts": {"files": len(files), "selected": sum(1 for f in files if f.get("selected")),
                     "auto": sum(1 for f in files if f.get("verdict") == "auto"),
                     "needs_region": sum(1 for f in files if f.get("verdict") == "needs_region"),
                     "hard": sum(1 for f in files if f.get("verdict") == "hard")}}
    sv["prep"] = prep_from_survey(sv)
    sv["prep"]["version"] = PREP_VERSION
    return sv


def write_survey(sv: dict, out: Path) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    p = out / SURVEY_FILE
    p.write_text(json.dumps(sv, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def survey_lines(sv: dict) -> List[str]:
    """CLI 출력 줄. 파일 1줄 = 판정·선택·이유."""
    lines = []
    for f in sv["files"]:
        mark = "고름" if f.get("selected") else "뺌"
        crop = f" 범위 {len(f['crops'])}" if f.get("crops") else ""
        why = "; ".join(f.get("reasons") or [])
        q = " [사람 확인]" if f.get("queued") else ""
        lines.append(f"  {f['file']}: {f.get('verdict')}{q} / {mark}{crop} — {f.get('why', '')} | {why}")
    c = sv["counts"]
    lines.append(f"합계 도면 {c['files']}, 고름 {c['selected']} (auto {c['auto']}, 범위 필요 {c['needs_region']}, "
                 f"어려움 {c['hard']}), 묶음 제안 {sv['proposed_group'] or '없음'}, 사람 확인 {len(sv['queue'])}")
    return lines
