"""LLM이 쓴 CadQuery 코드의 제한 실행(계획서 09 5절).

1) 정적 검사(AST): import는 cadquery·math만, 위험한 이름·밑줄 속성·파일 입출력 메서드 금지, build 함수 필수.
2) 실행: 별도 프로세스 `python -I`(사용자 site·환경변수 무시), 시간 제한, 제한된 builtins와 import.
   LLM 코드는 파일을 쓰지 않는다. 결과 솔리드는 실행기(_runner.py)가 정해진 출력 폴더에 STEP·BREP으로 쓴다.
네트워크는 import 차단(socket·urllib 등 불가)으로 막는다. 운영체제 수준 격리는 아니다.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

ALLOWED_IMPORTS = {"cadquery", "math"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                "delattr", "input", "breakpoint", "exit", "quit", "help", "memoryview", "__builtins__", "type",
                "object", "super", "classmethod", "staticmethod", "property"}
BANNED_ATTRS = {"exporters", "importers", "occ_impl", "vis", "cqgi", "OCP", "wrapped", "rG", "fG", "selectors",
                "plugins", "assembly", "sketch_solver", "operators", "utils"}
BANNED_ATTR_RX = re.compile(r"^(export|import|save|load|show|dxf|to_file|from_file|write|read)", re.I)
RUNNER = Path(__file__).resolve().parent / "_runner.py"


def check_code(src: str) -> List[str]:
    """위반 목록(줄 번호 포함 문장). 빈 목록이면 통과."""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"{e.lineno}행: 문법 오류 {e.msg}"]
    bad: List[str] = []
    has_build = False
    for node in ast.walk(tree):
        ln = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS or "." in a.name:
                    bad.append(f"{ln}행: import {a.name} 금지(cadquery·math만)")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "") not in ALLOWED_IMPORTS or node.level:
                bad.append(f"{ln}행: from {node.module} import 금지(cadquery·math만)")
            for a in node.names:
                if a.name == "*" or a.name.startswith("_") or a.name in BANNED_ATTRS or BANNED_ATTR_RX.match(a.name):
                    bad.append(f"{ln}행: from {node.module} import {a.name} 금지")
        elif isinstance(node, ast.Name):
            if node.id in BANNED_NAMES or node.id.startswith("__"):
                bad.append(f"{ln}행: 이름 {node.id} 금지")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                bad.append(f"{ln}행: 밑줄로 시작하는 속성 .{node.attr} 금지")
            elif node.attr in BANNED_ATTRS or BANNED_ATTR_RX.match(node.attr):
                bad.append(f"{ln}행: 속성 .{node.attr} 금지(파일 입출력·내부 접근)")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bad.append(f"{ln}행: global·nonlocal 금지")
        elif isinstance(node, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith, ast.Lambda)) and \
                not isinstance(node, ast.Lambda):
            bad.append(f"{ln}행: 비동기 구문 금지")
        elif isinstance(node, ast.ClassDef):
            bad.append(f"{ln}행: class 정의 금지")
        elif isinstance(node, ast.FunctionDef) and node.name == "build" and node in tree.body:
            has_build = True
    if not has_build:
        bad.append("build(dwg) 함수가 맨 바깥에 없음")
    return bad


@dataclass
class RunResult:
    ok: bool
    seconds: float
    error: Optional[Dict[str, Any]] = None      # {"kind": check|timeout|exception|result, "type", "line", "message"}
    stats: Dict[str, Any] = field(default_factory=dict)
    step: Optional[str] = None
    brep: Optional[str] = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "seconds": round(self.seconds, 3), "error": self.error, "stats": self.stats,
                "step": self.step, "brep": self.brep}

    def error_line(self) -> str:
        e = self.error or {}
        where = f"{e.get('line')}행: " if e.get("line") else ""
        return f"[{e.get('kind')}] {where}{e.get('type', '')} {e.get('message', '')}".strip()


def run_code(code: str, dwg: dict, out_dir: Path, timeout_s: float = 60.0, python: Optional[str] = None) -> RunResult:
    """검사 → 별도 프로세스 실행 → model.step·model.brep·run.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    bad = check_code(code)
    if bad:
        line = None
        m = re.match(r"(\d+)행", bad[0])
        if m:
            line = int(m.group(1))
        res = RunResult(False, time.time() - t0, {"kind": "check", "type": "Forbidden", "line": line,
                                                   "message": "; ".join(bad[:5])})
        _save(out_dir, res)
        return res
    for name in ("model.step", "model.brep", "result.json"):
        (out_dir / name).unlink(missing_ok=True)
    payload = json.dumps({"code": code, "dwg": dwg}, ensure_ascii=False)
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE",
                                                        "LANG", "LC_ALL")}
    try:
        p = subprocess.run([python or sys.executable, "-I", "-X", "utf8", str(RUNNER), str(out_dir)], input=payload,
                           capture_output=True, text=True, encoding="utf-8", timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired:
        res = RunResult(False, time.time() - t0, {"kind": "timeout", "type": "Timeout", "line": None,
                                                   "message": f"{timeout_s:.0f}초 안에 끝나지 않음"})
        _save(out_dir, res)
        return res
    rp = out_dir / "result.json"
    if not rp.exists():
        res = RunResult(False, time.time() - t0, {"kind": "exception", "type": "RunnerError", "line": None,
                                                   "message": (p.stderr or p.stdout or "")[-800:]})
        _save(out_dir, res)
        return res
    r = json.loads(rp.read_text(encoding="utf-8"))
    res = RunResult(bool(r.get("ok")), time.time() - t0, r.get("error"), r.get("stats") or {},
                    str(out_dir / "model.step") if r.get("ok") else None,
                    str(out_dir / "model.brep") if r.get("ok") else None)
    _save(out_dir, res)
    return res


def _save(out_dir: Path, res: RunResult) -> None:
    (out_dir / "run.json").write_text(json.dumps(res.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
