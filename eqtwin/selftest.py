"""설치 확인(`python run.py selftest`). 회사 PC에서 zip을 풀고 pip 설치 직후 처음 돌리는 명령.

FAIL이 하나라도 있으면 종료 코드 1. WARN은 사내 설정(DWG 변환 도구, LLM 주소)이 비어 있는 등 쓰기 전에 채울 항목이다.
mock 1건 end-to-end: mock 설비 도면 생성 → 일괄 실행(판단 자리·명세·glb·자기 대조) → 반출 요약·누출 검사.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Tuple

from . import __version__
from .config import ROOT, load_config

MANIFEST = "MANIFEST.json"
PACKAGES = ["pydantic", "yaml", "ezdxf", "numpy", "shapely", "trimesh", "scipy", "networkx", "matplotlib",
            "fastapi", "uvicorn", "httpx"]

Check = Tuple[str, str, str]   # (OK|WARN|FAIL, 항목, 설명)


def _python() -> Check:
    v = sys.version_info
    s = f"{v.major}.{v.minor}.{v.micro}"
    if (3, 10) <= (v.major, v.minor) <= (3, 12):
        return "OK", "Python", s
    return "WARN", "Python", f"{s} (시험한 범위 3.10~3.12 밖)"


def _packages() -> List[Check]:
    out = []
    for name in PACKAGES:
        try:
            m = importlib.import_module(name)
            out.append(("OK", f"패키지 {name}", str(getattr(m, "__version__", "-"))))
        except Exception as e:  # noqa: BLE001
            out.append(("FAIL", f"패키지 {name}", f"{type(e).__name__}: {e}"))
    return out


def _manifest(root: Path = ROOT) -> Check:
    p = root / MANIFEST
    if not p.exists():
        return "OK", "반입 묶음 무결성", "MANIFEST.json 없음 (GitHub에서 받은 폴더·개발 폴더: 검사 생략)"
    man = json.loads(p.read_text(encoding="utf-8"))
    bad = []
    for rel, h in man.get("files", {}).items():
        f = root / rel
        if not f.exists():
            bad.append(f"없음 {rel}")
        elif hashlib.sha256(f.read_bytes()).hexdigest() != h:
            bad.append(f"다름 {rel}")
    if bad:
        return "FAIL", "반입 묶음 무결성", f"{len(bad)}건: " + ", ".join(bad[:5])
    return "OK", "반입 묶음 무결성", f"{man.get('version')} {man.get('commit', '')[:7]} 파일 {len(man.get('files', {}))}개 일치"


def _sites() -> List[Check]:
    from .llm.protocol import PROMPTS_DIR, RETRY_PROMPT, SYSTEM_PROMPT
    from .sites.registry import SiteRegistry
    reg = SiteRegistry.load()
    out = [("OK" if len(reg) == 26 else "FAIL", "판단 자리", f"{len(reg)}개")]
    miss = [n for n in (SYSTEM_PROMPT, RETRY_PROMPT) if not (PROMPTS_DIR / n).exists()]
    miss += [sd.prompt for sd in reg.all() if sd.prompt and not (PROMPTS_DIR / sd.prompt).exists()]
    out.append(("FAIL" if miss else "OK", "프롬프트 파일", ", ".join(miss) if miss else "전부 있음"))
    return out


def _ui() -> Check:
    try:
        from .ui.app import STATIC, create_app  # noqa: F401
        need = ["index.html", "app.js", "viewer.js", "style.css"]
        miss = [n for n in need if not (STATIC / n).exists()]
        if miss:
            return "FAIL", "작업대 화면 파일", "없음 " + ", ".join(miss)
        return "OK", "작업대 화면 파일", "index.html·app.js·viewer.js·style.css"
    except Exception as e:  # noqa: BLE001
        return "FAIL", "작업대 화면 파일", f"{type(e).__name__}: {e}"


def _dwg(cfg: dict) -> Check:
    from .io.dwg import tool_status
    st, msg = tool_status(cfg.get("dwg") or {})
    return st, "DWG 변환 도구", msg + ("" if st == "OK" else " — DXF는 그대로 쓸 수 있음")


def _llm(cfg: dict) -> Check:
    kind = cfg["llm"].get("client", "none")
    if kind == "none":
        return "WARN", "LLM 설정", "llm.client = none (LLM 자리는 사람 확인 큐로). 사내 config에 openai 등을 적는다"
    if kind == "openai":
        o = cfg["llm"].get("openai") or {}
        env = o.get("api_key_env", "EQTWIN_LLM_KEY")
        miss = [k for k in ("base_url", "model") if not o.get(k)]
        if miss:
            return "WARN", "LLM 설정", f"openai: {', '.join(miss)} 비어 있음"
        if not os.environ.get(env):
            return "WARN", "LLM 설정", f"openai: 환경변수 {env} 없음"
        return "OK", "LLM 설정", "openai (주소·모델·키 있음, 연결은 `llm ping`으로 확인)"
    if kind == "rawhttp":
        r = cfg["llm"].get("rawhttp") or {}
        return ("OK" if r.get("url") else "WARN"), "LLM 설정", "rawhttp " + ("url 있음" if r.get("url") else "url 비어 있음")
    return "OK", "LLM 설정", kind


def _e2e(cfg: dict) -> List[Check]:
    """mock 설비 1대: 생성 → 일괄 실행 → 반출 요약 → 누출 검사."""
    from mock.build import write_bundle

    from .batch.export import check_export, export_summary
    from .batch.run import run_batch
    from .pipeline.session import RunOptions
    out: List[Check] = []
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="eqtwin_selftest_") as td:
        root = Path(td) / "in"
        write_bundle(root, "m1", "d0", 0)
        c = json.loads(json.dumps(cfg))
        c["llm"]["client"] = "none"
        c.setdefault("dwg", {})["converter"] = "none"
        rep = run_batch(root, Path(td) / "batch", c, RunOptions(llm="none"), fixture_auto=True, log=lambda s: None)
        it = rep["items"][0]
        s = it.get("summary") or {}
        ok = (it["codes"][:1] == ["OK"] and s.get("units", 0) > 0 and s.get("verify_ok") == s.get("verify_sheets")
              and (Path(td) / "batch" / it["name"] / "model.glb").exists())
        out.append(("OK" if ok else "FAIL", "mock 1건 end-to-end",
                    f"코드 {' '.join(it['codes'])}, 유닛 {s.get('units')}, 자기 대조 {s.get('verify_ok')}/"
                    f"{s.get('verify_sheets')}, 사람 확인 {s.get('human_queue')}"))
        summ, bad = export_summary(Path(td) / "batch", Path(td) / "export")
        bad = bad or check_export(json.loads((Path(td) / "export" / "export_summary.json").read_text(encoding="utf-8")))
        out.append(("FAIL" if bad else "OK", "반출 요약 누출 검사",
                    "; ".join(bad[:3]) if bad else f"설비 {summ['counts']['equipment']}, 위반 0"))
    out[0] = (out[0][0], out[0][1], out[0][2] + f", {time.time() - t0:.1f} s")
    return out


def _probe() -> Check:
    """llm-probe 통로를 mock LLM으로 짧게 돈다(사례 생성·채점·반출 검사). 사내 LLM 품질은 `llm-probe`로 따로 잰다."""
    from mock.probe_sheets import make_flow_sheets, make_sheets

    from .llm import MockClient
    from .llm.probe import build_cases, check_exportable, oracle_for, run_probe
    with tempfile.TemporaryDirectory(prefix="eqtwin_probe_") as td:
        cases = build_cases(Path(td) / "w", quick=True, items=("json", "sheet_type", "pick", "agree"),
                            sheets_fn=make_sheets, flow_fn=make_flow_sheets)
        res = run_probe(MockClient(oracle_for(cases)), cases, Path(td) / "o", quick=True, client_kind="mock",
                        log=lambda s: None)
        it = res["items"]
        ok = (it["json"]["exact"] == 1.0 and it["sheet_type"]["acc"] == 1.0 and it["pick"]["acc"] == 1.0
              and all(v["pass"] == 1.0 and v["agree"] == 1.0 for v in it["agree"]["by_temp"].values())
              and "usage" in it and not check_exportable(res))
    return ("OK" if ok else "FAIL"), "llm-probe 구조(mock, pick·agree·usage 포함)", \
        f"사례 {len(cases)}건, 반출 검사 {'통과' if ok else '실패'}"


def _agent(cfg: dict) -> Check:
    """에이전트 통로를 대본 작업자(mock 단품 1건)로 돈다: 도구 호출·기록·3D·대조·보고. 사내 LLM 품질은 agent-bench로 잰다."""
    from mock.agent_script import ScriptedAgent, make_sets

    from .agent import run_agent
    from .pipeline.session import dxf_files
    with tempfile.TemporaryDirectory(prefix="eqtwin_agent_") as td:
        sets = make_sets(Path(td) / "s", quick=True)
        s = next(v for v in sets.values() if v["kind"] == "part")
        out = Path(td) / "o"
        res = run_agent(dxf_files(s["dir"]), cfg, ScriptedAgent(s["truth"]), out)
        ok = res.end == "done" and (out / "model.glb").exists() and (out / "agent" / "trace.jsonl").exists()
        score = res.verify.get("score") if res.verify else None
        # agent-bench 통로와 반출 검사(같은 단품 1건)
        from .agent.bench import export_bench, run_bench
        rep = run_bench(s["dir"], Path(td) / "b", cfg, lambda src, rec: ScriptedAgent(s["truth"]), "script")
        _, bad = export_bench(Path(td) / "b", Path(td) / "x")
        ok = ok and rep["aggregate"]["pass"] == 1 and not bad
    return ("OK" if ok else "FAIL"), "에이전트 통로(대본)·agent-bench 반출 검사", \
        f"끝 {res.end}, 도구 {len(res.steps)}회, 대조 {score}, bench 통과 {rep['aggregate']['pass']}/1, 반출 위반 {len(bad)}"


def run(config: str | None = None, e2e: bool = True, report: str | None = None,
        echo: Callable[[str], None] = print) -> int:
    checks: List[Check] = [("OK", "eqtwin", __version__), _python()]
    checks += _packages()
    if any(c[0] == "FAIL" for c in checks):
        e2e = False
    try:
        cfg = load_config(config)
        checks.append(("OK", "설정", config or "config/default.yaml" + (" + config/inhouse.yaml"
                                                                       if (ROOT / "config" / "inhouse.yaml").exists() else "")))
    except Exception as e:  # noqa: BLE001
        checks.append(("FAIL", "설정", f"{type(e).__name__}: {e}"))
        cfg = None
    checks.append(_manifest())
    if cfg is not None:
        for fn in (_sites, ):
            try:
                checks += fn()
            except Exception as e:  # noqa: BLE001
                checks.append(("FAIL", "판단 자리", f"{type(e).__name__}: {e}"))
        checks.append(_ui())
        checks.append(_dwg(cfg))
        checks.append(_llm(cfg))
        if e2e:
            try:
                checks += _e2e(cfg)
            except Exception as e:  # noqa: BLE001
                checks.append(("FAIL", "mock 1건 end-to-end", f"{type(e).__name__}: {e}"))
            try:
                checks.append(_probe())
            except Exception as e:  # noqa: BLE001
                checks.append(("FAIL", "llm-probe 구조(mock)", f"{type(e).__name__}: {e}"))
            try:
                checks.append(_agent(cfg))
            except Exception as e:  # noqa: BLE001
                checks.append(("FAIL", "에이전트 통로(대본)", f"{type(e).__name__}: {e}"))
    for st, name, msg in checks:
        echo(f"[{st}] {name}: {msg}")
    nf = sum(1 for c in checks if c[0] == "FAIL")
    nw = sum(1 for c in checks if c[0] == "WARN")
    echo(f"selftest {'통과' if nf == 0 else '실패'} (FAIL {nf}, WARN {nw})")
    if report:
        Path(report).parent.mkdir(parents=True, exist_ok=True)
        Path(report).write_text(json.dumps([{"status": a, "item": b, "detail": c} for a, b, c in checks],
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if nf else 0
