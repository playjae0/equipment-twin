"""3D 만들기의 순서(명세 5.1): 부품 목록 → 코드 → 실행 → 목록 확인 → 그림을 보고 고치기.

결과 폴더: plan.json, plan_check.json(목록의 형식 문제), v1, v2 …(코드·형상·그림), calls.jsonl, llm/, summary.json.
"""
from __future__ import annotations

import json
import shutil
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


def plan_only(client, src: Sources, out: Path, pairs: bool = True, retry: int = 1, echo=print) -> dict:
    caller = Caller(client, CallLog(Path(out), getattr(client, "name", ""), echo=echo))
    plan, bad = make_plan(caller, src, pairs, retry)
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


def _build(caller, src: Sources, plan: dict, code: Optional[str], err: Optional[str], folder: Path, version: int,
           runs: List[dict], tell: Callable[[str], None]):
    """코드를 실행하고 오류가 나면 고쳐 받는다. (마지막 코드, 실행 결과, 남은 오류)."""
    res = None
    for t in range(1, EXEC_TRIES + 1):
        error = err
        if code:
            tell("코드를 실행해 3D를 만드는 중")
            res = run_unit(code, folder)
            error = None if res.ok else res.error_line()
        runs.append({"version": version, "try": t, "ok": error is None, "error": error})
        if error is None or t == EXEC_TRIES:
            break
        tell(f"실행 오류를 고치는 중 ({t}번째)")
        fixed, err = extract_code(ask(caller, "exec_fix", *prompt.exec_fix_prompt(src.text, plan, code or "", error), src.images))
        code = fixed or code
    return code, res, error


def _look(caller, src: Sources, plan: dict, code: str, folder: Path, found: dict, pics: List[Path]):
    """자료의 그림과 지금 3D의 그림을 함께 보이고 고친 코드를 받는다."""
    text = (folder / "checks.txt").read_text(encoding="utf-8") + "\n" + check.report(found)
    return extract_code(ask(caller, "look_fix", *prompt.look_fix_prompt(src.text, plan, code, text, [p.name for p in pics]),
                            src.images + [p.read_bytes() for p in pics]))


def look(client, src: Sources, now: Path, out: Path, plan: dict, tell: Callable[[str], None] = lambda t: None) -> dict:
    """지금 판을 자료의 그림과 한 번 비교해 고친다. 사람이 단추를 누를 때만 부른다. now: 지금 판이 있는 폴더. 실패하면 best가 None이다."""
    out, base = Path(out), Path(out) / "base"
    base.mkdir(parents=True, exist_ok=True)
    for n in ("parts.json", "unit.glb", "checks.txt"):
        shutil.copy2(Path(now) / n, base / n)
    code = (Path(now) / "code" / "unit.py").read_text(encoding="utf-8")
    parts = lambda d: json.loads((d / "parts.json").read_text(encoding="utf-8"))["parts"]      # noqa: E731
    tell("지금 3D를 그림으로 찍는 중")
    pics = render(base)
    caller = Caller(client, CallLog(out, getattr(client, "name", ""), echo=None))
    tell("사진과 3D를 비교해 고치는 중")
    runs: List[dict] = []
    new, err = _look(caller, src, plan, code, base, check.compare(plan, parts(base)), pics)
    if not new:
        return {"best": None, "runs": runs, "error": err, "changed": []}
    folder = out / "v1"
    _, res, error = _build(caller, src, plan, new, None, folder, 1, runs, tell)
    if error:
        return {"best": None, "runs": runs, "error": error, "changed": []}
    found = check.compare(plan, parts(folder))
    _save(folder / "plan_match.json", found)
    tell("3D를 그림으로 찍는 중")
    old = {p["id"]: p["boxes"] for p in parts(base)}
    return {"best": {"version": 1, "folder": str(folder), "stats": res.stats, "match": found, "pictures": [p.name for p in render(folder)]},
            "runs": runs, "error": None, "changed": [p["id"] for p in parts(folder) if old.get(p["id"]) != p["boxes"]]}


def run(client, src: Sources, out: Path, pairs: bool = True, rounds: int = 2, echo=print,
        plan: Optional[dict] = None, tell: Callable[[str], None] = lambda t: None,
        on_best: Callable[[dict], None] = lambda b: None) -> dict:
    """끝까지 돌린다. plan을 주면 목록을 새로 받지 않고 그것으로 만든다.
    tell: 지금 하는 일 한 줄. on_best: 실행에 성공한 판마다 부른다. rounds: 그림을 보고 고치는 횟수. 고친 판이 실패하면 앞의 성공한 판을 결과로 둔다."""
    out = Path(out)
    caller = Caller(client, CallLog(out, getattr(client, "name", ""), echo=echo))
    plan, bad = (plan, problems(plan)) if plan else make_plan(caller, src, pairs)
    _save(out / "plan_check.json", bad)
    best: Optional[dict] = None
    runs: List[dict] = []
    if plan:
        _save(out / "plan.json", plan)
        tell("설비 코드를 쓰는 중")
        code, err = extract_code(ask(caller, "code", *prompt.code_prompt(src.text, plan), src.images))
        for k in range(1, rounds + 2):
            code, res, error = _build(caller, src, plan, code, err, out / f"v{k}", k, runs, tell)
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
                code, err = _look(caller, src, plan, code, folder, found, pics)
                if not code:            # 답에 코드가 없으면 지금 판을 결과로 둔다
                    break
    res = {"plan": plan, "problems": bad, "best": best, "runs": runs, "calls": caller.log.totals()}
    _save(out / "summary.json", {k: v for k, v in res.items() if k != "plan"})
    return res
