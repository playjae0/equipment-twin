"""사내 실행 한 번(`python run.py inhouse <도면 폴더>`): 판 확인 → llm-probe → 도면 읽기 → 반출 묶음.

1 판 확인   eqtwin 판·Python·패키지(requirements-lock.txt 대비)·반입 묶음·LLM 설정. FAIL이면 멈춘다.
2 probe     정답을 아는 작은 문제(연결·JSON·그림·CadQuery 코드)로 사내 LLM을 잰다. --probe skip이면 건너뜀
3 도면 읽기  DWG는 DXF로 바꾸고 장마다 엔티티 수를 센다(S0). 장 이름은 S001처럼 번호로만 남긴다
4 반출      export/ = inhouse.json(+ probe.json), 숫자·코드만. 반출 검사를 통과해야 쓴다

밖으로 가져올 것은 export/ 폴더 하나. 나머지(변환한 DXF, LLM 호출 기록)는 사내 보관.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import time
from collections import Counter
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from . import __version__
from .config import ROOT

Check = Tuple[str, str, str]
INHOUSE_FORMAT = "eqtwin-inhouse/2"
LOCK = ROOT / "requirements-lock.txt"
STAT_TYPES = ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "INSERT", "DIMENSION", "TEXT",
              "MTEXT", "HATCH", "LEADER", "MULTILEADER")


def lock_diff(lock: Path = LOCK) -> Tuple[List[str], List[str]]:
    """(설치 안 된 이름, 판이 다른 '이름 고정판→설치판'). 표식(; python_version)은 무시."""
    missing, other = [], []
    if not lock.exists():
        return missing, other
    for ln in lock.read_text(encoding="utf-8").splitlines():
        spec = ln.split("#")[0].split(";")[0].strip()
        if "==" not in spec:
            continue
        name, want = [x.strip() for x in spec.split("==", 1)]
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if have != want:
            other.append(f"{name} {want}->{have}")
    return missing, other


def version_checks(cfg: dict, kind: str) -> List[Check]:
    from .selftest import _llm, _manifest, _packages, _python
    out: List[Check] = [("OK", "eqtwin 판", __version__), _python()]
    out += [c for c in _packages() if c[0] != "OK"] or [("OK", "패키지", "필수 패키지 import 전부 됨")]
    missing, other = lock_diff()
    if missing or other:
        out.append(("WARN", "패키지 고정판", f"lock과 다름 {len(other)}, 없음 {len(missing)}: "
                    + ", ".join((other + missing)[:6]) + " — pip install -r requirements-lock.txt"))
    else:
        out.append(("OK", "패키지 고정판", "requirements-lock.txt와 같음"))
    out.append(_manifest())
    c2 = copy.deepcopy(cfg)
    c2["llm"]["client"] = kind
    st, name, msg = _llm(c2)
    if kind in ("none", "", None):
        st, msg = "WARN", "llm.client = none: probe를 건너뜀. config/inhouse.yaml에 client: openai(주소·모델)"
    elif st == "WARN" and kind in ("openai", "rawhttp"):
        st = "FAIL"   # 주소·모델·키가 없으면 probe가 첫 호출에서 멈춘다
    out.append((st, name, msg))
    return out


def _client(cfg: dict, kind: str, record: Optional[Path] = None):
    from .llm import ScriptClient, make_client
    if kind == "script":
        from .llm.probe import oracle
        return ScriptClient(fn=oracle)
    c = copy.deepcopy(cfg)
    if kind.startswith("exchange:"):
        c["llm"].setdefault("exchange", {})["dir"] = kind.split(":", 1)[1]
        kind = "exchange"
    return make_client(c, kind, record_path=record)


def sheet_numbers(st: dict) -> dict:
    """io.sheet.stats → 반출용 숫자(레이어·선 종류 이름은 빼고 개수만)."""
    t = st["types"]
    out = {"entities": st["total"]["entities"], "blocks": st["total"]["blocks"], "layers": len(st["layers"]),
           "linetypes": len(st["linetypes"]), "other_types": sum(v for k, v in t.items() if k not in STAT_TYPES)}
    out.update({k.lower(): t.get(k, 0) for k in STAT_TYPES})
    lt = {k.upper(): v for k, v in st["linetypes"].items()}
    out["hidden_like"] = sum(v for k, v in lt.items() if "HID" in k or "DASH" in k)
    out["center_like"] = sum(v for k, v in lt.items() if "CENT" in k)
    return out


def read_numbers(doc) -> dict:
    """도면 읽기(S0·S1·선계산) → 반출용 숫자·코드(문자·이름 없음)."""
    from .read import run as RR
    try:
        res = RR.read_doc(doc)
    except Exception as e:   # noqa: BLE001 - 읽기 실패는 코드로
        return {"read_code": "S1_FAIL", "read_error": type(e).__name__}
    sm = [p["summary"] for p in res["parts"]]
    dims = [d for s in sm for d in s["dimensions"]]
    warn = Counter(w["code"] for s in sm for w in s["consistency"])
    warn.update(w["code"] for w in res.get("warnings", []))
    return {"read_code": "S1_OK" if res.get("code", "READ_OK") == "READ_OK" else "S1_EMPTY", "borders": len(res["s1"]["sheets"]), "parts": len(sm),
            "views": sum(len(s["views"]) for s in sm),
            "methods": sorted({s["method"] for s in res["s1"]["sheets"]}),
            "method_by_symbol": sum(1 for s in res["s1"]["sheets"] if s["method_why"] == "symbol"),
            "dims": len(dims), "dims_linked": sum(1 for d in dims if d["link"].get("ok")),
            "loops": sum(len(s["loops"]) for s in sm), "circles": sum(len(s["circles"]) for s in sm),
            "candidates": sum(len(s["candidates"]) for s in sm), "balloons": sum(len(s["balloons"]) for s in sm),
            "bom_rows": sum(len(s["bom"]) for s in res["s1"]["sheets"]), "warnings": dict(warn)}


def _model_row(alias: str, r: dict, log_) -> dict:
    best = next((a for a in r.get("attempts", []) if a["n"] == r.get("best")), {}) or {}
    v = best.get("verify") or {}
    t = log_.totals()["total"]
    return {"sheet": alias, "code": r["code"], "calls": sum(r["calls"].values()), "attempts": len(r["attempts"]),
            "score": v.get("score"), "dims_ok": v.get("dims_ok"), "dims_checked": v.get("dims_checked"),
            "in_tokens": t.get("in_tokens"), "out_tokens": t.get("out_tokens"), "sec": r.get("seconds"),
            "reasons": sorted({x["code"] for x in r.get("reasons", [])}),
            "run_warnings": dict(Counter(w.get("code") for a in r["attempts"]
                                         for w in (a.get("run") or {}).get("warnings", []) if w.get("code")))}


def _inhouse_model(res: dict, files: List[Path], out: Path, client, log) -> None:
    """[4/7] 실도면 부품마다 S2~S6(사내 LLM). 결과 파일은 사내(out/model/<도면 이름>/), 반출은 숫자·코드만."""
    from .llm.calls import CallLog, Caller
    from .model.pipeline import run_part
    from .read import run as RR
    if client is None:
        log("[4/7] 부품 모델 건너뜀(LLM 없음 또는 --model skip)")
        res["steps"]["model"] = "skip"
        return
    log("[4/7] 부품 모델: 부품마다 S2~S6 한 줄(결과 코드·호출·토큰)")
    t0 = time.time()
    rows = []
    for i, p in enumerate(files, 1):
        alias = f"S{i:03d}"
        try:
            rd = RR.read_file(p)
        except Exception as e:   # noqa: BLE001
            rows.append({"sheet": alias, "code": "READ_FAIL", "error": type(e).__name__})
            continue
        for part in rd["parts"]:
            key = f"{part['sheet']}.{part['part']}"
            pdir = out / "model" / p.stem / key
            lg = CallLog(pdir, getattr(client, "name", "llm"))
            sh = next((x for x in rd["s1"]["sheets"] if x["id"] == part["sheet"]), None)
            try:
                r = run_part(part, Caller(client, lg), pdir, log=lambda s: None, sheet=sh)
            except Exception as e:   # noqa: BLE001 - ExchangePending은 위로
                from .llm.clients import ExchangePending
                if isinstance(e, ExchangePending):
                    res["steps"]["model"] = "pending"
                    raise
                rows.append({"sheet": alias, "code": "MODEL_ERROR", "error": type(e).__name__})
                continue
            row = _model_row(alias, r, lg) | {"part": part["part"]}
            rows.append(row)
            log(f"  {alias}.{part['part']} {row['code']} 점수 {row['score']} 치수 {row['dims_ok']}/{row['dims_checked']}"
                f" 호출 {row['calls']} 토큰 {row['in_tokens']}/{row['out_tokens']} {row['sec']} s"
                + (f" 사유 {','.join(row['reasons'])}" if row["reasons"] else ""))
    res["model"] = {"parts": len(rows), "codes": dict(Counter(r["code"] for r in rows)), "rows": rows}
    res["steps"]["model"] = "ok"
    res["seconds"]["model"] = round(time.time() - t0, 1)


def _inhouse_assembly(res: dict, dxf_dir: Path, out: Path, log) -> None:
    """[5/7] 조립도(부품표·풍선이 있는 장)가 있으면 배치 → out/assembly/assembly.glb. 반출은 숫자·코드만."""
    from .assy import run as AR
    try:
        asm, _parts = AR.scan(dxf_dir)
    except Exception as e:   # noqa: BLE001
        res["steps"]["assembly"] = "error"
        res["assembly_error"] = type(e).__name__
        return
    if not asm:
        log("[5/7] 조립 건너뜀(조립도 없음)")
        res["steps"]["assembly"] = "none"
        return
    log(f"[5/7] 조립: 조립도 {len(asm)}장")
    t0 = time.time()
    try:
        rep = AR.assemble(dxf_dir, out / "assembly", models=out / "model", log=lambda s: None)
    except Exception as e:   # noqa: BLE001 - 조립 실패는 코드로
        log(f"  조립 실패: {type(e).__name__}")
        res["steps"]["assembly"] = "error"
        res["assembly_error"] = type(e).__name__
        return
    n = AR.numbers(rep)
    res["assembly"] = n
    res["steps"]["assembly"] = "ok"
    res["seconds"]["assembly"] = round(time.time() - t0, 1)
    log(f"  부품표 행 {n['items']} 연결 {n['linked']} 배치 {n['instances']}/{n['qty_total']} 출처 {n['source']} "
        f"사유 {n['reasons']}")


def _inhouse_bench(res: dict, out: Path, client, bench: str, log) -> None:
    """[6/7] 합성 정답 세트를 사내 모델로: S5 통과·부피 IoU·치수 일치·호출·토큰."""
    from .model.bench import run_bench
    from .testset.gen import generate, model_names
    if client is None:
        log("[6/7] 합성 세트 정확도 건너뜀(LLM 없음 또는 --bench skip)")
        res["steps"]["bench"] = "skip"
        return
    log(f"[6/7] 합성 세트 정확도({bench}): 시험 도면 만들기 → 부품마다 S2~S6")
    t0 = time.time()
    ts = out / "testset"
    if not any(ts.glob("*.dxf")):
        generate(ts)
    only = model_names() if bench == "base" else None if bench == "all" else [x for x in bench.split(",") if x]
    try:
        rep = run_bench(ts, client, out / "bench", only, log=lambda s: log("  " + s))
    except Exception as e:   # noqa: BLE001
        from .llm.clients import ExchangePending
        if isinstance(e, ExchangePending):
            raise
        res["steps"]["bench"] = "error"
        res["bench_error"] = type(e).__name__
        return
    res["bench"] = rep["summary"]
    res["steps"]["bench"] = "pending" if any(r["code"] == "PENDING" for r in rep["rows"]) else "ok"
    res["seconds"]["bench"] = round(time.time() - t0, 1)


def run_inhouse(root: Path, cfg: dict, kind: str, out: Optional[Path] = None, probe: str = "run",
                limit: Optional[int] = None, log: Callable[[str], None] = print, model: str = "run",
                bench: str = "base", client=None) -> Tuple[int, dict]:
    """(종료 코드, inhouse.json 내용). 0 = 끝, 1 = 판 확인 FAIL·입력 없음·오류, 2 = exchange 답 대기."""
    from .io import sheet as SH
    from .io.dwg import prepare_drawings
    from .llm.base import LLMError
    from .llm.clients import ExchangePending
    from .llm.probe import check_exportable, lines as probe_lines, run_probe

    t_all = time.time()
    root = Path(root)
    out = Path(out) if out else ROOT / cfg.get("run_dir", "runs") / "inhouse" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    exp = out / "export"
    kind0 = kind.split(":", 1)[0]
    res: dict = {"format": INHOUSE_FORMAT, "version": __version__, "client": kind0, "steps": {}, "checks": {},
                 "seconds": {}}

    def done(code: int) -> Tuple[int, dict]:
        res["seconds"]["total"] = round(time.time() - t_all, 1)
        exp.mkdir(parents=True, exist_ok=True)
        bad = check_exportable(res)
        if bad:   # 코드·숫자만 남겨야 한다(여기 걸리면 프로그램 결함)
            raise ValueError("inhouse.json 반출 검사 실패: " + ", ".join(bad[:5]))
        (exp / "inhouse.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return code, res

    log(f"[1/7] 판 확인 (eqtwin {__version__})")
    t0 = time.time()
    checks = version_checks(cfg, kind0)
    for st, name, msg in checks:
        log(f"  [{st}] {name}: {msg}")
    keymap = {"eqtwin 판": "eqtwin", "Python": "python", "패키지 고정판": "lock", "반입 묶음 무결성": "manifest",
              "LLM 설정": "llm", "패키지": "packages"}
    for st, name, _ in checks:
        k = keymap.get(name) or ("pkg:" + name.split()[-1] if name.startswith("패키지 ") else "other")
        res["checks"][k[:40]] = st
    res["seconds"]["check"] = round(time.time() - t0, 1)
    if any(c[0] == "FAIL" for c in checks):
        res["steps"]["check"] = "fail"
        log("판 확인 FAIL: 위 항목을 고친 뒤 다시 실행. 이후 단계는 돌리지 않았다.")
        return done(1)
    res["steps"]["check"] = "ok"
    if not root.exists():
        log(f"[FAIL] 도면 폴더 없음: {root}")
        res["steps"]["input"] = "missing"
        return done(1)

    if probe == "skip" or kind0 in ("none", ""):
        log("[2/7] llm-probe 건너뜀")
        res["steps"]["probe"] = "skip"
    else:
        log("[2/7] llm-probe: 사례마다 한 줄(초·토큰)")
        t0 = time.time()
        pdir = out / "probe"
        rec = pdir / "calls.jsonl"
        pdir.mkdir(parents=True, exist_ok=True)
        try:
            pclient = client or _client(cfg, kind, None if kind.startswith("exchange") else rec)
            pres = run_probe(pclient, pdir, echo=lambda s: log("  " + s))
        except ExchangePending as e:
            log(f"[대기] exchange 답 필요: {e.request_path} — 답 파일을 채운 뒤 같은 명령을 다시 실행")
            res["steps"]["probe"] = "pending"
            return done(2)
        except (LLMError, OSError, ValueError, RuntimeError) as e:
            log(f"[FAIL] llm-probe: {type(e).__name__}: {str(e)[:300]}")
            res["steps"]["probe"] = "error"
            return done(1)
        for ln in probe_lines(pres):
            log(ln)
        exp.mkdir(parents=True, exist_ok=True)
        shutil.copy(pdir / "probe.json", exp / "probe.json")
        res["steps"]["probe"] = "ok"
        res["seconds"]["probe"] = round(time.time() - t0, 1)
        res["probe"] = {k: {kk: v.get(kk) for kk in ("cases", "final_ok", "iou", "run_ok", "in_tokens", "out_tokens")
                            if kk in v} for k, v in pres["items"].items()}

    log(f"[3/7] 도면 읽기: {root}")
    t0 = time.time()
    try:
        dxf_dir, rep = prepare_drawings(root, out / "work", cfg.get("dwg") or {})
    except OSError as e:
        log(f"[FAIL] 도면 준비: {type(e).__name__}: {e}")
        res["steps"]["read"] = "error"
        return done(1)
    if rep is not None:
        res["convert"] = {"total": len(rep.items), "ok": rep.ok, "codes": rep.codes()}
        log(f"  DWG {len(rep.items)}개 → DXF {rep.ok}개" + (f" ({rep.message()})" if rep.failed else ""))
    files = sorted(list(dxf_dir.glob("*.dxf")) + list(dxf_dir.glob("*.DXF")), key=lambda p: p.name.lower())
    if limit:
        files = files[:limit]
    rows = []
    for i, p in enumerate(files, 1):
        alias = f"S{i:03d}"
        t1 = time.time()
        try:
            doc = SH.load(p)
            nums = sheet_numbers(SH.stats(doc))
            row = {"sheet": alias, "code": "READ_OK", **nums, **read_numbers(doc)}
        except Exception as e:   # noqa: BLE001 - 장별 실패를 코드로 남기고 계속
            row = {"sheet": alias, "code": "READ_FAIL", "error": type(e).__name__}
        row["sec"] = round(time.time() - t1, 2)
        rows.append(row)
        log(f"  {alias} {row['code']} 엔티티 {row.get('entities', '-')} 치수 {row.get('dimension', '-')} "
            f"숨은선 {row.get('hidden_like', '-')} | 도곽 {row.get('borders', '-')} 부품 {row.get('parts', '-')} "
            f"뷰 {row.get('views', '-')} 치수 연결 {row.get('dims_linked', '-')}/{row.get('dims', '-')} "
            f"경고 {sum(row.get('warnings', {}).values()) if 'warnings' in row else '-'} {row['sec']} s")
    res["sheets"] = rows
    res["steps"]["read"] = "ok" if rows else "no_dxf"
    res["seconds"]["read"] = round(time.time() - t0, 1)
    if not rows:
        log(f"[FAIL] DXF 0개: {root}")
        return done(1)

    llm_on = kind0 not in ("none", "") or client is not None
    if llm_on and (model != "skip" or bench != "skip") and client is None:
        try:
            client = _client(cfg, kind, None)
        except (LLMError, OSError, ValueError, RuntimeError) as e:
            log(f"[FAIL] LLM 연결: {type(e).__name__}: {str(e)[:200]}")
            res["steps"]["model"] = "error"
            return done(1)
    try:
        _inhouse_model(res, files, out, client if (llm_on and model != "skip") else None, log)
        _inhouse_assembly(res, dxf_dir, out, log)
        _inhouse_bench(res, out, client if (llm_on and bench != "skip") else None, bench, log)
    except ExchangePending as e:
        log(f"[대기] exchange 답 필요: {e.request_path} — 답 파일을 채운 뒤 같은 명령을 다시 실행")
        return done(2)

    log("[7/7] 반출 묶음")
    res["steps"]["export"] = "ok"
    code, res = done(0)
    log(f"반출할 것: {exp} 폴더 하나 (" + ", ".join(sorted(p.name for p in exp.iterdir())) + ") — 숫자·코드만")
    log(f"사내 보관: {out}")
    log(f"걸린 시간 {res['seconds']['total']} s")
    return code, res
