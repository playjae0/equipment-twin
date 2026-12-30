"""3D 만들기의 순서(명세 5.1): 부품 목록 → 코드 → 실행 → 목록 확인 → 그림을 보고 고치기.

결과 폴더: plan.json, plan_check.json(목록의 형식 문제), v1, v2 …(코드·형상·그림), calls.jsonl, llm/, summary.json.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Optional

from ..config import ROOT
from ..llm.answers import extract_code
from ..llm.calls import Caller, CallLog
from . import check, prompt
from .ask import ask
from .build import run_unit
from .facts import Sources
from .plan import make_plan, problems

EXEC_TRIES = 4          # 한 판에서 실행하는 횟수의 상한(명세 5.6)
VIEWS = (["iso", "iso2"], ["front", "right", "top", "--line"])


def _save(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def plan_only(client, src: Sources, out: Path, pairs: bool = True, retry: int = 1, echo=print, measuring: bool = False,
              tell: Callable[[str], None] = lambda t: None) -> dict:
    caller = Caller(client, CallLog(Path(out), getattr(client, "name", ""), echo=echo))
    plan, bad = make_plan(caller, src, pairs, retry, measuring, tell)
    if plan:
        _save(Path(out) / "plan.json", plan)
    _save(Path(out) / "plan_check.json", bad)
    return {"plan": plan, "problems": bad, "calls": caller.log.totals()["total"]}


def render(folder: Path) -> List[Path]:
    """입체 두 방향과 앞·옆·위 그림. 실패하면 빈 목록."""
    for views in VIEWS:
        subprocess.run([sys.executable, "-X", "utf8", "-m", "eqtwin.make.render", str(Path(folder).resolve()), *views],
                       cwd=ROOT, capture_output=True, timeout=300)
    return sorted((Path(folder) / "render").glob("*.png"))


def run(client, src: Sources, out: Path, pairs: bool = True, rounds: int = 2, echo=print,
        plan: Optional[dict] = None, tell: Callable[[str], None] = lambda t: None,
        on_best: Callable[[dict], None] = lambda b: None, measuring: bool = False) -> dict:
    """끝까지 돌린다. plan을 주면 목록을 새로 받지 않고 그것으로 만든다.
    tell: 지금 하는 일 한 줄. on_best: 실행에 성공한 판마다 부른다. rounds: 그림을 보고 고치는 횟수. 고친 판이 실패하면 앞의 성공한 판을 결과로 둔다."""
    out = Path(out)
    caller = Caller(client, CallLog(out, getattr(client, "name", ""), echo=echo))
    plan, bad = (plan, problems(plan)) if plan else make_plan(caller, src, pairs, measuring=measuring, tell=tell)
    _save(out / "plan_check.json", bad)
    best: Optional[dict] = None
    runs: List[dict] = []
    if plan:
        _save(out / "plan.json", plan)
        tell("설비 코드를 쓰는 중")
        code, err = extract_code(ask(caller, "code", *prompt.code_prompt(src.text, plan), src.images))
        for k in range(1, rounds + 2):
            res = None
            for t in range(1, EXEC_TRIES + 1):
                error = err
                if code:
                    tell("코드를 실행해 3D를 만드는 중")
                    res = run_unit(code, out / f"v{k}")
                    error = None if res.ok else res.error_line()
                runs.append({"version": k, "try": t, "ok": error is None, "error": error})
                if error is None or t == EXEC_TRIES:
                    break
                tell(f"실행 오류를 고치는 중 ({t}번째)")
                fixed, err = extract_code(ask(caller, "exec_fix", *prompt.exec_fix_prompt(src.text, plan, code or "", error),
                                              src.images))
                code = fixed or code
            if error:
                break
            folder = out / f"v{k}"
            built = json.loads((folder / "parts.json").read_text(encoding="utf-8"))["parts"]
            found = check.compare(plan, built)
            _save(folder / "plan_match.json", found)
            tell("3D를 그림으로 찍는 중")
            pics = render(folder)
            best = {"version": k, "folder": str(folder), "stats": res.stats, "match": found, "pictures": [p.name for p in pics]}
            on_best(best)
            if k <= rounds:
                tell(f"그림을 보며 고치는 중 ({k} / {rounds})")
                text = (folder / "checks.txt").read_text(encoding="utf-8") + "\n" + check.report(found)
                code, err = extract_code(ask(caller, "look_fix", *prompt.look_fix_prompt(
                    src.text, plan, code, text, [p.name for p in pics]), src.images + [p.read_bytes() for p in pics]))
                if not code:            # 답에 코드가 없으면 지금 판을 결과로 둔다
                    break
    res = {"plan": plan, "problems": bad, "best": best, "runs": runs, "calls": caller.log.totals()}
    _save(out / "summary.json", {k: v for k, v in res.items() if k != "plan"})
    return res
