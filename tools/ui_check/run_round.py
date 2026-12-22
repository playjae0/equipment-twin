"""UI 점검 한 바퀴: 시나리오 A~F를 돌려 캡처·자동 측정을 모은다.

python tools/ui_check/run_round.py --out <폴더> --data <자료 JSON> --wp <WeasyPrint venv의 python> [--only A,D]
자료 JSON: voron·cr10(폴더), cr10_stems, assy(조립 설비 폴더, 매번 복사해 씀), assy_stems, twin_glb(시나리오 E).
"""
from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LLM = {"A": True, "B": True, "C": False, "D": True, "E": False, "F": False}


def _port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--wp", required=True)
    ap.add_argument("--only", default="A,B,C,D,E,F")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(Path(a.data).read_text(encoding="utf-8"))
    summary = {}
    for sc in a.only.split(","):
        tmp = Path(tempfile.mkdtemp(prefix=f"uicheck_{sc}_"))
        d = dict(data)
        if sc == "D":                                   # 조립 폴더는 매번 새로 복사(이전 결과가 남지 않게)
            d["assy"] = str(shutil.copytree(data["assy"], tmp / "assy"))
        dj = tmp / "data.json"
        dj.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        port = _port()
        args = [sys.executable, str(HERE / "serve.py"), str(port), str(tmp / "work")] + (["llm"] if LLM[sc] else [])
        srv = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=open(tmp / "server.log", "w"))
        try:
            for _ in range(60):
                try:
                    socket.create_connection(("127.0.0.1", port), 0.5).close()
                    break
                except OSError:
                    time.sleep(0.5)
            so = out / sc
            r = subprocess.run(["node", str(HERE / "capture.js"), f"http://127.0.0.1:{port}", sc, str(dj), str(so)],
                               capture_output=True, text=True, timeout=1800)
            print(r.stdout.strip() or r.stderr[-500:])
        finally:
            srv.terminate()
            srv.wait(10)
        log = (tmp / "server.log").read_text(encoding="utf-8", errors="replace")
        server_errors = [ln for ln in log.splitlines() if "Traceback" in ln or " 500 " in ln]
        r2 = subprocess.run([a.wp, str(HERE / "render.py"), str(so)], capture_output=True, text=True, timeout=1800)
        flow = json.loads((so / "flow.json").read_text(encoding="utf-8"))
        met = json.loads((so / "metrics.json").read_text(encoding="utf-8")) if (so / "metrics.json").exists() else {}
        summary[sc] = {"completed": flow["completed"], "steps": flow["steps"], "http_errors": flow["http_errors"],
                       "exceptions": flow["exceptions"], "server_errors": server_errors[:5],
                       "internal_terms": sorted({t for v in met.values() for t in v["internal_terms"]}),
                       "low_contrast": sorted({(x["text"], x["ratio"]) for v in met.values() for x in v["low_contrast"]})[:15],
                       "render": r2.stdout.strip()[-300:] or r2.stderr[-300:]}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: {"completed": v["completed"], "internal": len(v["internal_terms"]), "low": len(v["low_contrast"]),
                          "http": len(v["http_errors"]), "exc": len(v["exceptions"])} for k, v in summary.items()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
