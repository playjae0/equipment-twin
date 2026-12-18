"""사내 실행 한 번(`python run.py inhouse <DXF 폴더>`): 판 확인 → llm-probe → 권장 설정 → flow-bench → 반출 묶음.

1 판 확인   eqtwin 판·Python·패키지(requirements-lock.txt 대비)·반입 묶음·LLM 설정·키 환경변수. FAIL이면 멈춘다.
2 probe     mock 문제로 사내 LLM 성능 점검(quick 기본, --probe full|skip). runs/inhouse/<시각>/probe/
3 설정      probe_recommend.yaml(agent·flow·llm 온도)을 지금 설정 위에 덮어 config_used.yaml로 저장
4 bench     그 설정으로 폴더의 DXF 전부에 워크플로우(문서 08) 무개입 실행. 호출마다 토큰·초 한 줄
5 반출      export/ = probe.json + flow_bench_summary.json·md + inhouse.json(숫자·코드만, 반출 검사 통과)

장별 과정(그림·요청 원문·glb)과 config_used.yaml은 사내 보관. 밖으로 가져올 것은 export/ 폴더 하나.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import yaml

from . import __version__
from .config import ROOT

Check = Tuple[str, str, str]
INHOUSE_FORMAT = "eqtwin-inhouse/1"
LOCK = ROOT / "requirements-lock.txt"
MIN_PY = (3, 10)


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
    from .selftest import _llm, _manifest, _packages
    out: List[Check] = [("OK", "eqtwin 판", f"{__version__} (inhouse 명령은 0.25.0부터. 없다고 나오면 main을 새로 받기)")]
    v = sys.version_info
    out.append(("OK" if (v.major, v.minor) >= MIN_PY else "FAIL", "Python",
                f"{v.major}.{v.minor}.{v.micro}" + ("" if (v.major, v.minor) >= MIN_PY else " (3.10 이상 필요)")))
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
        st, msg = "FAIL", "llm.client = none. config/inhouse.yaml에 client: openai(주소·모델) 또는 --llm mock(구조 확인)"
    elif st == "WARN" and kind in ("openai", "rawhttp"):
        st = "FAIL"   # 주소·모델·키가 없으면 probe가 첫 호출에서 멈춘다
    out.append((st, name, msg))
    return out


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merge(out.get(k) or {}, v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _client(cfg: dict, kind: str, oracle=None, record: Optional[Path] = None):
    from .llm import make_client
    c = copy.deepcopy(cfg)
    if kind.startswith("exchange:"):
        c["llm"].setdefault("exchange", {})["dir"] = kind.split(":", 1)[1]
        kind = "exchange"
    return make_client(c, oracle, kind, record_path=record)


def run_inhouse(root: Path, cfg: dict, kind: str, out: Optional[Path] = None, probe: str = "quick",
                limit: Optional[int] = None, log: Callable[[str], None] = print,
                sheets_fn: Optional[Callable] = None, flow_fn: Optional[Callable] = None) -> Tuple[int, dict]:
    """(종료 코드, inhouse.json 내용). 0 = 다섯 단계 끝, 1 = 판 확인 FAIL·입력 없음·오류, 2 = exchange 답 대기.
    sheets_fn·flow_fn = probe 문제 도면(mock.probe_sheets, cli.py가 넣는다. eqtwin은 mock을 import하지 않는다)."""
    from .flow.bench import export_summary, lines as bench_lines, run_flow_bench
    from .llm.base import LLMError
    from .llm.clients import ExchangePending
    from .llm.probe import ITEMS, build_cases, check_exportable, lines as probe_lines, oracle_for, run_probe

    t_all = time.time()
    root = Path(root)
    out = Path(out) if out else ROOT / cfg.get("run_dir", "runs") / "inhouse" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    exp = out / "export"
    res: dict = {"format": INHOUSE_FORMAT, "version": __version__, "client": kind.split(":", 1)[0], "probe": probe,
                 "steps": {}, "checks": {}, "seconds": {}}

    def done(code: int) -> Tuple[int, dict]:
        res["seconds"]["total"] = round(time.time() - t_all, 1)
        exp.mkdir(parents=True, exist_ok=True)
        bad = check_exportable(res)
        if bad:   # 코드·숫자만 남기고 다시 검사(여기 걸리면 프로그램 결함)
            raise ValueError("inhouse.json 반출 검사 실패: " + ", ".join(bad[:5]))
        (exp / "inhouse.json").write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return code, res

    # 1 판 확인
    log(f"[1/5] 판 확인 (eqtwin {__version__})")
    t0 = time.time()
    checks = version_checks(cfg, kind.split(":", 1)[0])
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
        log(f"[FAIL] DXF 폴더 없음: {root}")
        res["steps"]["input"] = "missing"
        return done(1)

    # 2 probe
    rec_yaml = None
    if probe == "skip":
        log("[2/5] llm-probe 건너뜀(--probe skip): 지금 설정 그대로")
        res["steps"]["probe"] = "skip"
    else:
        log(f"[2/5] llm-probe ({probe}): mock 문제로 사내 LLM 점검. 사례마다 한 줄(초·토큰)")
        t0 = time.time()
        pdir = out / "probe"
        rec = pdir / "llm" / "calls.jsonl"
        rec.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory() as work:
                cases = build_cases(Path(work), quick=probe == "quick", items=ITEMS, sheets_fn=sheets_fn,
                                    flow_fn=flow_fn)
                client = _client(cfg, kind, oracle_for(cases), None if kind.startswith("exchange") else rec)
                pres = run_probe(client, cases, pdir, quick=probe == "quick", client_kind=kind.split(":", 1)[0],
                                 version=__version__, log=log)
        except ExchangePending as e:
            log(f"[대기] exchange 답 필요: {e.request_path} — 답 파일을 채운 뒤 같은 명령을 다시 실행")
            res["steps"]["probe"] = "pending"
            return done(2)
        except (LLMError, OSError, ValueError) as e:
            log(f"[FAIL] llm-probe: {type(e).__name__}: {str(e)[:300]}")
            res["steps"]["probe"] = "error"
            return done(1)
        for ln in probe_lines(pres):
            log(ln)
        rec_yaml = pdir / "probe_recommend.yaml"
        exp.mkdir(parents=True, exist_ok=True)
        shutil.copy(pdir / "probe.json", exp / "probe.json")
        res["steps"]["probe"] = "ok"
        res["seconds"]["probe"] = round(time.time() - t0, 1)
        res["probe_usage"] = {k: pres["items"]["usage"][k] for k in ("n_calls", "with_tokens", "in_tokens", "out_tokens")}

    # 3 설정
    log("[3/5] 권장 설정 반영 → config_used.yaml")
    cfg2 = cfg
    if rec_yaml is not None:
        over = yaml.safe_load(rec_yaml.read_text(encoding="utf-8")) or {}
        cfg2 = merge(cfg, over)
        for k in ("flow", "agent"):
            log(f"  {k}: " + ", ".join(f"{a}={b}" for a, b in (over.get(k) or {}).items()))
        t = ((over.get("llm") or {}).get("openai") or {}).get("temperature")
        if t is not None:
            log(f"  llm.openai.temperature={t}")
    (out / "config_used.yaml").write_text(yaml.safe_dump(cfg2, allow_unicode=True, sort_keys=False), encoding="utf-8")
    fl = cfg2.get("flow") or {}
    res["flow_used"] = {k: fl.get(k) for k in ("region_px", "zoom_px", "max_images", "max_calls")}
    res["flow_used"]["temperature"] = ((cfg2.get("llm") or {}).get("openai") or {}).get("temperature", 0.0)
    res["steps"]["config"] = "ok"

    # 4 bench
    log(f"[4/5] flow-bench: {root} (호출마다 한 줄: 단계·입력/출력 토큰·초·그림)")
    t0 = time.time()
    bdir = out / "bench"

    def factory(sd: Path):
        return _client(cfg2, kind)

    def show(i, n, it):
        l = it["llm"] or {}
        log(f"  [{i}/{n}] {it['alias']} {it['status']} {it['kind'] or '-'} 계획 {it['how'] or '-'} 수정 {it['fixes']} "
            f"LLM {l.get('calls', 0)}회 {l.get('in_tokens', 0)}+{l.get('out_tokens', 0)} 토큰 {it['seconds']} s")
    try:
        brep = run_flow_bench(root, bdir, factory, kind.split(":", 1)[0], limit=limit,
                              max_calls=int(fl.get("max_calls") or 4), on_item=show, on_call=log, look=fl)
    except (LLMError, OSError) as e:
        log(f"[FAIL] flow-bench: {type(e).__name__}: {str(e)[:300]}")
        res["steps"]["bench"] = "error"
        return done(1)
    if not brep["items"]:
        log(f"[FAIL] DXF 0개: {root} (DWG는 먼저 python run.py dwg <폴더>)")
        res["steps"]["bench"] = "no_dxf"
        return done(1)
    for ln in bench_lines(brep):
        log(ln)
    a = brep["aggregate"]
    res["steps"]["bench"] = "ok"
    res["seconds"]["bench"] = round(time.time() - t0, 1)
    res["bench"] = {"sheets": a["sheets"], "pass": a["pass"], "status": a["status"], "how": a["how"],
                    "calls_per_sheet": a.get("calls_per_sheet"), "tokens_per_sheet": a.get("tokens_per_sheet"),
                    "seconds_per_sheet": a.get("seconds_per_sheet"), "tokens": a["llm"]["total"]["tokens"]}

    # 5 반출
    log("[5/5] 반출 묶음")
    export_summary(brep, exp)
    res["steps"]["export"] = "ok"
    code, res = done(0)
    log(f"반출할 것: {exp} 폴더 하나 (" + ", ".join(sorted(p.name for p in exp.iterdir())) + ") — 숫자·코드만")
    log(f"사내 보관: {out} (config_used.yaml, probe/llm, bench/S001… 그림·요청 원문·glb)")
    log(f"걸린 시간 {res['seconds']['total']} s")
    return code, res
