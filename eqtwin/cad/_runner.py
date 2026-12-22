"""제한 실행기(별도 프로세스). stdin: {"code", "dwg"} JSON, argv[1]: 출력 폴더. sandbox.run_code만 부른다."""
import json
import math
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SAFE_BUILTINS = ("abs all any bool dict divmod enumerate filter float frozenset int isinstance len list map max min "
                 "pow print range reversed round set slice sorted str sum tuple zip True False None "
                 "ValueError TypeError ZeroDivisionError Exception ArithmeticError IndexError KeyError").split()


def main() -> int:
    out = Path(sys.argv[1])
    data = json.loads(sys.stdin.read())
    code = data["code"]
    err = None
    stats = {}
    try:
        import cadquery as cq
        from eqtwin.cad.dwgapi import Dwg
        import builtins as B
        allowed = {"cadquery": cq, "math": math}

        def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level or name not in allowed:
                raise ImportError(f"import {name} 금지(cadquery·math만)")
            return allowed[name]
        safe = {n: getattr(B, n) for n in SAFE_BUILTINS if hasattr(B, n)}
        safe["__import__"] = guarded_import
        ns = {"__builtins__": safe, "__name__": "model"}
        exec(compile(code, "model.py", "exec"), ns)
        dwg = Dwg(data.get("dwg") or {})
        res = ns["build"](dwg)
        shape = to_shape(res, cq)
        solids = shape.Solids()
        if not solids:
            raise ValueError("build()가 솔리드를 돌려주지 않음(빈 결과)")
        bb = shape.BoundingBox()
        stats = {"volume": round(shape.Volume(), 4), "n_solids": len(solids), "valid": bool(shape.isValid()),
                 "bbox": [round(v, 4) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)],
                 "used_numbers": sorted(set(dwg.used_numbers)), "warnings": dwg.warnings}
        shape.exportStep(str(out / "model.step"))
        shape.exportBrep(str(out / "model.brep"))
    except BaseException as e:  # noqa: BLE001 - 모든 실패를 결과로 돌려준다
        line = None
        for fr in traceback.extract_tb(e.__traceback__):
            if fr.filename == "model.py":
                line = fr.lineno
        err = {"kind": "exception", "type": type(e).__name__, "line": line, "message": str(e)[:600]}
    (out / "result.json").write_text(json.dumps({"ok": err is None, "error": err, "stats": stats},
                                                ensure_ascii=False), encoding="utf-8")
    return 0


def to_shape(res, cq):
    if isinstance(res, cq.Workplane):
        vals = [v for v in res.vals() if isinstance(v, cq.Shape)]
        if not vals:
            raise ValueError("build()가 돌려준 Workplane에 형상이 없음")
        return vals[0] if len(vals) == 1 else cq.Compound.makeCompound(vals)
    if isinstance(res, cq.Assembly):
        return res.toCompound()
    if isinstance(res, cq.Shape):
        return res
    raise TypeError(f"build()는 cadquery Workplane·Shape·Assembly를 돌려줘야 함({type(res).__name__})")


if __name__ == "__main__":
    sys.exit(main())
