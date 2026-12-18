"""워크플로우 일괄 실행(flow-bench): 폴더의 DXF 전부 → 장별 report + flow_bench.json + 반출 요약.

사람 영역 확인 없이(confirm=none) 돌려 숫자를 모은다. 반출 요약에는 도면 이름·글자 없이 S001 같은 번호와 숫자만 넣는다.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import FLOW_VERSION
from .calls import summarize_calls
from .llm_plan import rule_plan_fn
from .run import run_flow

BENCH_FILE = "flow_bench.json"
SUMMARY_JSON = "flow_bench_summary.json"
SUMMARY_MD = "flow_bench_summary.md"


def find_dxfs(root: Path) -> List[Path]:
    root = Path(root)
    if root.is_file():
        return [root]
    return sorted(p for p in root.rglob("*") if p.suffix.lower() == ".dxf")


def run_flow_bench(root: Path, out: Path, client_factory: Callable[[Path], object], client_name: str,
                   limit: Optional[int] = None, max_calls: int = 4, instructions: str = "",
                   on_item: Optional[Callable[[int, int, dict], None]] = None,
                   on_call: Optional[Callable[[str], None]] = None, look: Optional[dict] = None) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = find_dxfs(root)[: limit or None]
    items, rows_all = [], []
    t0 = time.time()
    for i, f in enumerate(files, 1):
        alias = f"S{i:03d}"
        sd = out / alias
        t1 = time.time()
        try:
            cl = client_factory(sd)
            rep = run_flow(f, sd, client=cl, plan_fn=None if cl is not None else rule_plan_fn, confirm="none",
                           max_calls=max_calls, instructions=instructions, on_call=on_call, look=look)
        except Exception as e:  # noqa: BLE001 - 한 장 실패는 기록하고 계속
            rep = {"status": "error", "error": f"{type(e).__name__}: {e}", "stages": [], "llm": summarize_calls([])}
        rows = []
        cj = sd / "calls.jsonl"
        if cj.exists():
            rows = [json.loads(x) for x in cj.read_text(encoding="utf-8").splitlines() if x.strip()]
        rows_all += rows
        it = {"alias": alias, "path": str(f), "status": rep.get("status"), "kind": rep.get("kind"),
              "pass": bool(rep.get("pass")), "fixes": rep.get("fixes", 0),
              "how": next((s.get("how") for s in rep.get("stages", []) if s["stage"] == "S2"), None),
              "s1_auto": next((s.get("auto", {}).get("ok") for s in rep.get("stages", []) if s["stage"] == "S1"), None),
              "views": next((s.get("views") for s in rep.get("stages", []) if s["stage"] == "S1"), None),
              "llm": rep.get("llm", {}).get("total", {}), "seconds": round(time.time() - t1, 2),
              "error_stage": next((s["stage"] for s in rep.get("stages", []) if not s["ok"]), None)}
        items.append(it)
        if on_item:
            on_item(i, len(files), it)
    n = len(items)
    agg = {"sheets": n, "pass": sum(1 for x in items if x["pass"]),
           "status": {k: sum(1 for x in items if x["status"] == k) for k in sorted({x["status"] for x in items})},
           "how": {k: sum(1 for x in items if x["how"] == k) for k in sorted({str(x["how"]) for x in items if x["how"]})},
           "s1_auto": sum(1 for x in items if x["s1_auto"]),
           "fixes": sum(x["fixes"] or 0 for x in items),
           "llm": summarize_calls(rows_all),
           "seconds": round(time.time() - t0, 1)}
    if n:
        calls = [x["llm"].get("calls", 0) for x in items]
        agg["calls_per_sheet"] = {"mean": round(sum(calls) / n, 2), "max": max(calls)}
        tok = [x["llm"].get("in_tokens", 0) + x["llm"].get("out_tokens", 0) for x in items]
        agg["tokens_per_sheet"] = {"mean": round(sum(tok) / n), "max": max(tok)}
        sec = [x["seconds"] for x in items]
        agg["seconds_per_sheet"] = {"mean": round(sum(sec) / n, 1), "max": max(sec)}
    rep = {"flow": FLOW_VERSION, "client": client_name, "root": str(root), "items": items, "aggregate": agg}
    (out / BENCH_FILE).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def export_summary(bench: dict, out: Path) -> List[Path]:
    """반출용: 경로·도면 이름 없음. 번호·상태·형상 종류·호출·토큰·시간만."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    items = [{k: v for k, v in it.items() if k != "path"} for it in bench["items"]]
    summ = {"flow": bench["flow"], "client": bench["client"], "aggregate": bench["aggregate"], "items": items}
    pj = out / SUMMARY_JSON
    pj.write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    md = lines(bench)
    md += ["", "| 번호 | 상태 | 형상 | 계획 | 수정 | 호출 | 입력 토큰 | 출력 토큰 | 토큰 | 초 | 실패 단계 |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for it in items:
        l = it["llm"] or {}
        md.append(f"| {it['alias']} | {it['status']} | {it['kind'] or '-'} | {it['how'] or '-'} | {it['fixes']} | "
                  f"{l.get('calls', 0)} | {l.get('in_tokens', 0)} | {l.get('out_tokens', 0)} | {l.get('tokens', '-')} | "
                  f"{it['seconds']} | {it['error_stage'] or '-'} |")
    pm = out / SUMMARY_MD
    pm.write_text("\n".join(md) + "\n", encoding="utf-8")
    return [pj, pm]


def lines(bench: dict) -> List[str]:
    a = bench["aggregate"]
    t = a["llm"]["total"]
    out = [f"flow-bench {bench['flow']} · LLM {bench['client']} · 도면 {a['sheets']}장, 검증 통과 {a['pass']}",
           "상태: " + ", ".join(f"{k} {v}" for k, v in a["status"].items()),
           "계획 경로: " + (", ".join(f"{k} {v}" for k, v in a["how"].items()) or "-")
           + f" · S1 자동 확정 {a['s1_auto']} · S6 수정 {a['fixes']}회",
           f"LLM 합계: 호출 {t['calls']}, 입력 {t['in_tokens']} · 출력 {t['out_tokens']} 토큰({t['tokens']}), "
           f"{t['seconds']} s, 그림 {t['images']}, 형식 재요청 {t['format_retry']}, 실패 {t['failed']}"]
    for st, s in a["llm"]["by_stage"].items():
        out.append(f"  {st}: 호출 {s['calls']}, 입력 {s['in_tokens']} · 출력 {s['out_tokens']} ({s['tokens']}), {s['seconds']} s")
    if a.get("calls_per_sheet"):
        out.append(f"장당: 호출 평균 {a['calls_per_sheet']['mean']}(최대 {a['calls_per_sheet']['max']}), 토큰 평균 "
                   f"{a['tokens_per_sheet']['mean']}(최대 {a['tokens_per_sheet']['max']}), 시간 평균 "
                   f"{a['seconds_per_sheet']['mean']} s(최대 {a['seconds_per_sheet']['max']})")
    return out
