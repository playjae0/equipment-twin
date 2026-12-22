"""R28 S5 게이트 재현: 정답 코드 S5·치수(15), 한 곳 바꾼 오답 거부(45), 정답 헬퍼판 S5(15).

python tools/model_gates.py <시험 세트 폴더> [--out gates.json]
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    from eqtwin.cad import export as E
    from eqtwin.cad.sandbox import run_code
    from eqtwin.model.mutants import make_mutants
    from eqtwin.model.verify import verify
    from eqtwin.read import run as RR
    from eqtwin.testset.gen import MODELS_DIR, model_names, run_model
    ap = argparse.ArgumentParser()
    ap.add_argument("testset")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    ts, work = Path(a.testset), Path(tempfile.mkdtemp(prefix="gates_"))
    rows = []
    for name in model_names():
        truth, _ = run_model(name, work)
        part = RR.read_file(ts / f"{name}.dxf")["parts"][0]
        v = verify(part, truth)
        r = run_code((MODELS_DIR.parent / "models_dwg" / f"{name}.py").read_text(encoding="utf-8"), part["dwg"],
                     work / f"{name}_dwg")
        hv = verify(part, E.to_origin(E.load(r.brep))) if r.ok else {"pass": False}
        k = [0]

        def run(code, name=name):
            k[0] += 1
            rr = run_code(code, {}, work / f"{name}_m{k[0]}")
            return E.to_origin(E.load(rr.brep)) if rr.ok else None
        ms = make_mutants(MODELS_DIR / f"{name}.py", 3, run,
                          lambda s: E.volume_iou(s, truth) >= 0.9999 and E.stats(s)["bbox"] == E.stats(truth)["bbox"])
        rej = sum(1 for m in ms if not verify(part, m["shape"])["pass"])
        row = {"model": name, "truth_pass": v["pass"], "dims": [v["dims_ok"], v["dims_checked"]],
               "helper_pass": hv["pass"], "mutants": len(ms), "rejected": rej}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    summ = {"truth_pass": sum(r["truth_pass"] for r in rows), "dims_all": sum(r["dims"][0] == r["dims"][1] for r in rows),
            "helper_pass": sum(r["helper_pass"] for r in rows), "mutants": sum(r["mutants"] for r in rows),
            "rejected": sum(r["rejected"] for r in rows), "models": len(rows)}
    print(json.dumps(summ, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summ, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if summ["truth_pass"] == summ["helper_pass"] == len(rows) and summ["rejected"] >= summ["mutants"] - 2 else 1


if __name__ == "__main__":
    sys.exit(main())
