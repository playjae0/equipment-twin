"""시험 세트에서 S2~S6을 돌려 정답과 비교(계획서 09 v4 8절 R28).

부품마다: 결과 코드, S5 통과, 치수 맞음, 부피 IoU(정답 모델), 특징 재현, 호출 수·토큰. 장 묶음: 단품 15장(base),
작도 습관 변형 v01~v09(variants), 나머지(other).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..cad import export as E
from ..llm.calls import CallLog, Caller
from ..llm.clients import ExchangePending
from ..read import run as RR
from ..read.evaluate import _match_parts
from .features import feature_recall
from .pipeline import run_part


def oracle_client(model: str):
    """통로 확인용 대본 LLM: 정답 헬퍼판 코드(testset/models_dwg)를 답한다. 헬퍼판이 없으면 정답 모델 코드."""
    from ..llm import ScriptClient
    from ..testset.gen import MODELS_DIR
    p = MODELS_DIR.parent / "models_dwg" / f"{model}.py"
    code = (p if p.exists() else MODELS_DIR / f"{model}.py").read_text(encoding="utf-8")
    ans = '```json\n{"part": "script", "views": {}, "plan": [], "assumed": []}\n```\n```python\n' + code + "```\n"
    return ScriptClient(fn=lambda req: ans)


def group_of(sheet: str) -> str:
    if sheet.startswith("m"):
        return "base"
    if sheet[:3] in {f"v0{i}" for i in range(1, 10)}:
        return "variants"
    return "other"


def run_bench(ts_dir: Path, client, out: Path, only: Optional[Sequence[str]] = None, limits: Optional[dict] = None,
              log: Callable[[str], None] = print) -> dict:
    from ..testset.gen import run_model
    ts_dir, out = Path(ts_dir), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="eqtwin_bench_"))
    truth_cache = {}
    rows = []
    for dxf in sorted(ts_dir.glob("*.dxf")):
        sheet = dxf.stem
        if only and sheet not in only:
            continue
        ans = json.loads((ts_dir / f"{sheet}.answer.json").read_text(encoding="utf-8"))
        res = RR.read_file(dxf)
        match = _match_parts(ans["parts"], res)
        for i, ap in enumerate(ans["parts"]):
            part = match.get(i)
            row = {"sheet": sheet, "group": group_of(sheet), "model": ap["name"], "code": "READ_NO_PART"}
            if part is None:
                rows.append(row)
                continue
            pdir = out / sheet / f"{part['sheet']}.{part['part']}"
            cl = oracle_client(ap["name"]) if client == "script" else client
            log_ = CallLog(pdir, getattr(cl, "name", "llm"))
            caller = Caller(cl, log_) if cl is not None else None
            try:
                r = run_part(part, caller, pdir, limits, log)
            except ExchangePending as e:   # 외부 모델 답 대기: 요청 파일만 남기고 다음 부품
                row.update(code="PENDING", request=str(e.request_path))
                rows.append(row)
                log(f"{sheet} {ap['name']}: 답 대기 {e.request_path.name}")
                continue
            row.update(code=r["code"], calls=r["calls"], seconds=r.get("seconds"), tokens=log_.totals())
            if r.get("best") is not None:
                best = next(a for a in r["attempts"] if a["n"] == r["best"])
                row.update(s5=best["verify"]["pass"], score=best["verify"]["score"],
                           dims=[best["verify"]["dims_ok"], best["verify"]["dims_checked"]])
                if ap["name"] not in truth_cache:
                    truth_cache[ap["name"]] = run_model(ap["name"], work)[0]
                truth = truth_cache[ap["name"]]
                cand = E.to_origin(E.load(best["brep"]))
                row["iou"] = E.volume_iou(cand, truth)
                row["features"] = feature_recall(ap["name"], truth, cand)["by_kind"]
            rows.append(row)
            log(f"{sheet} {ap['name']}: {row['code']} S5 {row.get('s5')} IoU {row.get('iou')} 호출 {r['calls']}")
    summ = summarize(rows)
    rep = {"summary": summ, "rows": rows}
    (out / "model_bench.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def summarize(rows) -> dict:
    out = {}
    for g in ("base", "variants", "other", "all"):
        rs = [r for r in rows if g == "all" or r["group"] == g]
        if not rs:
            continue
        ious = [r["iou"] for r in rs if r.get("iou") is not None]
        feat = {}
        for r in rs:
            for k, (a, b) in (r.get("features") or {}).items():
                f = feat.setdefault(k, [0, 0])
                f[0] += a
                f[1] += b
        calls = [sum(r["calls"].values()) for r in rs if r.get("calls")]
        tin = sum((r.get("tokens") or {}).get("total", {}).get("in_tokens", 0) or 0 for r in rs)
        tout = sum((r.get("tokens") or {}).get("total", {}).get("out_tokens", 0) or 0 for r in rs)
        out[g] = {"parts": len(rs), "s5_pass": sum(1 for r in rs if r.get("s5")),
                  "iou_ge_095": sum(1 for x in ious if x >= 0.95),
                  "pass_and_iou": sum(1 for r in rs if r.get("s5") and (r.get("iou") or 0) >= 0.95),
                  "iou_median": sorted(ious)[len(ious) // 2] if ious else None,
                  "features": {k: f"{a}/{b}" for k, (a, b) in feat.items()},
                  "dims": f"{sum(r['dims'][0] for r in rs if r.get('dims'))}/"
                          f"{sum(r['dims'][1] for r in rs if r.get('dims'))}",
                  "calls_per_part": round(sum(calls) / len(calls), 2) if calls else None,
                  "tokens_in": tin, "tokens_out": tout,
                  "codes": {c: sum(1 for r in rs if r["code"] == c) for c in sorted({r["code"] for r in rs})}}
    return out
