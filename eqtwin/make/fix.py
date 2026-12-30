"""사람이 말한 부품만 고친다(명세 5.4, 6.1). 그 부품이 든 함수만 모델이 다시 쓰고, 나머지 코드는 프로그램이 그대로 둔다.

고친 뒤 다른 부품의 위치나 크기가 달라졌거나 있던 부품이 없어졌으면 받지 않고, 까닭을 알려 다시 받는다.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from ..config import ROOT
from ..llm.answers import extract_code, extract_json, fenced_blocks
from ..llm.calls import Caller, CallLog
from . import check, dims, prompt
from .ask import ask
from .build import run_unit

TRIES = 4           # 답을 받아 실행하는 횟수의 상한(명세 5.6)
SAME = 0.2          # 다른 부품의 외곽이 이보다 달라지면 바뀐 것으로 본다(mm)
NEAR = 80.0         # 주변 부품으로 알려 줄 거리(mm)


def functions(code: str) -> Dict[str, Tuple[int, int]]:
    """맨 바깥 함수의 이름과 줄 범위(0부터, 끝은 빼고)."""
    return {n.name: (min([n.lineno] + [d.lineno for d in n.decorator_list]) - 1, n.end_lineno)
            for n in ast.parse(code).body if isinstance(n, ast.FunctionDef)}


def owners(code: str, parts: List[dict], ids: List[str]) -> List[str]:
    """부품을 돌려주는 함수의 이름. 실행할 때 적어 둔 fn을 쓴다."""
    have, by = functions(code), {p["id"]: p.get("fn") for p in parts}
    out = []
    for i in ids:
        if by.get(i) not in have:
            raise ValueError(f"{i}: 이 부품을 만드는 함수를 찾지 못함")
        out.append(by[i])
    return list(dict.fromkeys(out))


def merge(code: str, answer: str, names: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """답에서 고칠 함수만 꺼내 갈아 끼운다. 새 보조 함수는 더하고, 이미 있는 다른 함수는 답에 있어도 쓰지 않는다."""
    text = "\n\n".join(b for lang, b in fenced_blocks(answer) if lang in ("", "python", "py")) or answer
    try:
        got = functions(text)
    except SyntaxError as e:
        return None, f"답의 코드에 문법 오류: {e.msg} (줄 {e.lineno})"
    lack = [n for n in names if n not in got]
    fresh = [n for n in got if n.startswith("g_") and n not in functions(code)]
    if names and len(lack) == len(names):
        return None, f"답에 {', '.join(names)} 함수가 없음"
    if not names and not fresh:
        return None, "답에 새 부품을 만드는 g_ 함수가 없음"
    new, lines, old = text.splitlines(), code.splitlines(), functions(code)
    body = {n: new[a:b] for n, (a, b) in got.items()}
    for n in sorted((n for n in names if n in got), key=lambda n: -old[n][0]):
        lines[old[n][0]:old[n][1]] = body[n]
    extra = [x for n in got if n not in old for x in body[n] + ["", ""]]
    if extra:
        at = min(a for a, _ in functions("\n".join(lines)).values())
        lines[at:at] = extra
    # 아무도 부르지 않는 새 묶음은 build()에 잇는다
    alone = [n for n in fresh if len(re.findall(rf"\b{n}\b", text)) == 1]
    if alone:
        k = sum(ln.startswith("build_before_") for ln in lines) + 1
        lines += ["", "", f"build_before_{k} = build", "", "", "def build():",
                  f"    return list(build_before_{k}()) + " + " + ".join(f"list({n}())" for n in alone)]
    return "\n".join(lines) + "\n", None


def note(got: dict) -> str:
    """다른 설비에도 쓸 지식 한 줄. 사람이 누르기 전에는 저장하지 않는다."""
    t = got.get("note")
    return " ".join(t.split())[:200] if isinstance(t, str) and len(t.strip()) > 3 else ""


def understand(caller: Caller, src, plan: dict, parts: List[dict], picked: List[str], text: str, said: List[dict],
               pics: List[Path], nums: List[dict] = ()) -> dict:
    """사람의 말을 알아듣는다. do: 답 | 고침 | 물음. 고침이면 ids(고칠 부품)와 work(할 일)."""
    rows = [{"id": p["id"], "name": p["name"], "basis": p["basis"], "n": len(p["boxes"]), "box": p["boxes"][0]} for p in parts]
    system, user = prompt.talk_prompt(plan.get("machine") or "", rows, picked, text, said, src.text, len(pics), nums)
    images = src.images + [p.read_bytes() for p in pics]
    for more in ("", "\n\n앞의 답은 JSON으로 읽히지 않았다. JSON만 답한다."):
        got, _ = extract_json(ask(caller, "talk", system, user + more, images))
        if isinstance(got, dict) and got.get("do") == "치수" and isinstance(got.get("dims"), dict) and got["dims"] \
                and set(got["dims"]) <= {d["name"] for d in nums}:
            return {"do": "치수", "reply": str(got.get("reply") or ""), "ids": [], "work": "", "dims": got["dims"], "note": note(got)}
        if isinstance(got, dict) and got.get("do") in ("답", "고침", "물음"):
            if got["do"] == "물음" and not str(got.get("reply") or "").strip():
                continue
            have = {p["id"] for p in parts}
            ids = [i for i in (got.get("ids") or []) if isinstance(i, str) and i in have]
            if got["do"] == "물음":
                raw = got.get("choices")
                choices = [s.strip()[:80] for s in raw if isinstance(s, str) and s.strip()] if isinstance(raw, list) else []
                return {"do": "물음", "reply": str(got["reply"])[:600], "ids": ids, "note": "",
                        "question": {"choices": list(dict.fromkeys(choices))[:4], "photo": got.get("photo") is True}}
            return {"do": got["do"], "reply": str(got.get("reply") or ""), "ids": ids, "work": str(got.get("work") or ""), "note": note(got)}
    raise ValueError("모델의 답을 읽지 못함")


def harm(before: List[dict], after: List[dict], names: List[str]) -> Optional[str]:
    """고치라고 하지 않은 것이 바뀌었으면 그 까닭."""
    now = {p["id"]: p for p in after}
    lost = [p["id"] for p in before if p["id"] not in now]
    if lost:
        return "있던 부품이 없어짐: " + ", ".join(lost[:10]) + ". 부품 id를 그대로 둔다"
    moved = [p["id"] for p in before if p.get("fn") not in names and (
        len(p["boxes"]) != len(now[p["id"]]["boxes"]) or
        any(abs(u - v) > SAME for a, b in zip(p["boxes"], now[p["id"]]["boxes"]) for s, t in zip(a, b) for u, v in zip(s, t)))]
    return "고치라고 하지 않은 부품이 바뀜: " + ", ".join(moved[:10]) if moved else None


def _span(parts: List[dict]):
    bs = [b for p in parts for b in p["boxes"]]
    return [min(b[0][k] for b in bs) for k in range(3)], [max(b[1][k] for b in bs) for k in range(3)]


def near(parts: List[dict], names: List[str], most: int = 40) -> List[dict]:
    """고칠 부품 가까이에 있는 부품. 가까운 것부터."""
    lo, hi = _span([p for p in parts if p.get("fn") in names])
    out = []
    for p in parts:
        if p.get("fn") in names:
            continue
        d, b = min((max(max(lo[k] - b[1][k], b[0][k] - hi[k], 0) for k in range(3)), b) for b in p["boxes"])
        if d <= NEAR:
            out.append((d, {"id": p["id"], "name": p["name"], "n": len(p["boxes"]), "box": b}))
    return [r for _, r in sorted(out, key=lambda x: x[0])[:most]]


def closeup(folder: Path, parts: List[dict]) -> List[Path]:
    """고칠 부품을 가까이서 두 방향으로 그린다. 실패하면 빈 목록."""
    lo, hi = _span(parts)
    c = [(a + b) / 2 for a, b in zip(lo, hi)]
    h = max(120.0, 1.5 * sum((b - a) ** 2 for a, b in zip(lo, hi)) ** .5)
    at = ",".join(f"{v:.1f}" for v in c)
    view = [f"{n}={','.join(f'{v + d * 1000:.1f}' for v, d in zip(c, way))}:{at}:{h:.0f}"
            for n, way in (("near1", (-.75, -1.25, .6)), ("near2", (.9, -1.1, -.35)))]
    subprocess.run([sys.executable, "-X", "utf8", "-m", "eqtwin.make.render", str(folder.resolve()), "iso", *view],
                   cwd=ROOT, capture_output=True, timeout=300)
    return [p for n in ("iso", "near1", "near2") if (p := folder / "render" / f"{n}.png").exists()]


def run(client, src, now: Path, out: Path, plan: dict, ids: List[str], text: str,
        tell: Callable[[str], None] = lambda t: None, echo=None, said: Optional[List[dict]] = None,
        on_target: Callable[[List[str]], None] = lambda ids: None) -> dict:
    """말을 알아듣고, 고치라는 말이면 고친다. said: 앞의 대화. on_target: 고칠 부품이 정해지면 부른다.
    now: 지금 판(unit.py)이 있는 폴더. 반환: best(새 판 또는 None), fns, changed, error, runs."""
    out = Path(out)
    base = out / "base"
    base.mkdir(parents=True, exist_ok=True)
    code = (Path(now) / "code" / "unit.py").read_text(encoding="utf-8")
    shutil.copy2(Path(now) / "parts.json", base / "parts.json")
    shutil.copy2(Path(now) / "unit.glb", base / "unit.glb")
    parts = json.loads((base / "parts.json").read_text(encoding="utf-8"))["parts"]
    if any("fn" not in p for p in parts):       # 함수 이름을 적기 전에 만든 설비
        tell("부품을 만든 코드를 찾는 중")
        r = run_unit(code, base)
        if not r.ok:
            return {"best": None, "fns": [], "changed": [], "error": r.error_line(), "runs": [], "reply": ""}
        parts = json.loads((base / "parts.json").read_text(encoding="utf-8"))["parts"]
    tell("지금 3D를 그림으로 찍는 중")
    pics = closeup(base, [p for p in parts if p["id"] in ids] or parts)
    caller = Caller(client, CallLog(out, getattr(client, "name", ""), echo=echo))
    tell("말을 알아듣는 중")
    got = understand(caller, src, plan, parts, ids, text, said or [], pics, dims.find(code))
    if got["do"] == "치수":                       # 숫자만 바꾸면 되는 말은 코드를 다시 쓰지 않는다
        return resize(now, out, plan, got["dims"], tell) | {"reply": got["reply"], "note": got["note"]}
    if got.get("question"):
        return {"best": None, "runs": [], "reply": got["reply"], "question": got["question"],
                "targets": got["ids"], "changed": [], "fns": [], "error": None}
    if got["do"] != "고침":
        return {"best": None, "fns": [], "changed": [], "error": None, "runs": [], "reply": got["reply"], "note": got["note"]}
    if got["ids"] and got["ids"] != ids:
        ids = got["ids"]
        pics = closeup(base, [p for p in parts if p["id"] in ids])
    elif not got["ids"]:                        # 새 부품만 더한다
        ids = []
    on_target(ids)
    text = text + (f"\n(할 일: {got['work']})" if got["work"] else "")
    fns = owners(code, parts, ids)
    mine = [p for p in parts if p["fn"] in fns]
    lines, where = code.splitlines(), functions(code)
    show = lambda keep: "\n\n\n".join("\n".join(lines[a:b]) for n, (a, b) in where.items() if keep(n))     # noqa: E731
    top = "\n".join(ln for k, ln in enumerate(lines) if not any(a <= k < b for a, b in where.values())).strip()
    makers = {p["fn"] for p in parts}
    system, user = prompt.part_fix_prompt(
        text=text, sources=src.text, names=[p.name for p in pics], functions=show(lambda n: n in fns) or "# 고칠 함수는 없다. 새 부품을 만드는 g_이름() 함수를 새로 쓴다. 부품 dict의 목록을 돌려준다",
        helpers=(top + "\n\n\n" + show(lambda n: n not in makers and n != "build")).strip(),
        target=[{"id": p["id"], "name": p["name"], "n": len(p["boxes"]), "box": p["boxes"][0]} for p in mine],
        picked=ids, around=near(parts, fns) if fns else [{"id": p["id"], "name": p["name"], "n": len(p["boxes"]), "box": p["boxes"][0]} for p in parts],
        plan=[p for p in plan["parts"] if any(m["id"].startswith(re.sub(r"_\d+$", "", str(p["id"]))) for m in mine)])
    images = src.images + [p.read_bytes() for p in pics]
    was = {p["id"] for p in parts}
    runs, more, error = [], "", None
    for t in range(1, TRIES + 1):
        tell("부품의 코드를 다시 쓰는 중" if t == 1 else f"고친 코드의 문제를 바로잡는 중 ({t - 1}번째)")
        answer = ask(caller, "part_fix", system, user + more, images)
        new, error = merge(code, answer, fns)
        if new:
            tell("코드를 실행해 3D를 만드는 중")
            folder = out / f"v{t}"
            res = run_unit(new, folder)
            error = None if res.ok else res.error_line()
            if res.ok:
                after = json.loads((folder / "parts.json").read_text(encoding="utf-8"))["parts"]
                error = harm(parts, after, fns)
        runs.append({"try": t, "ok": error is None, "error": error})
        if error is None:
            tell("3D를 그림으로 찍는 중")
            changed = [p["id"] for p in after if p["fn"] in fns or p["id"] not in was]
            closeup(folder, [p for p in after if p["id"] in changed])
            found = check.compare(plan, after)
            (folder / "plan_match.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
            return {"best": {"version": t, "folder": str(folder), "stats": res.stats, "match": found}, "fns": fns,
                    "changed": changed, "error": None, "runs": runs, "reply": got["reply"], "note": got["note"]}
        more = f"\n\n[네가 바로 전에 쓴 답]\n{answer}\n\n[문제]\n{error}\n\n원인을 고쳐 고칠 함수 전체를 다시 준다."
    return {"best": None, "fns": fns, "changed": [], "error": error, "runs": runs, "reply": ""}


def _changed(before: List[dict], after: List[dict]) -> List[str]:
    old = {p["id"]: p["boxes"] for p in before}
    return [p["id"] for p in after if old.get(p["id"]) != p["boxes"]]


def resize(now: Path, out: Path, plan: dict, values: Dict[str, float], tell: Callable[[str], None] = lambda t: None) -> dict:
    """이름 붙은 숫자만 바꿔 다시 실행한다. 모델을 부르지 않는다. 반환은 run과 같다."""
    before = json.loads((Path(now) / "parts.json").read_text(encoding="utf-8"))["parts"]
    fail = {"best": None, "fns": [], "changed": [], "reply": ""}
    try:
        new = dims.put((Path(now) / "code" / "unit.py").read_text(encoding="utf-8"), values)
    except ValueError as e:
        return fail | {"error": str(e), "runs": [{"try": 1, "ok": False, "error": str(e)}]}
    tell("바꾼 숫자로 3D를 다시 만드는 중")
    folder = Path(out) / "v1"
    res = run_unit(new, folder)
    error = None if res.ok else res.error_line()
    runs = [{"try": 1, "ok": res.ok, "error": error}]
    if error:
        return fail | {"error": "이 숫자로는 모양이 만들어지지 않습니다. " + error, "runs": runs}
    after = json.loads((folder / "parts.json").read_text(encoding="utf-8"))["parts"]
    found = check.compare(plan, after)
    (folder / "plan_match.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    return fail | {"best": {"version": 1, "folder": str(folder), "stats": res.stats, "match": found}, "error": None,
                   "changed": _changed(before, after), "runs": runs}


def name_dims(client, now: Path, out: Path, plan: dict, tell: Callable[[str], None] = lambda t: None, tries: int = 2) -> dict:
    """전에 만든 설비의 주된 치수에 이름을 붙인다. 모양이 조금이라도 달라지면 받지 않는다."""
    code = (Path(now) / "code" / "unit.py").read_text(encoding="utf-8")
    before = json.loads((Path(now) / "parts.json").read_text(encoding="utf-8"))["parts"]
    system, user = prompt.name_dims_prompt(code)
    caller, runs, more, error = Caller(client, CallLog(Path(out), getattr(client, "name", ""), echo=None)), [], "", None
    for t in range(1, tries + 1):
        tell("주된 치수에 이름을 붙이는 중" if t == 1 else "달라진 곳을 바로잡는 중")
        answer = ask(caller, "name_dims", system, user + more, [])
        new, error = extract_code(answer)
        if new:
            tell("모양이 그대로인지 확인하는 중")
            folder = Path(out) / f"v{t}"
            res = run_unit(new, folder)
            error = None if res.ok else res.error_line()
            if res.ok:
                after = json.loads((folder / "parts.json").read_text(encoding="utf-8"))["parts"]
                error = harm(before, after, []) or (f"새 부품이 생김: {len(after) - len(before)}개" if len(after) != len(before) else None)
                error = error or (None if len(dims.find(new)) >= 3 else "이름과 한글 설명을 붙인 치수가 3개보다 적음")
        runs.append({"try": t, "ok": error is None, "error": error})
        if error is None:
            found = check.compare(plan, after)
            (folder / "plan_match.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
            return {"best": {"version": t, "folder": str(folder), "stats": res.stats, "match": found}, "fns": [], "changed": [],
                    "error": None, "runs": runs, "reply": f"숫자로 고칠 수 있는 치수 {len(dims.find(new))}개를 찾았습니다. 모양은 그대로입니다."}
        more = f"\n\n[네가 바로 전에 쓴 코드]\n```python\n{new or answer}\n```\n\n[문제]\n{error}\n\n고친 코드 전체를 다시 준다."
    return {"best": None, "fns": [], "changed": [], "error": error, "runs": runs, "reply": ""}
