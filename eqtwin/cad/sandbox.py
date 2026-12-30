from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

ALLOWED_IMPORTS = {"cadquery", "math"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
                "delattr", "input", "breakpoint", "exit", "quit", "help", "memoryview", "__builtins__", "type",
                "object", "super", "classmethod", "staticmethod", "property"}
BANNED_ATTRS = {"exporters", "importers", "occ_impl", "vis", "cqgi", "OCP", "wrapped", "rG", "fG", "selectors",
                "plugins", "assembly", "sketch_solver", "operators", "utils"}
BANNED_ATTR_RX = re.compile(r"^(export|import|save|load|show|dxf|to_file|from_file|write|read)", re.I)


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
