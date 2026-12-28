"""설비 코드 실행기(별도 프로세스). stdin: 코드, argv[1]: 출력 폴더. build.run_unit만 부른다."""
import builtins
import json
import math
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def tag_owner(ns: dict) -> None:
    """부품마다 만든 함수의 이름을 적는다. 나중에 그 함수만 고치기 위해서다."""
    def wrap(name, f):
        def g(*a, **k):
            got = f(*a, **k)
            for d in got if isinstance(got, (list, tuple)) else []:
                if isinstance(d, dict):
                    d.setdefault("fn", name)
            return got
        return g
    for n, f in list(ns.items()):
        if n.startswith("g_") and callable(f):
            ns[n] = wrap(n, f)


def main() -> int:
    out, code, t0 = Path(sys.argv[1]), sys.stdin.read(), time.time()
    err, stats = None, {}
    try:
        import cadquery as cq
        from eqtwin.cad._runner import SAFE_BUILTINS
        from eqtwin.make.build import export
        allowed = {"cadquery": cq, "math": math}

        def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level or name not in allowed:
                raise ImportError(f"import {name} 금지(cadquery·math만)")
            return allowed[name]
        safe = {n: getattr(builtins, n) for n in SAFE_BUILTINS if hasattr(builtins, n)}
        safe["__import__"] = guarded_import
        ns = {"__builtins__": safe, "__name__": "unit"}
        exec(compile(code, "unit.py", "exec"), ns)
        tag_owner(ns)
        stats = export(ns["build"](), out)
    except BaseException as e:  # noqa: BLE001 - 모든 실패를 결과로 돌려준다
        lines = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "unit.py"]
        err = {"kind": "exception", "type": type(e).__name__, "line": lines[-1] if lines else None, "message": str(e)[:600]}
    (out / "result.json").write_text(json.dumps({"ok": err is None, "seconds": round(time.time() - t0, 2), "error": err,
                                                 "stats": stats}, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
