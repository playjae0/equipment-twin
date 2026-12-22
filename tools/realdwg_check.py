"""실도면 폴더 견고성 점검: DXF마다 별도 프로세스로 읽기(S0·S1·선계산·요약·크롭)를 끝까지 돌린다.

python tools/realdwg_check.py <폴더> --out <결과 폴더> [--timeout 180]
결과: <결과 폴더>/realdwg_check.json, 파일마다 한 줄 출력. 크래시(예외로 멈춤)·시간 초과가 0이어야 통과(종료 코드 0).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ONE = r'''
import json, sys, time, traceback
sys.path.insert(0, sys.argv[1])
t0 = time.time()
row = {"stage": "start"}
try:
    from eqtwin.read import run as RR
    from eqtwin.read import crop as CR
    res = RR.read_file(sys.argv[2])
    row["stage"] = "read"
    RR.write(res, sys.argv[3])
    CR.write_crops(res, sys.argv[3] + "/crops")
    row["stage"] = "done"
    row["code"] = res.get("code", "READ_OK")
    row["sheets"] = len(res["s1"]["sheets"])
    row["parts"] = len(res["parts"])
    row["views"] = sum(len(p["views"]) for p in res["parts"])
    w = []
    for p in res["parts"]:
        w += [x.get("code") for x in p["summary"].get("consistency", [])]
    w += [x.get("code") for x in res.get("warnings", [])]
    row["warnings"] = sorted(w)
    row["dims"] = sum(len(p["summary"].get("dimensions", [])) for p in res["parts"])
    row["callouts"] = sum(len(p["summary"].get("callouts", [])) for p in res["parts"])
except Exception as e:  # noqa: BLE001
    tb = traceback.extract_tb(e.__traceback__)
    last = [f for f in tb if "eqtwin" in f.filename] or tb
    row["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    row["where"] = f"{last[-1].filename.split('eqtwin')[-1]}:{last[-1].lineno}" if last else ""
row["sec"] = round(time.time() - t0, 2)
print(json.dumps(row, ensure_ascii=False))
'''


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout", type=float, default=180)
    a = ap.parse_args(argv)
    root, out = Path(a.folder), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() != ".dxf" or any(s.startswith("_") for s in p.relative_to(root).parts):
            continue
        rel = p.relative_to(root)
        od = out / str(rel).replace("/", "__").replace("\\", "__")
        t0 = time.time()
        try:
            r = subprocess.run([sys.executable, "-I", "-c", ONE, str(ROOT), str(p), str(od)],
                               capture_output=True, text=True, timeout=a.timeout)
            line = (r.stdout.strip().splitlines() or ["{}"])[-1]
            row = json.loads(line) if line.startswith("{") else {"error": "no output", "where": r.stderr[-200:]}
        except subprocess.TimeoutExpired:
            row = {"error": f"timeout {a.timeout:.0f}s", "sec": round(time.time() - t0, 1)}
        row["file"] = str(rel)
        rows.append(row)
        print(json.dumps({k: row.get(k) for k in ("file", "code", "parts", "views", "warnings", "error", "where", "sec")},
                         ensure_ascii=False), flush=True)
    crash = [r for r in rows if r.get("error")]
    codes = Counter(r.get("code") for r in rows if not r.get("error"))
    warn = Counter(w for r in rows for w in r.get("warnings", []))
    summ = {"files": len(rows), "crash": len(crash), "codes": dict(codes), "warnings": dict(warn),
            "max_sec": max((r.get("sec", 0) for r in rows), default=0)}
    (out / "realdwg_check.json").write_text(json.dumps({"summary": summ, "rows": rows}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    print(json.dumps(summ, ensure_ascii=False))
    return 0 if not crash else 1


if __name__ == "__main__":
    sys.exit(main())
