"""반출용 요약: batch.json에서 숫자와 정해진 코드만 골라 새로 만든다.

들어가는 것: 설비 별칭(E001…), 판단 자리 id, 코드(eqtwin.batch.codes), 개수·비율·시간, 도구 버전.
들어가지 않는 것: 폴더·파일·도면 번호, 도면 안 글자, 좌표·치수 값, 이미지, 오류 메시지 원문, 모델·주소 설정.
만든 뒤 check_export가 키·글자 값·숫자 목록을 다시 검사하고, 위반이 하나라도 있으면 파일을 쓰지 않는다.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .. import __version__
from .codes import (ALIAS, DWG_CONVERTERS, EQUIPMENT_CODES, EXCEPTION_NAMES, LLM_CLIENTS, OS_NAMES, RESOLVERS,
                    SITE_CODES, SITE_ID)

FORMAT = "eqtwin-export-summary/1"
EXPORT_JSON = "export_summary.json"
EXPORT_MD = "export_summary.md"

_KEYS = {
    "format", "tool_version", "created", "environment", "python", "os", "run", "llm_client", "dwg_converter", "diag",
    "fixture", "seconds_total", "counts", "equipment", "completed", "labeled", "by_code", "codes", "id", "sheets",
    "units", "site_calls", "accepted", "provisional", "human_queue", "open_issues", "verify_ok", "verify_sheets",
    "min_view_iou", "seconds", "diag_iterations", "sites", "calls", "human", "by_resolver", "llm", "conf_mean",
    "score", "n", "mean", "correct", "wrong", "missing", "wrong_sites", "site", "errors", "exceptions",
    "exception", "totals", "code_legend",
}
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$")
_PY = re.compile(r"^3\.\d{1,2}$")
_VER = re.compile(r"^\d+\.\d+\.\d+$")
_ALLOWED_TEXT = set(EQUIPMENT_CODES) | set(SITE_CODES) | set(RESOLVERS) | set(LLM_CLIENTS) | set(DWG_CONVERTERS) \
    | set(OS_NAMES) | EXCEPTION_NAMES | {FORMAT}


def _enum(v: Any, allowed, other: str = "Other") -> str:
    return v if v in allowed else other


def _num(v: Any, nd: int = 4):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return round(float(v), nd) if isinstance(v, float) else int(v)
    return None


def build_summary(batch: dict) -> dict:
    """batch.json(dict) → 반출 요약(dict). 허용 목록에 있는 값만 새로 옮겨 담는다."""
    items = batch.get("items") or []
    env = batch.get("environment") or {}
    run = batch.get("run") or {}
    py = str(env.get("python", ""))
    out: Dict[str, Any] = {
        "format": FORMAT,
        "tool_version": __version__,
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "environment": {"python": py if _PY.match(py) else "3.0",
                        "os": _enum(env.get("os"), OS_NAMES, "Other")},
        "run": {"llm_client": _enum(run.get("llm_client"), LLM_CLIENTS, "none"),
                "dwg_converter": _enum(run.get("dwg_converter"), DWG_CONVERTERS, "none"),
                "diag": bool(run.get("diag")), "fixture": bool(run.get("fixture")),
                "seconds_total": _num(batch.get("seconds") or 0.0, 1)},
    }
    eq_rows: List[dict] = []
    by_code: Dict[str, int] = {}
    exceptions: Dict[str, int] = {}
    sites: Dict[str, dict] = {}
    wrong: Dict[str, dict] = {}
    for idx, it in enumerate(items, 1):
        alias = it.get("alias") if isinstance(it.get("alias"), str) and ALIAS.match(it["alias"]) else f"E{idx:03d}"
        codes = [c for c in it.get("codes") or [] if c in EQUIPMENT_CODES]
        for c in codes:
            by_code[c] = by_code.get(c, 0) + 1
        if it.get("exception"):
            n = it["exception"] if it["exception"] in EXCEPTION_NAMES else "OtherException"
            exceptions[n] = exceptions.get(n, 0) + 1
        s = it.get("summary") or {}
        d = s.get("diag") or {}
        eq_rows.append({
            "id": alias, "codes": codes, "labeled": bool(it.get("labeled")),
            "sheets": _num(s.get("sheets") or 0), "units": _num(s.get("units") or 0),
            "site_calls": _num(s.get("site_calls") or 0), "accepted": _num(s.get("accepted") or 0),
            "provisional": _num(s.get("provisional") or 0), "human_queue": _num(s.get("human_queue") or 0),
            "open_issues": _num(s.get("open_issues") or 0), "verify_ok": _num(s.get("verify_ok") or 0),
            "verify_sheets": _num(s.get("verify_sheets") or 0), "min_view_iou": _num(s.get("min_view_iou")),
            "diag_iterations": _num(d.get("iterations")) if d else None,
            "seconds": _num(it.get("seconds") or 0.0, 2),
        })
        for site, st in (it.get("sites") or {}).items():
            if not SITE_ID.match(str(site)):
                continue
            r = sites.setdefault(site, {"calls": 0, "accepted": 0, "provisional": 0, "human": 0, "by_resolver": {},
                                        "llm": {}, "_cs": 0.0, "_cn": 0})
            for k in ("calls", "accepted", "provisional", "human"):
                r[k] += int(st.get(k) or 0)
            for k, v in (st.get("by_resolver") or {}).items():
                if k in RESOLVERS:
                    r["by_resolver"][k] = r["by_resolver"].get(k, 0) + int(v)
            for k, v in (st.get("llm") or {}).items():
                if k in SITE_CODES:
                    r["llm"][k] = r["llm"].get(k, 0) + int(v)
            r["_cs"] += float(st.get("conf_sum") or 0.0)
            r["_cn"] += int(st.get("conf_n") or 0)
        for site, sc in (it.get("score") or {}).items():
            if not SITE_ID.match(str(site)):
                continue
            r = sites.setdefault(site, {"calls": 0, "accepted": 0, "provisional": 0, "human": 0, "by_resolver": {},
                                        "llm": {}, "_cs": 0.0, "_cn": 0})
            g = r.setdefault("score", {"n": 0, "_sum": 0.0, "correct": 0, "wrong": 0, "missing": 0})
            for k in ("n", "correct", "wrong", "missing"):
                g[k] += int(sc.get(k) or 0)
            g["_sum"] += float(sc.get("score_sum") or 0.0)
            bad = int(sc.get("wrong") or 0) + int(sc.get("missing") or 0)
            if bad:
                w = wrong.setdefault(site, {"site": site, "wrong": 0, "missing": 0, "equipment": []})
                w["wrong"] += int(sc.get("wrong") or 0)
                w["missing"] += int(sc.get("missing") or 0)
                w["equipment"].append(alias)
    for r in sites.values():
        cs, cn = r.pop("_cs"), r.pop("_cn")      # 신뢰도 없는 자리(사람 큐뿐)도 임시 키를 반드시 지운다
        r["conf_mean"] = round(cs / cn, 4) if cn else None
        if "score" in r:
            g = r["score"]
            g["mean"] = round(g.pop("_sum") / g["n"], 4) if g["n"] else None
    out["counts"] = {"equipment": len(items), "completed": sum(1 for it in items if it.get("summary") and not {"PIPELINE_ERROR", "NO_UNITS"} & set(it.get("codes", []))),
                     "labeled": sum(1 for it in items if it.get("labeled")), "by_code": dict(sorted(by_code.items()))}
    out["equipment"] = eq_rows
    out["sites"] = dict(sorted(sites.items()))
    out["wrong_sites"] = sorted(wrong.values(), key=lambda w: (-(w["wrong"] + w["missing"]), w["site"]))
    out["errors"] = {"by_code": {c: n for c, n in sorted(by_code.items()) if c not in ("OK", "DWG_OK", "DIAG_PASS")},
                     "exceptions": dict(sorted(exceptions.items()))}
    out["totals"] = {k: sum(int(e.get(k) or 0) for e in eq_rows) for k in
                     ("sheets", "units", "site_calls", "accepted", "provisional", "human_queue", "verify_ok",
                      "verify_sheets")}
    return out


def check_export(obj: Any, keys=None, texts=None) -> List[str]:
    """반출 요약 검사. 위반 목록(비면 통과). 키·글자 값은 허용 목록만, 숫자 2개 이상이 든 목록(좌표 모양)은 금지.

    keys·texts를 주면 그 허용 목록으로 검사한다(agent-bench 요약)."""
    bad: List[str] = []
    allowed = _ALLOWED_TEXT if texts is None else set(texts) | {__version__}
    kset = _KEYS if keys is None else set(keys)

    def text_ok(s: str) -> bool:
        return (s in allowed or bool(SITE_ID.match(s)) or bool(ALIAS.match(s)) or bool(_ISO.match(s))
                or bool(_PY.match(s)) or (bool(_VER.match(s)) and s == __version__))

    def walk(x: Any, path: str) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if not isinstance(k, str) or not (k in kset or text_ok(k)):
                    bad.append(f"{path}: 허용되지 않은 키 {k!r}")
                walk(v, f"{path}.{k}")
        elif isinstance(x, list):
            if sum(1 for v in x if isinstance(v, (int, float)) and not isinstance(v, bool)) >= 2:
                bad.append(f"{path}: 숫자 목록(좌표 모양)")
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
        elif isinstance(x, str):
            if not text_ok(x):
                bad.append(f"{path}: 허용되지 않은 글자 값 {x!r}")
        elif x is None or isinstance(x, (bool, int, float)):
            return
        else:
            bad.append(f"{path}: 허용되지 않은 형식 {type(x).__name__}")

    walk(obj, "$")
    return bad


def to_markdown(s: dict) -> str:
    """요약 JSON → 사람이 읽는 표. 요약 JSON에 있는 값만 쓴다."""
    run, c = s["run"], s["counts"]
    L = [f"# eqtwin 반출 요약 ({s['created']})", "",
         f"도구 {s['tool_version']}, Python {s['environment']['python']}, {s['environment']['os']}, "
         f"LLM {run['llm_client']}, DWG {run['dwg_converter']}, 진단 루프 {run['diag']}, 총 {run['seconds_total']} s", "",
         f"설비 {c['equipment']}대, 명세까지 완료 {c['completed']}, 정답 레이블 있음 {c['labeled']}", "",
         "## 설비별", "", "| 설비 | 코드 | 도면 | 유닛 | 자리 호출 | 채택 | 사람 확인 | 대조 | 초 |", "|---|---|---|---|---|---|---|---|---|"]
    for e in s["equipment"]:
        L.append(f"| {e['id']} | {' '.join(e['codes'])} | {e['sheets']} | {e['units']} | {e['site_calls']} | "
                 f"{e['accepted']} | {e['human_queue']} | {e['verify_ok']}/{e['verify_sheets']} | {e['seconds']} |")
    L += ["", "## 판단 자리별", "", "| 자리 | 호출 | 채택 | 임시값 | 사람 | 주체 | LLM 결과 | 정답 n | 평균 점수 | 불일치 | 없음 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for sid, r in s["sites"].items():
        g = r.get("score") or {}
        res = " ".join(f"{k}:{v}" for k, v in sorted(r["by_resolver"].items()))
        llm = " ".join(f"{k}:{v}" for k, v in sorted(r["llm"].items()))
        L.append(f"| {sid} | {r['calls']} | {r['accepted']} | {r['provisional']} | {r['human']} | {res} | {llm} | "
                 f"{g.get('n', '')} | {g.get('mean', '')} | {g.get('wrong', '')} | {g.get('missing', '')} |")
    L += ["", "## 틀린 자리", ""]
    if s["wrong_sites"]:
        L += ["| 자리 | 불일치 | 없음 | 설비 |", "|---|---|---|---|"]
        L += [f"| {w['site']} | {w['wrong']} | {w['missing']} | {' '.join(w['equipment'])} |" for w in s["wrong_sites"]]
    else:
        L.append("정답 레이블 기준 불일치 없음(또는 정답 레이블 없음)")
    L += ["", "## 오류 코드", "", "| 코드 | 설비 수 |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in s["errors"]["by_code"].items()] or ["| - | 0 |"]
    if s["errors"]["exceptions"]:
        L += ["", "| 예외 종류 | 수 |", "|---|---|"] + [f"| {k} | {v} |" for k, v in s["errors"]["exceptions"].items()]
    return "\n".join(L) + "\n"


def export_summary(batch_dir: Path, out_dir: Path) -> Tuple[dict, List[str]]:
    """batch.json → export_summary.json·.md. 검사 위반이 있으면 쓰지 않고 위반 목록을 돌려준다."""
    from .run import BATCH_FILE
    batch = json.loads((Path(batch_dir) / BATCH_FILE).read_text(encoding="utf-8"))
    s = build_summary(batch)
    bad = check_export(s)
    if bad:
        return s, bad
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / EXPORT_JSON).write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / EXPORT_MD).write_text(to_markdown(s), encoding="utf-8")
    return s, []
