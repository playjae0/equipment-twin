"""P6(계획서 11 7절, 축소판): 실도면 몇 장을 바로 CAD(A)와 장면 → CAD(B)로 같은 모델에 돌려 통과 여부·호출 수·토큰(추정)을 비교.

LLM은 exchange 폴더로 주고받는다(요청 파일을 쓰고 멈춤 → 답 파일이 생기면 다시 실행해 이어 감). 매번 새 작업 폴더에서
처음부터 다시 돌고, 이미 있는 답은 같은 요청 키로 다시 쓴다. 실도면은 레포 밖(라이선스).
사용: python tools/p6_eval/run.py --ex <주고받기 폴더> --work <작업 폴더> --out <결과.json> 도면.dxf ...
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eqtwin.llm.calls import CallLog, Caller                  # noqa: E402
from eqtwin.llm.clients import ExchangeClient, ExchangePending   # noqa: E402
from eqtwin.read.run import read_file                         # noqa: E402
from eqtwin.scene import cad_link as CL, inlet as SI, schema as SC   # noqa: E402


def one(dxf: Path, mode: str, ex: Path, work: Path) -> dict:
    res = read_file(dxf)
    s = SI.from_read(res, dxf.stem)
    d = work / mode / dxf.stem.replace(" ", "_")
    log = CallLog(d, "exchange")
    paths = {n["id"]: CL.choose_path(n, None)[0] for n in SC.parts(s)}
    try:
        rep = CL.to_cad(s, res, Caller(ExchangeClient(ex / mode), log), d, mode=mode)
    except ExchangePending as e:
        return {"status": "wait", "request": str(e.request_path)}
    t = log.totals()["total"]
    return {"status": "done", "nodes": {k: {"path": v["path"], "why": v["why"], "code": v["code"]} for k, v in rep.items()},
            "calls": t["calls"], "in_tokens": t["in_tokens"], "out_tokens": t["out_tokens"], "tokens": t["tokens"]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ex", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("dxf", nargs="+", type=Path)
    a = ap.parse_args()
    run = a.work / time.strftime("%H%M%S")
    rows = {}
    for f in a.dxf:
        for mode in ("direct", "scene"):
            r = one(f, mode, a.ex, run)
            rows[f"{f.stem}|{mode}"] = r
            print(f.stem, mode, r["status"], r.get("request") or {k: v["code"] for k, v in r.get("nodes", {}).items()},
                  r.get("calls"), flush=True)
    if a.out:
        a.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
