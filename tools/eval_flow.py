"""R13 처음 사용자 시나리오 채점: 노란 테두리만 따라 누르는 가상 사용자(tests/js/smoke_flow.js).

mock D2 섞인 폴더(m1·m2 × seed)마다 그대로 따라가기(follow)와 조사 범위를 다시 그리기(redraw)를 돌려
끝까지 갔는지(멈춤 없음), 유닛 수 = 정답, 자기 대조, 클릭 수를 기록한다. node가 필요하다.

    python tools/eval_flow.py --seeds 5 --report docs/reports/r13_flow.json
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_r13_flow as T  # noqa: E402
from eqtwin.config import load_config  # noqa: E402
from mock.messy import write_messy  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--report")
    a = ap.parse_args(argv)
    rows = []
    for kind in ("m1", "m2"):
        for seed in range(a.seeds):
            tmp = Path(tempfile.mkdtemp())
            d2 = write_messy(tmp / "d2", kind, seed)
            cfg = T._merge(load_config(), json.loads(json.dumps(T.ENV)))
            (tmp / "root").mkdir()
            cfg["ui"]["drawings_root"] = str(tmp / "root")
            pl = json.loads((d2 / "prep_labels.json").read_text(encoding="utf-8"))
            crops = {f: v["crop"] for f, v in pl["files"].items() if v.get("crop")}
            truth = len(json.loads((d2 / "spec.json").read_text(encoding="utf-8"))["units"])
            for var in ("", "redraw"):
                cfg["ui"]["upload_dir"] = str(tmp / ("up" + var))
                t0 = time.time()
                r = T.flow_smoke(cfg, d2, tmp / ("w" + var), crops, var)
                rows.append({"b": f"{kind}_s{seed}", "var": var or "follow", "done": r.get("final_done"),
                             "stuck": r.get("stuck"), "units": r.get("units"), "truth": truth,
                             "verify": r.get("verify"), "clicks": r.get("clicks"), "draws": r.get("draws"),
                             "steps": r.get("steps"), "s": round(time.time() - t0, 1)})
                print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    ok = sum(1 for r in rows if r["done"] and not r["stuck"] and r["units"] == r["truth"])
    print(f"끝까지 감·유닛 = 정답: {ok}/{len(rows)}")
    if a.report:
        rep = {"note": "R13 처음 사용자 시나리오(tools/eval_flow.py). mock D2 섞인 폴더, 사내 LLM 자리는 정답 레이블 mock"
                       "(right_low: 카드 OK가 맞는 제안), 상자는 정답 범위.", "runs": len(rows), "done": ok, "rows": rows}
        Path(a.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
