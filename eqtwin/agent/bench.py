"""agent-bench: 여러 설비 폴더에 LLM 에이전트를 사람 개입 없이 돌려 숫자를 모은다(R21).

품질 판정은 사내 LLM으로 사내 실도면 3~5대를 돌린 이 숫자로 한다(D-118). 밖에서는 대본 작업자로 통로만 확인한다.

설비 폴더마다(선택):
  instr.txt   한 줄에 지시 하나. 있으면 처음부터 그 지시를 주고 돌린다(사람 지시 횟수로 셈). 없으면 무개입.
  expect.json {"units": 9}  유닛 수 기대값(사람이 센 값). 있으면 유닛 수 차이를 센다.

결과(out/):
  bench.json          사내 보관용(폴더 경로·별칭 대응 포함, 반출 금지)
  E001/ …             설비마다 agent 명령과 같은 파일(trace·result·report·spec·glb·llm/calls.jsonl)
  반출은 `python run.py export-summary <out>` → bench_summary.json·.md(숫자·코드만, 검사 통과 시에만 씀)
"""
from __future__ import annotations

import json
import platform
import statistics
import time
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import __version__
from ..batch.codes import ALIAS, DWG_CONVERTERS, EXCEPTION_NAMES, LLM_CLIENTS, OS_NAMES, exception_code
from ..batch.run import find_equipment
from .loop import AGENT_VERSION, END_CODES, STAGES, rules_runner, run_agent
from .state import SHEET_TYPES
from .tools import TOOLS

BENCH_FILE = "bench.json"
SUMMARY_JSON = "bench_summary.json"
SUMMARY_MD = "bench_summary.md"
FORMAT = "eqtwin-bench-summary/1"

# 설비 1대가 에이전트까지 못 간 이유
SETUP_CODES = {
    "PATH_MISSING": "설비 폴더 경로 없음",
    "NO_DRAWINGS": "폴더에 DXF·DWG 없음",
    "DRAWINGS_IN_SUBFOLDERS": "폴더 바로 아래에는 도면이 없고 하위 폴더에만 있음",
    "NO_DXF": "DWG 변환 뒤에도 읽을 DXF 없음(dwg 설정·selftest 확인)",
    "LLM_SETUP": "LLM 설정 오류(llm.client·주소·키)",
    "EXCEPTION": "처리 중 예외(설비 1대만 실패, 나머지 계속)",
}
DWG_CODES = ("DWG_OK", "DWG_TOOL_MISSING", "DWG_TIMEOUT", "DWG_FAILED", "DWG_NO_OUTPUT")

ClientFactory = Callable[[Path, Path], Any]     # (설비 폴더, 호출 기록 경로) → LLM 클라이언트


def _read_instr(src: Path) -> List[str]:
    p = src / "instr.txt"
    if not p.exists():
        return []
    return [x.strip() for x in p.read_text(encoding="utf-8-sig").splitlines() if x.strip() and not x.startswith("#")]


def _read_expect(src: Path) -> dict:
    p = src / "expect.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return {"invalid": True}
    return {"units": int(d["units"])} if isinstance(d, dict) and isinstance(d.get("units"), int) else {"invalid": True}


def bench_one(src: Path, eq_out: Path, cfg: dict, factory: ClientFactory, instructions: List[str]) -> dict:
    """설비 1대. 실패도 코드로 기록하고 돌려준다(예외를 밖으로 내지 않음)."""
    from ..io.dwg import prepare_drawings, scan_input
    from ..llm import LLMError
    from ..pipeline.session import dxf_files
    t0 = time.time()
    item: Dict[str, Any] = {"src": str(src), "codes": [], "result": None}
    eq_out.mkdir(parents=True, exist_ok=True)
    instr = list(instructions) + _read_instr(src)
    item["instructions_given"] = len(instr)
    exp = _read_expect(src)
    try:
        scan = scan_input(src)
        if scan["reason"]:
            item["codes"].append(scan["reason"] if scan["reason"] in SETUP_CODES else "NO_DRAWINGS")
            return item
        dxf_dir, conv = prepare_drawings(src, eq_out, cfg.get("dwg") or {})
        if conv is not None:
            item["codes"] += [c for c in conv.codes() if c in DWG_CODES]
        files = dxf_files(dxf_dir)
        if not files:
            item["codes"].append("NO_DXF")
            return item
        rec = eq_out / "llm" / "calls.jsonl"
        rec.parent.mkdir(parents=True, exist_ok=True)
        if rec.exists():
            rec.unlink()
        try:
            client = factory(src, rec)
        except LLMError as e:
            item["codes"].append("LLM_SETUP")
            item["error"] = str(e)
            return item
        res = run_agent(files, cfg, client, eq_out, instructions=instr, eq_id=eq_out.name,
                        rules=rules_runner(files), run_id="bench")
        s = res.summary()
        tools = Counter(st.tool for st in res.steps)
        s["tools"] = dict(sorted(tools.items()))
        s["sheet_type_counts"] = dict(sorted(Counter(s.pop("sheet_types").values()).items()))
        s["reached"] = {str(k): any((st.stage or 0) >= k for st in res.steps) or res.stage >= k for k in range(1, 6)}
        if "units" in exp:
            s["units_expected"] = exp["units"]
            s["units_diff"] = s["units"] - exp["units"]
        item["result"] = s
        item["codes"].append(res.end)
    except Exception as e:      # 설비 1대 실패는 기록하고 계속
        item["codes"].append("EXCEPTION")
        item["exception"] = exception_code(e)
        item["error"] = f"{type(e).__name__}: {e}"
        (eq_out / "bench_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    finally:
        item["seconds"] = round(time.time() - t0, 2)
        if exp.get("invalid"):
            item["codes"].append("EXPECT_INVALID")
    return item


def run_bench(root: Path, out: Path, cfg: dict, factory: ClientFactory, client_kind: str,
              instructions: Optional[List[str]] = None, only: Optional[List[str]] = None, limit: Optional[int] = None,
              on_item: Optional[Callable[[int, int, dict], None]] = None) -> dict:
    """root 아래 설비 폴더마다 bench_one → out/bench.json."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    eqs = find_equipment(Path(root))
    if only:
        eqs = [p for p in eqs if p.name in set(only)]
    if limit:
        eqs = eqs[:limit]
    t0 = time.time()
    items = []
    for i, src in enumerate(eqs, 1):
        alias = f"E{i:03d}"
        it = bench_one(src, out / alias, cfg, factory, list(instructions or []))
        it["alias"] = alias
        items.append(it)
        if on_item:
            on_item(i, len(eqs), it)
    ag = cfg.get("agent") or {}
    rep = {
        "format": "eqtwin-bench/1", "tool_version": __version__, "agent_version": AGENT_VERSION,
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "environment": {"python": platform.python_version(), "os": platform.system()},
        "run": {"llm_client": client_kind, "dwg_converter": (cfg.get("dwg") or {}).get("converter", "none"),
                "max_steps": ag.get("max_steps"), "max_minutes": ag.get("max_minutes"),
                "verify_pass": ag.get("verify_pass"), "image_px": ag.get("image_px"),
                "instructions_global": len(instructions or []),
                "agent": {k: ag.get(k) for k in (*AGENT_NUM, *AGENT_TXT)}},
        "root": str(root), "seconds": round(time.time() - t0, 1), "items": items,
    }
    rep["aggregate"] = aggregate(items)
    (out / BENCH_FILE).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 4) if xs else None


def aggregate(items: List[dict]) -> dict:
    """설비 묶음 전체 숫자. 사내 판정에 보는 값들."""
    rs = [it["result"] for it in items if it.get("result")]
    n = len(items)
    noint = [r for it, r in ((it, it["result"]) for it in items if it.get("result")) if not it.get("instructions_given")]
    calls = sum(r["llm_calls"] for r in rs)
    steps = sum(r["steps"] for r in rs)
    by_code = Counter(c for it in items for c in it["codes"])
    stage = Counter(str(r["stage"]) for r in rs)
    return {
        "equipment": n, "ran": len(rs),
        "by_code": dict(sorted(by_code.items())),
        "stage_hist": {f"s{k}": stage.get(str(k), 0) for k in range(6)},
        "reached": {f"s{k}": sum(1 for r in rs if r["reached"][str(k)]) for k in range(1, 6)},
        "pass": sum(1 for r in rs if r["pass"]),
        "done": sum(1 for r in rs if r["end"] == "done"),
        "no_instruction": {"n": len(noint), "pass": sum(1 for r in noint if r["pass"]),
                           "stage_mean": _mean([r["stage"] for r in noint])},
        "instructions_total": sum(it.get("instructions_given", 0) for it in items),
        "score_mean": _mean([r["score"] for r in rs]),
        "score_min": min((r["score"] for r in rs if r["score"] is not None), default=None),
        "steps_mean": _mean([r["steps"] for r in rs]),
        "steps_median": statistics.median([r["steps"] for r in rs]) if rs else None,
        "units_mean": _mean([r["units"] for r in rs]),
        "units_abs_diff_mean": _mean([abs(r["units_diff"]) for r in rs if "units_diff" in r]),
        "llm_calls": calls,
        "llm_chars": sum(r["llm_chars"] for r in rs),
        "llm_seconds": round(sum(r["llm_seconds"] for r in rs), 1),
        "seconds_per_call": round(sum(r["llm_seconds"] for r in rs) / calls, 2) if calls else None,
        "chars_per_call": round(sum(r["llm_chars"] for r in rs) / calls) if calls else None,
        "format_error_rate": round(sum(r["format_errors"] for r in rs) / calls, 4) if calls else None,
        "tool_error_rate": round(sum(r["tool_errors"] for r in rs) / steps, 4) if steps else None,
        "tools": dict(sorted(sum((Counter(r["tools"]) for r in rs), Counter()).items())),
    }


# 반출 요약 ------------------------------------------------------------------------------------
_KEYS = {
    "format", "tool_version", "agent_version", "created", "environment", "python", "os", "run", "llm_client",
    "dwg_converter", "max_steps", "max_minutes", "verify_pass", "image_px", "instructions_global", "seconds_total",
    "equipment", "id", "codes", "stage", "steps", "units", "units_expected", "units_diff", "score", "pass",
    "llm_calls", "llm_chars", "llm_seconds", "format_errors", "tool_errors", "instructions", "seconds",
    "sheet_type_counts", "tools", "reached", "aggregate", "ran", "by_code", "stage_hist", "done", "no_instruction",
    "n", "stage_mean", "instructions_total", "score_mean", "score_min", "steps_mean", "steps_median", "units_mean",
    "units_abs_diff_mean", "seconds_per_call", "chars_per_call", "format_error_rate", "tool_error_rate",
    "exception", "code_legend",
    "s0", "s1", "s2", "s3", "s4", "s5",
}
# 실행에 쓴 agent 설정(probe 권장값을 붙여 넣었는지 사내 숫자로 확인). 글자 값은 정해진 목록만
AGENT_NUM = ("image_px", "max_images", "context_chars", "format_retries", "args_depth", "max_steps", "max_minutes", "verify_pass")
AGENT_TXT = {"vision": ("strong", "mid", "weak"), "dims_from": ("entities", "image")}
_KEYS |= {"agent", *AGENT_NUM, *AGENT_TXT}

_TEXT = (set(END_CODES) | set(SETUP_CODES) | set(DWG_CODES) | {"EXPECT_INVALID"} | set(TOOLS) | {"done", "give_up"}
         | set(SHEET_TYPES) | set(LLM_CLIENTS) | {"script"} | set(DWG_CONVERTERS) | set(OS_NAMES) | EXCEPTION_NAMES
         | {FORMAT, AGENT_VERSION} | {v for vs in AGENT_TXT.values() for v in vs})


def build_summary(bench: dict) -> dict:
    """bench.json → 반출 요약. 허용 키·값만 새로 옮겨 담는다(폴더·파일 이름, 지시 글, 보고 글, 오류 원문 없음)."""
    import re
    run = bench.get("run") or {}
    env = bench.get("environment") or {}
    py = str(env.get("python", ""))
    m = re.match(r"^(3\.\d{1,2})", py)

    def num(v, nd=4):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, (int, float)):
            return round(float(v), nd) if isinstance(v, float) else int(v)
        return None

    out: Dict[str, Any] = {
        "format": FORMAT, "tool_version": __version__, "agent_version": AGENT_VERSION if bench.get("agent_version") == AGENT_VERSION else "other",
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "environment": {"python": m.group(1) if m else "3.0", "os": env.get("os") if env.get("os") in OS_NAMES else "Other"},
        "run": {"llm_client": run.get("llm_client") if run.get("llm_client") in set(LLM_CLIENTS) | {"script"} else "none",
                "dwg_converter": run.get("dwg_converter") if run.get("dwg_converter") in DWG_CONVERTERS else "none",
                **{k: num(run.get(k)) for k in ("max_steps", "max_minutes", "verify_pass", "image_px", "instructions_global")},
                "seconds_total": num(bench.get("seconds") or 0.0, 1),
                "agent": {**{k: num((run.get("agent") or {}).get(k)) for k in AGENT_NUM},
                          **{k: v if (v := (run.get("agent") or {}).get(k)) in vals else None for k, vals in AGENT_TXT.items()}}},
    }
    rows = []
    for i, it in enumerate(bench.get("items") or [], 1):
        alias = it.get("alias") if isinstance(it.get("alias"), str) and ALIAS.match(it["alias"]) else f"E{i:03d}"
        r = it.get("result") or {}
        row: Dict[str, Any] = {"id": alias, "codes": [c for c in it.get("codes") or [] if c in _TEXT],
                               "instructions": num(it.get("instructions_given") or 0), "seconds": num(it.get("seconds") or 0.0, 2)}
        if it.get("exception"):
            row["exception"] = it["exception"] if it["exception"] in EXCEPTION_NAMES else "OtherException"
        if r:
            for k in ("stage", "steps", "units", "units_expected", "units_diff", "score", "llm_calls", "llm_chars",
                      "llm_seconds", "format_errors", "tool_errors"):
                if k in r:
                    row[k] = num(r[k])
            row["pass"] = bool(r.get("pass"))
            row["sheet_type_counts"] = {k: num(v) for k, v in (r.get("sheet_type_counts") or {}).items() if k in SHEET_TYPES}
            row["tools"] = {k: num(v) for k, v in (r.get("tools") or {}).items() if k in _TEXT}
            row["reached"] = {f"s{k}": bool((r.get("reached") or {}).get(str(k))) for k in range(1, 6)}
        rows.append(row)
    out["equipment"] = rows
    ag = bench.get("aggregate") or aggregate(bench.get("items") or [])
    a: Dict[str, Any] = {}
    for k, v in ag.items():
        if k == "by_code":
            a[k] = {c: num(n) for c, n in v.items() if c in _TEXT}
        elif k == "tools":
            a[k] = {c: num(n) for c, n in v.items() if c in _TEXT}
        elif k in ("stage_hist", "reached"):
            a[k] = {s: num(n) for s, n in v.items() if s in _KEYS}
        elif k == "no_instruction":
            a[k] = {s: num(n) for s, n in v.items() if s in _KEYS}
        elif k in _KEYS:
            a[k] = num(v)
    out["aggregate"] = a
    return out


def check_summary(obj: Any) -> List[str]:
    """반출 요약 검사. 위반 목록(비면 통과)."""
    from ..batch.export import check_export
    return check_export(obj, keys=_KEYS, texts=_TEXT)


def to_markdown(s: dict) -> str:
    run, a = s["run"], s["aggregate"]
    sc = lambda v: "-" if v is None else v     # noqa: E731
    L = [f"# eqtwin agent-bench 반출 요약 ({s['created']})", "",
         f"도구 {s['tool_version']} · 에이전트 {s['agent_version']} · Python {s['environment']['python']} · {s['environment']['os']} · "
         f"LLM {run['llm_client']} · 단계 상한 {run['max_steps']} · 시간 상한 {run['max_minutes']}분 · 대조 기준 {run['verify_pass']} · "
         f"총 {run['seconds_total']} s", "",
         "agent 설정: " + " · ".join(f"{k} {sc(v)}" for k, v in (run.get("agent") or {}).items()), "",
         "## 전체", "",
         f"- 설비 {a['equipment']}대, 에이전트까지 간 설비 {a['ran']}대",
         f"- 대조 통과 {a['pass']}대, done {a['done']}대 · 무개입(지시 0) {a['no_instruction']['n']}대 중 통과 {a['no_instruction']['pass']}대, 평균 도달 단계 {sc(a['no_instruction']['stage_mean'])}",
         "- 도달 단계 분포(끝난 단계): " + " · ".join(f"{k} {v}" for k, v in a["stage_hist"].items()),
         "- 거쳐 간 단계(대수): " + " · ".join(f"{k} {v}" for k, v in a["reached"].items()),
         f"- 대조 점수 평균 {sc(a['score_mean'])} · 최소 {sc(a['score_min'])} · 단계 수 평균 {sc(a['steps_mean'])} · 중앙 {sc(a['steps_median'])}",
         f"- 유닛 수 평균 {sc(a['units_mean'])} · 기대값과 차이 평균 {sc(a['units_abs_diff_mean'])} · 사람 지시 합계 {a['instructions_total']}",
         f"- LLM 호출 {a['llm_calls']}회 · 글자 {a['llm_chars']} · 시간 {a['llm_seconds']} s · 호출당 {sc(a['seconds_per_call'])} s · 호출당 글자 {sc(a['chars_per_call'])}",
         f"- 형식 오류율(호출당) {sc(a['format_error_rate'])} · 도구 오류율(단계당) {sc(a['tool_error_rate'])}",
         "- 끝 코드: " + (" · ".join(f"{k} {v}" for k, v in a["by_code"].items()) or "-"), "",
         "## 설비별", "",
         "| 설비 | 코드 | 단계 | 도구 수 | 유닛(기대) | 대조 | 통과 | LLM 호출 | 형식 오류 | 도구 오류 | 지시 | 초 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for e in s["equipment"]:
        u = f"{e.get('units', '-')}" + (f"({e['units_expected']})" if "units_expected" in e else "")
        L.append(f"| {e['id']} | {' '.join(e['codes'])} | {e.get('stage', '-')} | {e.get('steps', '-')} | {u} | {sc(e.get('score'))} | "
                 f"{'O' if e.get('pass') else 'X'} | {e.get('llm_calls', '-')} | {e.get('format_errors', '-')} | {e.get('tool_errors', '-')} | "
                 f"{e['instructions']} | {e['seconds']} |")
    L += ["", "## 도구별 호출 수(전체)", "", " · ".join(f"{k} {v}" for k, v in a.get("tools", {}).items()) or "-", "",
          "단계: s0 시작 · s1 도면 종류 · s2 뷰 지정 · s3 유닛 지정 · s4 3D 생성 · s5 대조 통과"]
    return "\n".join(L) + "\n"


def export_bench(bench_dir: Path, out_dir: Path) -> Tuple[dict, List[str]]:
    bench = json.loads((Path(bench_dir) / BENCH_FILE).read_text(encoding="utf-8"))
    s = build_summary(bench)
    bad = check_summary(s)
    if bad:
        return s, bad
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / SUMMARY_JSON).write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / SUMMARY_MD).write_text(to_markdown(s), encoding="utf-8")
    return s, []


def lines(rep: dict) -> List[str]:
    a = rep["aggregate"]
    return [f"설비 {a['equipment']}대(에이전트 실행 {a['ran']}), 대조 통과 {a['pass']}, done {a['done']}, "
            f"끝난 단계 {' '.join(f'{k}:{v}' for k, v in a['stage_hist'].items())}",
            f"대조 평균 {a['score_mean']} 최소 {a['score_min']}, 단계 평균 {a['steps_mean']}, LLM 호출 {a['llm_calls']}회 "
            f"호출당 {a['seconds_per_call']} s, 형식 오류율 {a['format_error_rate']}, 도구 오류율 {a['tool_error_rate']}",
            "코드 " + " ".join(f"{k}:{v}" for k, v in a["by_code"].items())]
