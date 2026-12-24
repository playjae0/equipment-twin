"""바로 CAD(direct)와 장면 → CAD(scene)를 같은 도면·같은 LLM으로 돌려 결과 코드·호출·토큰을 비교한다(계획서 11 P6, 사내판).

python tools/compare_paths.py --out runs/compare [--llm openai|rawhttp|exchange:<폴더>] 도면1.dxf 도면2.dxf ...
LLM은 기본으로 설정의 llm.client를 쓴다. 결과: <out>/<시각>/compare_summary.json(숫자·코드만, 장 이름은 S001…),
부품 모델·호출 기록은 <out>/<시각>/<direct|scene>/S00n/(사내 보관).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    from eqtwin.cli import _model_client
    from eqtwin.config import load_config
    from eqtwin.llm.calls import CallLog, Caller
    from eqtwin.llm.clients import ExchangePending
    from eqtwin.read.run import read_file
    from eqtwin.scene import cad_link as CL, inlet as SI

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--llm", help="openai | rawhttp | exchange:폴더 (기본: 설정 llm.client)")
    ap.add_argument("dxf", nargs="+", type=Path)
    a = ap.parse_args(argv)
    cfg = load_config()
    client = _model_client(cfg, a.llm or cfg["llm"].get("client", "none"))
    if client is None:
        print("[FAIL] LLM 설정 없음(llm.client = none). config/inhouse.yaml 또는 --llm")
        return 1
    out = a.out / time.strftime("%Y%m%d_%H%M%S")
    rows = {}
    for i, f in enumerate(a.dxf, 1):
        sid = f"S{i:03d}"
        res = read_file(f)
        for mode in ("direct", "scene"):
            d = out / mode / sid
            log = CallLog(d, getattr(client, "name", "llm"))
            try:
                rep = CL.to_cad(SI.from_read(res, sid), res, Caller(client, log), d, mode=mode)
            except ExchangePending as e:
                print(f"답 대기(exchange): {e.request_path}")
                return 2
            t = log.totals()["total"]
            codes = sorted(str(v["code"]) for v in rep.values())
            rows[f"{sid}:{mode}"] = {"codes": codes, "calls": t["calls"],
                                     "in_tokens": t["in_tokens"], "out_tokens": t["out_tokens"]}
            print(sid, mode, codes, "호출", t["calls"], "토큰", t["in_tokens"], t["out_tokens"], flush=True)
    (out / "compare_summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("요약:", out / "compare_summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
