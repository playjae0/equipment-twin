"""명령행 진입점. `python run.py <명령>`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from .config import ROOT, load_config


def cmd_sites(args) -> int:
    from .sites.registry import SiteRegistry
    reg = SiteRegistry.load()
    if args.action == "list":
        for s in reg.all():
            print(f"{s.id}\t{s.group}\t{s.name}\t{'>'.join(s.resolvers)}\t{s.stage}")
        print(f"합계 {len(reg)}")
    else:
        print(reg.get(args.site_id).model_dump_json(indent=2))
    return 0


def cmd_schema(args) -> int:
    from .ir.drawing_ir import DrawingIR
    from .sites.base import SiteCall
    from .sites.io_models import OUTPUT_MODELS
    from .spec.schema import EquipmentSpec
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    models = {"EquipmentSpec": EquipmentSpec, "DrawingIR": DrawingIR, "SiteCall": SiteCall, **OUTPUT_MODELS}
    for name, m in models.items():
        (out / f"{name}.schema.json").write_text(
            json.dumps(m.model_json_schema(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(models)}개 schema → {out}")
    return 0


def cmd_selftest(args) -> int:
    """설치 확인: 패키지·설정·판단 자리·프롬프트·작업대 파일·반입 묶음 무결성·DWG·LLM 설정·mock 1건 end-to-end."""
    from .selftest import run
    return run(args.config, e2e=not args.quick, report=args.report)


def cmd_dwg(args) -> int:
    """DWG → DXF 변환(설정 dwg.*). 폴더 또는 파일 1개."""
    from .io.dwg import convert_folder, explain, scan_input
    cfg = load_config(args.config)
    dcfg = dict(cfg.get("dwg") or {})
    if args.converter:
        dcfg["converter"] = args.converter
    scan = scan_input(Path(args.path))
    if scan["reason"]:
        print(f"[FAIL] {explain(scan)}")
        return 1
    if not scan["dwg"]:
        print(f"[OK] 변환할 DWG 없음: DXF {scan['dxf']}개는 변환 없이 그대로 씀 ({args.path})")
        return 0
    rep = convert_folder(Path(args.path), Path(args.out), dcfg)
    for it in rep.items:
        print(f"[{'OK' if it.code == 'DWG_OK' else 'FAIL'}] {it.src} → {it.dst} {it.code} {it.seconds} s")
        if it.code != "DWG_OK" and it.detail:
            print("    " + it.detail.strip().replace("\n", " ")[-300:])
    print(f"합계 {len(rep.items)}, 성공 {rep.ok}, {rep.codes()}")
    return 0 if rep.items and rep.ok == len(rep.items) else 1


def cmd_batch(args) -> int:
    """기준 폴더 아래 설비 폴더 전부 → 설비마다 pipeline 결과 + batch.json. 설비 1대 실패는 기록하고 계속."""
    from datetime import datetime

    from .batch.run import BATCH_FILE, run_batch
    from .pipeline.session import RunOptions
    cfg = load_config(args.config)
    out = Path(args.out) if args.out else ROOT / cfg.get("run_dir", "runs") / "batch" / datetime.now().strftime(
        "%Y%m%d_%H%M%S")
    opts = RunOptions(llm=args.llm, diag=True if args.diag else None, max_iter=args.max_iter)
    only = [x for x in args.only.split(",") if x] if args.only else None
    root = Path(args.root)
    if not root.is_dir():
        from .io.dwg import explain, scan_input
        why = f"폴더가 아님: {root}" if root.exists() else explain(scan_input(root))
        print(f"[FAIL] {why} (batch는 설비 폴더들이 든 상위 폴더 또는 설비 폴더 1개를 받음)")
        return 1
    rep = run_batch(root, out, cfg, opts, fixture_auto=args.fixture == "auto", limit=args.limit,
                    only=only, resume=args.resume, prep_auto=args.prep == "auto")
    c = rep["counts"]
    print(f"설비 {c['equipment']}, 명세까지 완료 {c['completed']}, 코드 {c['by_code']}, {rep['seconds']} s → "
          f"{out / BATCH_FILE}")
    if c["equipment"] == 0:
        print(f"[FAIL] 설비 폴더 0개: {root} 아래에 하위 폴더가 없음 (설비 1대 = 도면이 바로 든 폴더 1개)")
        return 1
    nodraw = ("NO_DRAWINGS", "PATH_MISSING", "DRAWINGS_IN_SUBFOLDERS")
    if sum(c["by_code"].get(k, 0) for k in nodraw) == c["equipment"]:
        print("[FAIL] 모든 설비 폴더에 도면 없음 — 폴더 구조 확인 (각 설비 폴더 바로 아래에 .dwg·.dxf)")
        return 1
    if c["by_code"].get("NO_UNITS"):
        print(f"[WARN] 유닛 0개로 끝난 설비 {c['by_code']['NO_UNITS']}대 — 각 줄의 '막힌 단계' 확인. "
              f"사람 확인 큐를 작업대(python run.py ui)에서 답하면 이어서 진행")
    if args.export:
        return _export(out, Path(args.export))
    return 0


def _export(batch_dir: Path, out: Path) -> int:
    from .batch.export import EXPORT_JSON, EXPORT_MD, export_summary
    s, bad = export_summary(batch_dir, out)
    if bad:
        print(f"[FAIL] 반출 요약 검사 위반 {len(bad)}건 — 파일을 쓰지 않음")
        for b in bad[:20]:
            print("    " + b)
        return 1
    print(f"[OK] 반출 요약: 설비 {s['counts']['equipment']}, 자리 {len(s['sites'])}, 틀린 자리 {len(s['wrong_sites'])}, "
          f"검사 위반 0 → {out / EXPORT_JSON}, {out / EXPORT_MD}")
    return 0


def cmd_export_summary(args) -> int:
    """batch.json 또는 bench.json(agent-bench) → 반출용 요약(숫자·코드만). 검사 위반이 있으면 쓰지 않는다."""
    bd = Path(args.batch_dir)
    out = Path(args.out) if args.out else bd / "export"
    from .agent.bench import BENCH_FILE
    if (bd / BENCH_FILE).exists():
        return _export_bench(bd, out)
    if not (bd / "batch.json").exists():
        print(f"[FAIL] {bd}에 batch.json·bench.json이 없음 — batch 또는 agent-bench의 --out 폴더를 주세요")
        return 1
    return _export(bd, out)


def _export_bench(bench_dir: Path, out: Path) -> int:
    from .agent.bench import SUMMARY_JSON, SUMMARY_MD, export_bench
    s, bad = export_bench(bench_dir, out)
    if bad:
        print(f"[FAIL] 반출 요약 검사 위반 {len(bad)}건 — 파일을 쓰지 않음")
        for b in bad[:20]:
            print("    " + b)
        return 1
    a = s["aggregate"]
    print(f"[OK] 반출 요약(agent-bench): 설비 {a['equipment']}, 대조 통과 {a['pass']}, 검사 위반 0 → "
          f"{out / SUMMARY_JSON}, {out / SUMMARY_MD}")
    return 0


def cmd_agent_bench(args) -> int:
    """여러 설비 폴더에 LLM 에이전트를 사람 개입 없이 돌려 숫자를 모음 → bench.json(사내 보관) [+ --export 반출 요약]."""
    import logging
    from datetime import datetime
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from .agent.bench import BENCH_FILE, lines, run_bench
    from .llm import LLMError, RecordingClient, make_client
    cfg = load_config(args.config)
    ag = cfg.setdefault("agent", {})
    if args.max_steps:
        ag["max_steps"] = args.max_steps
    if args.max_minutes:
        ag["max_minutes"] = args.max_minutes
    kind = args.llm or cfg["llm"].get("client", "none")
    if kind in ("none", "", None):
        print("[FAIL] llm.client가 none. config/inhouse.yaml에 client: openai 를 적거나(사내) --llm script 로 통로만 확인(mock 모음)")
        return 1
    if kind in ("mock", "replay"):
        print(f"[FAIL] agent-bench는 --llm {kind}을 받지 않음(openai·rawhttp·script). 한 대 다시 보기는 python run.py agent --llm replay")
        return 1
    root = Path(args.root)
    if not root.is_dir():
        print(f"[FAIL] 폴더가 아님: {root} (설비 폴더들이 든 상위 폴더 또는 설비 폴더 1개)")
        return 1
    if kind == "script":
        from mock.agent_script import ScriptedAgent
        faults = [x for x in (args.faults or "").split(",") if x]

        def factory(src: Path, rec: Path):
            tp = src / "truth.json"
            if not tp.exists():
                raise LLMError(f"script는 truth.json이 있는 mock 모음에서만(python run.py mock agent-sets): {src.name}")
            return RecordingClient(ScriptedAgent(json.loads(tp.read_text(encoding="utf-8")), faults), rec)
    else:
        def factory(src: Path, rec: Path):
            return make_client(cfg, None, kind, rec)
    out = Path(args.out) if args.out else ROOT / cfg.get("run_dir", "runs") / "bench" / datetime.now().strftime("%Y%m%d_%H%M%S")
    only = [x for x in args.only.split(",") if x] if args.only else None

    def show(i, n, it):
        r = it.get("result") or {}
        print(f"  [{i}/{n}] {it['alias']} {' '.join(it['codes'])} 단계 {r.get('stage', '-')} 도구 {r.get('steps', '-')} "
              f"대조 {r.get('score', '-')} LLM {r.get('llm_calls', '-')}회 {it['seconds']} s", flush=True)
    rep = run_bench(root, out, cfg, factory, kind, instructions=list(args.instr or []), only=only, limit=args.limit,
                    on_item=show)
    if rep["aggregate"]["equipment"] == 0:
        print(f"[FAIL] 설비 폴더 0개: {root} 아래에 하위 폴더가 없음 (설비 1대 = 도면이 바로 든 폴더 1개)")
        return 1
    for ln in lines(rep):
        print(ln)
    print(f"결과: {out / BENCH_FILE} (사내 보관: 폴더 경로 포함, 반출 금지). 설비별 과정: {out}/E001/agent/ …")
    print(f"반출: python run.py export-summary {out} → bench_summary.json·.md(숫자·코드만)")
    if args.export:
        return _export_bench(out, Path(args.export))
    return 0


def _mock_seta(args) -> int:
    """세트 A(문서 08 10.1) 생성·G1 채점. G1 = 정답 계획 통과 전부, 부피 IoU ≥ 0.98, 틀린 계획 통과 0."""
    from mock.build import parse_seeds
    from mock.set_a import KINDS, gen_set
    out = Path(args.out)
    if args.action == "gen-seta":
        dirs = gen_set(out, seeds=parse_seeds(args.seeds))
        print(f"[OK] 세트 A {len(dirs)}장 ({len(KINDS)}종) → {out}")
        return 0
    from mock.eval_flow import eval_set
    r = eval_set(out, limit=args.limit)
    print(f"정답 계획 통과 {r['oracle_pass']}/{r['n']}, IoU≥0.98 {r['oracle_iou_ok']}/{r['n']} "
          f"(최소 {r['oracle_iou_min']}, 중앙 {r['oracle_iou_median']}), "
          f"틀린 계획 {r['wrong_n']}개 중 통과 {len(r['wrong_pass'])} (같은 형상 대안 {r['equivalent_plans']}개 제외)")
    for k, b in sorted(r["by_kind"].items()):
        print(f"  {k}: {b['pass']}/{b['n']} IoU 최소 {b['iou_min']}")
    if r["false_reject"]:
        print("  정답인데 검증 탈락:", ", ".join(r["false_reject"]))
    if r["wrong_pass"]:
        print("  틀린 계획 통과:", ", ".join(map(str, r["wrong_pass"])))
    print("G1", "통과" if r["G1"] else "미달")
    if args.report:
        Path(args.report).write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0 if r["G1"] else 1


def _flow_client(args, cfg):
    """--llm 값 → (클라이언트, 이름). none이면 (None, 'none'). exchange:폴더 = 파일로 주고받기."""
    from .llm import make_client
    kind = args.llm or cfg["llm"].get("client", "none")
    if kind.startswith("exchange:"):
        cfg["llm"].setdefault("exchange", {})["dir"] = kind.split(":", 1)[1]
        kind = "exchange"
    if kind in ("none", "", None):
        return None, "none"
    return make_client(cfg, None, kind), kind


def _print_calls(rep: dict) -> None:
    """호출별·합계 토큰과 시간(문서 08 9장)."""
    llm = rep.get("llm") or {}
    t = llm.get("total") or {}
    if not t.get("calls"):
        return
    for st, s in (llm.get("by_stage") or {}).items():
        print(f"  LLM {st}: {s['calls']}회, 입력 {s['in_tokens']} · 출력 {s['out_tokens']} 토큰({s['tokens']}), "
              f"그림 {s['images']}, {s['seconds']} s")
    print(f"  LLM 합계: {t['calls']}회, 입력 {t['in_tokens']} · 출력 {t['out_tokens']} 토큰({t['tokens']}), {t['seconds']} s")


def _flow_max_calls(args, cfg) -> int:
    return int(args.max_calls or (cfg.get("flow") or {}).get("max_calls") or 4)


def cmd_flow(args) -> int:
    """도구형 워크플로우 한 장 실행(문서 08). 계획 파일이 없으면 LLM(S1 영역 라벨·S2 계획·S6 수정)."""
    from .flow.run import run_flow
    from .llm import LLMError
    cfg = load_config(args.config)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8")) if args.plan else None
    try:
        client, kind = _flow_client(args, cfg)
    except LLMError as e:
        print(f"[FAIL] LLM 설정: {e}")
        return 1
    plan_fn = None
    if plan is None and client is None:
        from .flow.llm_plan import rule_plan_fn
        plan_fn = rule_plan_fn
        print("LLM none: S2 계획은 규칙 후보 1위(기준선). LLM 실행은 --llm openai·rawhttp·exchange:폴더")
    rep = run_flow(Path(args.dxf), Path(args.out), plan=plan, plan_fn=plan_fn, client=client, regions=args.regions,
                   confirm=args.regions_confirm, instructions=" ".join(args.instr or []),
                   max_calls=_flow_max_calls(args, cfg), on_call=print if client is not None else None,
                   look=cfg.get("flow") or {})
    for st in rep["stages"]:
        extra = st.get("error") or st.get("summary") or st.get("how") or ""
        print(f"{st['stage']} {'OK' if st['ok'] else 'FAIL'} {st['sec']}s {extra}")
    _print_calls(rep)
    for n in rep.get("notes", []):
        print("  참고:", n)
    status = rep.get("status")
    msg = {"pass": "통과", "fail": "검증 미통과", "pending": "답 대기 — " + str(rep.get("pending")),
           "needs_region_check": f"영역 확인 필요 — {args.out}/regions.json 확인·수정 후 --regions 로 다시 실행"}
    print("결과:", msg.get(status, rep.get("error", "실패")), "→", args.out)
    return 0 if rep.get("pass") or status in ("pending", "needs_region_check") else 1


def cmd_flow_bench(args) -> int:
    """폴더의 DXF 전부에 워크플로우를 무개입으로(영역 자동) 돌려 숫자 모음 → flow_bench.json [+ --export 반출 요약]."""
    import logging
    from datetime import datetime
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from .flow.bench import BENCH_FILE, export_summary, lines, run_flow_bench
    from .llm import LLMError, make_client
    cfg = load_config(args.config)
    try:
        client, kind = _flow_client(args, cfg)
    except LLMError as e:
        print(f"[FAIL] LLM 설정: {e}")
        return 1
    if client is None:
        print("LLM none: 규칙 기준선(S2 = 규칙 후보 1위). LLM 시험은 --llm openai|rawhttp|exchange:폴더")
    root = Path(args.root)
    if not root.exists():
        print(f"[FAIL] 없음: {root}")
        return 1
    out = Path(args.out) if args.out else ROOT / cfg.get("run_dir", "runs") / "flow" / datetime.now().strftime("%Y%m%d_%H%M%S")

    def factory(sd: Path):
        return client if kind != "exchange" else make_client(cfg, None, "exchange")

    def show(i, n, it):
        l = it["llm"] or {}
        print(f"  [{i}/{n}] {it['alias']} {it['status']} {it['kind'] or '-'} 계획 {it['how'] or '-'} 수정 {it['fixes']} "
              f"LLM {l.get('calls', 0)}회 {l.get('in_tokens', 0)}+{l.get('out_tokens', 0)} 토큰 {it['seconds']} s", flush=True)
    rep = run_flow_bench(root, out, factory, kind, limit=args.limit, max_calls=_flow_max_calls(args, cfg),
                         instructions=" ".join(args.instr or []), on_item=show,
                         on_call=(lambda ln: print(ln, flush=True)) if client is not None else None,
                         look=cfg.get("flow") or {})
    if not rep["items"]:
        print(f"[FAIL] DXF 0개: {root}")
        return 1
    for ln in lines(rep):
        print(ln)
    print(f"결과: {out / BENCH_FILE} (사내 보관). 장별 과정: {out}/S001/ (regions.json·plan.json·llm/·model.glb)")
    if args.export:
        exp = out / "export" if args.export == "__out__" else Path(args.export)
        for p in export_summary(rep, exp):
            print("반출:", p)
    return 0


def cmd_inhouse(args) -> int:
    """사내 실행 한 번: 판 확인 → llm-probe → 권장 설정 → flow-bench → 반출 묶음(export/ 폴더 하나)."""
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from mock.probe_sheets import make_flow_sheets, make_sheets
    from .inhouse import run_inhouse
    cfg = load_config(args.config)
    kind = args.llm or cfg["llm"].get("client", "none")
    if args.mock_error_rate is not None:
        cfg["llm"].setdefault("mock", {})["error_rate"] = args.mock_error_rate
    code, _ = run_inhouse(Path(args.root), cfg, kind, Path(args.out) if args.out else None, probe=args.probe,
                          limit=args.limit, log=lambda s: print(s, flush=True), sheets_fn=make_sheets,
                          flow_fn=make_flow_sheets)
    return code


def cmd_mock(args) -> int:
    """mock 도면 묶음 생성·검사. 결과 한 줄 = 묶음 1개."""
    from mock.build import (DIFFICULTIES, GENERATORS, check_bundle, parse_seeds,
                            regen_matches_disk, write_bundle)
    out = Path(args.out)
    kinds = list(GENERATORS) if args.kind == "all" else [args.kind]
    diffs = list(DIFFICULTIES) if args.difficulty == "all" else [args.difficulty]
    if args.action in ("gen-d3", "eval-shape"):
        return _mock_d3(args)
    if args.action in ("gen-seta", "eval-flow"):
        return _mock_seta(args)
    if args.action == "agent-sets":
        from mock.agent_script import make_sets
        sets = make_sets(out, quick=args.quick)
        for name, s in sets.items():
            (Path(s["dir"]) / "truth.json").write_text(json.dumps(s["truth"], ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
            print(f"[OK] {name} ({s['kind']}) → {s['dir']}")
        return 0
    if args.action == "eval-parse":
        from mock.eval_parse import eval_bundle
        dirs = sorted(p for p in out.iterdir() if (p / "manifest.json").exists())
        total: dict = {}
        for d in dirs:
            r = eval_bundle(d)
            print(d.name, " ".join(f"{k}={a}/{b}" for k, (a, b) in r.items()))
            for k, (a, b) in r.items():
                t = total.setdefault(k, [0, 0])
                t[0] += a
                t[1] += b
        print("합계", " ".join(f"{k}={a}/{b}({100 * a / max(b, 1):.1f}%)" for k, (a, b) in total.items()))
        return 0 if dirs and all(a == b for a, b in total.values()) else 1
    if args.action == "eval-verify":
        import logging
        from mock.eval_verify import eval_all
        from mock.inject import ERROR_TYPES
        logging.getLogger("ezdxf").setLevel(logging.ERROR)
        kinds_inj = ERROR_TYPES if args.inject == "all" else ([] if args.inject == "none" else [args.inject])
        rep = eval_all(out, kinds_inj)
        t, j = rep["truth"], rep["joints"]
        print(f"정답 명세: 묶음 {rep['bundles']}, 도면 {t['sheets_ok']}/{t['sheets']} 통과, 뷰 {t['views']}, "
              f"뷰 IoU 최소 {t['min_view_iou']:.6f}, 유닛 IoU 최소 {t['min_unit_iou']:.6f}, "
              f"오검출 {len(t['false_flags'])}")
        print(f"관절 동반 이동: {j['ok']}/{j['checked']}")
        for k, e in rep["inject"].items():
            print(f"오류 주입 {k}: 검출 {e['detected']}/{e['n']}, 위치 특정 {e['localized']}/{e['n']}")
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"보고 → {args.report}")
        ok = (rep["bundles"] > 0 and t["sheets_ok"] == t["sheets"] and t["min_view_iou"] >= 0.95
              and j["ok"] == j["checked"] and all(e["detected"] == e["n"] for e in rep["inject"].values()))
        return 0 if ok else 1
    if args.action == "eval-sites":
        return _eval_sites(out, args)
    if args.action == "eval-llm":
        return _eval_llm(out, args)
    if args.action == "eval-diag":
        return _eval_diag(out, args)
    if args.action == "eval-ui":
        return _eval_ui(out, args)
    if args.action in ("gen-d2", "eval-prep"):
        return _mock_d2(args)
    if args.action == "eval-region":
        return _eval_region(out, args)
    if args.action == "gen":
        n = 0
        for k in kinds:
            for dfc in diffs:
                for seed in parse_seeds(args.seeds):
                    write_bundle(out, k, dfc, seed)
                    n += 1
        print(f"{n}개 묶음 → {out}")
        return 0
    dirs = sorted(p for p in out.iterdir() if (p / "manifest.json").exists())
    fails = 0
    for d in dirs:
        r = check_bundle(d)
        r["regen"] = regen_matches_disk(d)
        ok = r["ok"] and r["regen"]
        fails += 0 if ok else 1
        print(f"[{'OK' if ok else 'FAIL'}] {r['bundle']} audit={r['audit_errors']} "
              f"labels={r['labels']} entities={r['entities']} regen={r['regen']}")
        for e in r["errors"][:5]:
            print(f"    {e}")
    print(f"합계 {len(dirs)}, 통과 {len(dirs) - fails}")
    return 0 if dirs and not fails else 1


def _mock_d3(args) -> int:
    """D3 형상 시험 묶음(M3 × d0·d1 × seed 0~19) 생성(gen-d3)·형상 채점(eval-shape). 기본 폴더 mock/out_d3."""
    import logging
    from mock.eval_shape import D3_ROOT, ensure_d3, lines, run
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    root = Path(args.out) if args.out != str(ROOT / "mock" / "out") else D3_ROOT
    if args.action == "gen-d3":
        ds = ensure_d3(root)
        print(f"D3 {len(ds)}개 묶음 → {root}")
        return 0
    rep = run(root, do_e2e=not args.no_e2e, limit=args.limit)
    for ln in lines(rep):
        print(ln)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"보고 → {args.report}")
    met = rep["single"].get("met", {})
    for k, v in met.items():
        print(f"  [{'OK' if v else 'FAIL'}] single {k}")
    return 0


def _mock_d2(args) -> int:
    """D2 지저분한 묶음 생성(gen-d2)·도면 고르기 채점(eval-prep). 기본 폴더 mock/out_d2."""
    import logging
    from mock.build import parse_seeds
    from mock.messy import D2_ROOT, gen_all
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    root = Path(args.out) if args.out != str(ROOT / "mock" / "out") else D2_ROOT
    kinds = ["m1", "m2"] if args.kind == "all" else [args.kind]
    seeds = parse_seeds(args.seeds if args.seeds != "0-9" else "0-19")
    if args.action == "gen-d2":
        ds = gen_all(root, seeds, kinds)
        print(f"D2 {len(ds)}개 묶음 → {root}")
        return 0
    from mock.eval_prep import eval_all, lines, passed
    if not root.exists() or not any(root.iterdir()):
        gen_all(root, seeds, kinds)
    rep = eval_all(root, baseline=not args.no_baseline)
    for ln in lines(rep):
        print(ln)
    ok = passed(rep)
    for k, v in ok.items():
        print(f"  [{'OK' if v else 'FAIL'}] {k}")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"보고 → {args.report}")
    return 0 if all(ok.values()) else 1


def _eval_region(out: Path, args) -> int:
    """R12 상자 지정·제안 카드 채점: 정답 bbox를 사람이 그린 상자로 써서 답 → 명세 비교."""
    import logging
    from mock.eval_region import eval_all, lines, passed
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    rep = eval_all(out, load_config(args.config), limit=args.limit)
    for ln in lines(rep):
        print(ln)
    ok = passed(rep)
    for k, v in ok.items():
        print(f"  [{'OK' if v else 'FAIL'}] {k}")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"보고 → {args.report}")
    return 0 if all(ok.values()) else 1


def cmd_prep(args) -> int:
    """도면 폴더 조사 → survey.json(파일별 숫자·판정·이유) + prep.json(고른 도면·범위 제안).

    prep.json은 `pipeline --prep`과 작업대가 같은 형식으로 읽는다. 사람이 고친 뒤 다시 돌려도 된다.
    """
    import logging
    from .io.dwg import explain, prepare_drawings, scan_input
    from .pipeline.prep import PREP_FILE, save_prep
    from .pipeline.survey import survey, survey_lines, write_survey
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    src, out = Path(args.path), Path(args.out)
    cfg = load_config(args.config)
    scan = scan_input(src)
    if scan["reason"]:
        print(f"[FAIL] {explain(scan)}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    dxf_dir, conv = prepare_drawings(src, out, cfg.get("dwg") or {})
    try:
        resolver = _llm_resolver(cfg, args.llm, out, args.replay, None)
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] LLM 설정: {e}")
        return 1
    from .pipeline.session import load_json_file
    sv = survey(dxf_dir, cfg, llm=resolver, answers=load_json_file(args.answers, {}))
    write_survey(sv, out)
    save_prep(out / PREP_FILE, sv["prep"])
    for ln in survey_lines(sv):
        print(ln)
    print(f"[OK] survey.json·{PREP_FILE} → {out}  (다음: python run.py pipeline {src} --prep {out / PREP_FILE} --out …)")
    return 0 if sv["prep"]["sheets"] else 1


def _eval_sites(out: Path, args) -> int:
    """규칙 자리 채점: 자리 단독(앞 자리 정답 고정) + 전체 통로(LLM 자리만 정답 fixture)."""
    import logging
    from mock.eval_sites import TARGETS, run_all, run_e2e
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    single = run_all(out)
    print("자리 단독 채점 (앞 자리는 정답 고정, 규칙만):")
    print(f"  {'자리':<5}{'n':>5}{'정답률':>9}{'채택률':>9}{'목표':>7}")
    for r in single["table"]:
        print(f"  {r['site']:<5}{r['n']:>5}{r['accuracy']:>9.3f}{r['accepted']:>9.3f}{r['target']:>7.2f}")
    e2e = run_e2e(out)
    print(f"전체 통로: 묶음 {e2e['bundles']}, 명세 생성 {e2e['completed']}, 명세 검사 통과 {e2e['spec_valid']}, "
          f"자기 대조 {e2e['verify_ok_sheets']}/{e2e['verify_sheets']}, 위치 오차 최대 D0 {e2e['pos_err_max_d0']} mm "
          f"D1 {e2e['pos_err_max_d1']} mm, 누락 인스턴스 {e2e['pos_missing']}, {e2e['seconds']} s")
    met = sum(1 for r in single["table"] if r["met"])
    print(f"목표 달성 자리 {met}/{len(single['table'])}")
    rep = {"single": single, "e2e": e2e, "targets": TARGETS, "met": met}
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"보고 → {args.report}")
    ok = (met == len(single["table"]) and e2e["completed"] == e2e["bundles"] > 0
          and e2e["pos_err_max_d0"] is not None and e2e["pos_err_max_d0"] <= 5.0)
    return 0 if ok else 1


def _llm_resolver(cfg: dict, kind: Optional[str], out: Optional[Path], replay: Optional[str], lab: Optional[dict]):
    """설정 + 명령 인자 → llm resolver (없으면 None). 기록은 <out>/llm/calls.jsonl."""
    from .llm import build_resolver, make_client
    kind = kind or cfg["llm"].get("client", "none")
    oracle = None
    if kind == "mock" and lab is not None:
        table = {(s, sc): v for s, d in lab["sites"].items() for sc, v in d.items()}
        oracle = lambda s, sc: table.get((s, sc))  # noqa: E731
    rec = None
    if out is not None and kind not in ("none", "replay"):
        rec = out / cfg["llm"].get("log_dir", "llm") / "calls.jsonl"
        rec.parent.mkdir(parents=True, exist_ok=True)
        if rec.exists():
            rec.unlink()
    client = make_client(cfg, oracle, kind, record_path=rec, replay_path=Path(replay) if replay else None)
    return build_resolver(cfg, client)


def cmd_llm_probe(args) -> int:
    """사내 LLM 성능 점검: mock 도면 문제 → probe.json(숫자·코드만) + probe_recommend.yaml(agent 설정 권장값)."""
    import tempfile
    from . import __version__
    from .llm import LLMError, make_client
    from .llm.probe import ITEMS, build_cases, lines, oracle_for, run_probe
    cfg = load_config(args.config)
    kind = args.llm or cfg["llm"].get("client", "none")
    if args.replay:
        kind = "replay"
    if kind in ("none", "", None):
        print("[FAIL] llm.client가 none. config/inhouse.yaml에 client: openai 를 적거나 --llm mock 으로 구조만 확인")
        return 1
    items = [x.strip() for x in (args.items or ",".join(ITEMS)).split(",") if x.strip()]
    bad = [x for x in items if x not in ITEMS]
    if bad:
        print(f"[FAIL] 알 수 없는 항목 {bad} (가능: {', '.join(ITEMS)})")
        return 1
    out = Path(args.out)
    rec = None
    if kind != "replay":
        rec = out / "llm" / "calls.jsonl"
        rec.parent.mkdir(parents=True, exist_ok=True)
        if rec.exists():
            rec.unlink()
    if args.mock_error_rate is not None:
        cfg["llm"].setdefault("mock", {})["error_rate"] = args.mock_error_rate
    with tempfile.TemporaryDirectory() as work:
        from mock.probe_sheets import make_flow_sheets, make_sheets
        cases = build_cases(Path(work), quick=args.quick, items=items, sheets_fn=make_sheets,
                            flow_fn=make_flow_sheets)
        try:
            client = make_client(cfg, oracle_for(cases), kind, record_path=rec,
                                 replay_path=Path(args.replay) if args.replay else None)
        except LLMError as e:
            print(f"[FAIL] {e}")
            return 1
        res = run_probe(client, cases, out, quick=args.quick, retries=args.retries, client_kind=kind,
                        version=__version__)
    for ln in lines(res):
        print(ln)
    print(f"결과: {out / 'probe.json'} (반출 가능: 숫자·코드만) · 권장 설정: {out / 'probe_recommend.yaml'}")
    if rec is not None:
        print(f"호출 기록: {rec} (사내 보관, 반출 금지: 프롬프트·그림 해시 포함. --replay 로 다시 채점)")
    return 0


def cmd_llm(args) -> int:
    """LLM 연결 확인(ping)·프롬프트 파일 확인(prompts)·프롬프트 보기(show)."""
    from .llm import LLMError, LLMRequest, Message, extract_json, make_client, parse_envelope
    from .llm.protocol import PROMPTS_DIR, RETRY_PROMPT, SYSTEM_PROMPT, load_prompt
    from .sites.registry import SiteRegistry
    cfg = load_config(args.config)
    if args.action == "prompts":
        reg = SiteRegistry.load()
        bad = 0
        for name in (SYSTEM_PROMPT, RETRY_PROMPT):
            ok = (PROMPTS_DIR / name).exists()
            bad += not ok
            print(f"[{'OK' if ok else 'FAIL'}] {name}")
        for sd in reg.all():
            if not sd.prompt:
                continue
            p = PROMPTS_DIR / sd.prompt
            ok = p.exists() and all(k in p.read_text(encoding="utf-8") for k in ("{{context}}", "{{schema}}"))
            bad += not ok
            print(f"[{'OK' if ok else 'FAIL'}] {sd.id} {sd.prompt}")
        return 1 if bad else 0
    if args.action == "show":
        from .llm import LLMResolver
        reg = SiteRegistry.load()
        sd = reg.get(args.site_id)
        if not sd.prompt:
            print(f"{sd.id}: 프롬프트 없음 (LLM을 쓰지 않는 자리)")
            return 1
        r = LLMResolver(None, reg)
        from .sites.base import SiteInput
        msgs = r.build(sd, SiteInput(site_id=sd.id, scope_id="(예시)", context={"(입력)": "실행 시 채워짐"}))
        for m in msgs:
            print(f"===== {m.role} =====\n{m.text}\n")
        return 0
    # ping
    try:
        client = make_client(cfg, kind=args.client)
    except LLMError as e:
        print(f"[FAIL] {e}")
        return 1
    if client is None:
        print("[FAIL] llm.client가 none (config/inhouse.yaml에 client: openai 등을 적는다)")
        return 1
    if args.client == "mock" or (args.client is None and cfg["llm"].get("client") == "mock"):
        client.oracle = lambda s, sc: {"pong": True}
    text = ('연결 확인입니다. 아래 형식 그대로 답하세요.\n```json\n{"output": {"pong": true}, "confidence": 1, '
            '"evidence": ["ping"]}\n```')
    msgs = [Message("system", load_prompt(SYSTEM_PROMPT).replace("{{threshold}}", "0.80")), Message("user", text)]
    if args.image:
        import io
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(2, 2))
        ax.add_patch(plt.Rectangle((0.2, 0.2), 0.6, 0.4, fill=False))
        ax.axis("off")
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        plt.close(fig)
        msgs[1] = Message("user", text + "\n(첨부 그림: 사각형 1개)", [buf.getvalue()])
    try:
        res = client.complete(LLMRequest(msgs, meta={"site_id": "PING", "scope_id": "ping", "attempt": 0}))
    except LLMError as e:
        print(f"[FAIL] 호출 실패: {e}")
        return 1
    obj, err = extract_json(res.text)
    out = parse_envelope(obj)[0] if err is None else None
    ok = isinstance(out, dict) and out.get("pong") is True
    print(f"[{'OK' if ok else 'FAIL'}] {getattr(client, 'name', '?')} model={res.model or '-'} "
          f"{res.seconds:.2f} s, JSON 약속 {'준수' if ok else '미준수'}, 그림 {'포함' if args.image else '없음'}")
    if not ok:
        print("    응답 앞부분: " + res.text[:300].replace("\n", " "))
    return 0 if ok else 1


def _eval_llm(out: Path, args) -> int:
    """R6 LLM 통로 측정: A 왕복(오류 0), B 오류 주입, C 기록·replay 일치."""
    import logging
    from mock import eval_llm as E
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    rep = E.run(out, args.error_rate, args.seed)
    a, b, c = rep["A_roundtrip"], rep["B_error_injection"], rep["C_record_replay"]
    print(f"A 왕복(오류 0): 자리 {a['sites']}, 전부 성공 {'예' if a['all_ok'] else '아니오'}, {a['seconds']} s")
    for site, r in sorted(a["by_site"].items()):
        print(f"    {site} n={r['n']} 형식 통과 {r['ok']} 채택 {r['accepted']} 정답 {r['correct']}")
    print(f"B 오류 {rep['error_rate']:.0%}: 호출 {b['n']}, 정답 채택 {b['totals'].get('accepted_correct', 0)}, "
          f"사람 확인 {b['totals'].get('to_human', 0)}, 틀린 값 채택 {b['totals'].get('accepted_wrong', 0)}")
    print(f"    첫 응답 오류 {b['first_response_error']} (형식·계약 {b['format_or_schema_first']} → 재요청 회복 "
          f"{b['recovered_by_retry']}), 틀린 값 최종 {b['wrong_value_final']} → 사람 큐 {b['wrong_value_to_human']}, "
          f"채택 {b['wrong_value_accepted']}; 오류가 사람 큐로 간 비율 {b['error_to_human_rate']}")
    for k, v in b["by_first_kind"].items():
        print(f"    첫 응답 {k}: {v}")
    print(f"C 기록·replay: 묶음 {c['bundles']}, 일치 {c['identical']}, replay 누락 {c['replay_misses']}, "
          f"요청 {c['llm_requests']}, 명세 생성 {c['completed']}, S08·S20 정답률 {c['llm_site_accuracy']}, {c['seconds']} s")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        slim = dict(rep, C_record_replay={k: v for k, v in c.items()})
        Path(args.report).write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"보고 → {args.report}")
    ok = a["all_ok"] and c["bundles"] > 0 and c["identical"] == c["bundles"] and c["replay_misses"] == 0
    return 0 if ok else 1


def _eval_ui(out: Path, args) -> int:
    """R8 작업대 점검: 화면 결과 = CLI 결과, 사람 큐 반영, 화면 조작 시험, 캡처."""
    import logging
    from mock import eval_ui as E
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    cfg = load_config(args.config)
    bundles = [b for b in args.bundles.split(",") if b] if args.bundles else None
    cap = Path(args.captures) if args.captures else None
    rep = E.run(cfg, out, bundles, capture_dir=cap, smoke=not args.no_smoke)
    t = rep["total"]
    print(f"묶음 {t['bundles']}: 화면=CLI 일치 {t['identical']}/{t['bundles']}, 파일별 불일치 {t['file_mismatch']}")
    print(f"사람 큐 {t['queue_before']} → {t['queue_after']} (정답으로 답 {t['answered']}, 거절 {t['rejected']}, "
          f"반영 실패 {t['reflect_bad']}, 답했는데 남음 {t['still_queued']})")
    print(f"명세 편집 {t['edit_ok']}/{t['bundles']}, 관절 자세 화면=CLI {t['pose_ok']}/{t['pose_checked']} "
          f"(최대 차 {t['pose_max_abs_diff']:.2e}), {t['seconds']}초")
    sm = rep["smoke"]
    if "skipped" in sm:
        print(f"화면 조작 시험: 건너뜀 ({sm['skipped']})")
    for k, c in rep["checklist"].items():
        print(f"  {k} [{'OK' if c['ok'] else ('-' if c['ok'] is None else 'FAIL')}] {c['item']}")
    for k, v in rep["criteria"].items():
        print(f"  [{'OK' if v else 'FAIL'}] {k}")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
        print(f"보고 → {args.report}")
    return 0 if all(rep["criteria"].values()) else 1


def _eval_diag(out: Path, args) -> int:
    """R7 진단 루프 측정: 오류 7종 × M1·M2 × seed 5, 구성별(규칙·oracle·오류 주입 mock)."""
    import logging
    from mock import eval_diag as E
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    cfgs = [c for c in args.configs.split(",") if c] if args.configs else list(E.CONFIGS)
    bundles = [b for b in args.bundles.split(",") if b] if args.bundles else E.DEFAULT_BUNDLES
    rep = E.run(out, cfgs, bundles, seed=args.seed)
    print(f"묶음 {len(bundles)} × 오류 {len(rep['types'])}종, 반복 상한 {rep['max_iter']}")
    print(f"  {'구성':<12}{'n':>4}{'종료':>5}{'통과':>5}{'회복률':>8}{'정답일치':>8}{'이관':>5}{'시도':>5}{'채택':>5}"
          f"{'악화':>5}{'되돌림':>7}{'평균반복':>8}{'초':>7}")
    for c, s in rep["summary"].items():
        print(f"  {c:<12}{s['n']:>4}{s['terminated']:>5}{s['pass']:>5}{s['recovery_rate']:>8.3f}{s['truth_match']:>8}"
              f"{s['handoff']:>5}{s['attempts']:>5}{s['accepted']:>5}{s['worse_patches']:>5}{s['worse_rolled_back']:>7}"
              f"{s['mean_iterations']:>8}{s['seconds']:>7}")
    for k, v in rep["criteria"].items():
        print(f"  [{'OK' if v else 'FAIL'}] {k}")
    if args.paths:
        pr = E.subject_paths(out, bundles if args.bundles else None, seed=args.seed)
        rep["paths"] = pr
        print(f"주체별 전체 통로 (묶음 {len(pr['bundles'])})")
        print(f"  {'주체':<8}{'n':>4}{'완료':>5}{'명세':>5}{'유닛':>6}{'채택':>7}{'사람큐':>7}{'예외':>5}")
        for m, e in pr["modes"].items():
            print(f"  {m:<8}{e['n']:>4}{e['finished']:>5}{e['spec']:>5}{e['units']:>6}{e['accepted']:>7}"
                  f"{e['human_queue']:>7}{len(e['exceptions']):>5}")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
        print(f"보고 → {args.report}")
    return 0 if rep["ok"] else 1


def cmd_pipeline(args) -> int:
    """도면 묶음(DXF 폴더) → 판단 자리 → 설비 명세 JSON + glb + 호출 기록 + 사람 확인 큐 + 보고.

    --answers(사람 답)·--edits(사람 명세 수정)는 작업대 화면이 저장한 파일과 같은 형식이다.
    """
    from .pipeline.session import RunOptions, load_json_file, run_bundle, write_outputs
    src = Path(args.path)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = load_config(args.config)
    opts = RunOptions(llm=args.llm, replay=args.replay, fixture=args.fixture, fixture_sites=args.fixture_sites,
                      diag=True if args.diag else None, max_iter=args.max_iter, prep=args.prep)
    try:
        ses = run_bundle(src, cfg, opts, answers=load_json_file(args.answers, {}),
                         edits=load_json_file(args.edits, []), out=out)
    except FileNotFoundError as e:
        print(f"[FAIL] {e}")
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] LLM 설정: {e}")
        return 1
    res = ses.result
    summ = write_outputs(ses, out)
    print(f"[{'OK' if summ['error'] is None else 'FAIL'}] {summ['equipment']} 도면 {len(summ['sheets'])}, "
          f"유닛 {summ['units']}, 자리 호출 {summ['site_calls']} (채택 {summ['accepted']}, 임시값 {summ['provisional']}), "
          f"사람 확인 {summ['human_queue']}, 자기 대조 {summ['verify_ok']}/{summ['verify_sheets']} → {out}")
    if ses.answers or ses.edits:
        print(f"    사람 답 {len(ses.answers)}건, 사람 명세 수정 {len(ses.edits)}건"
              + (f" (적용 실패: {res.edit_error})" if res.edit_error else ""))
    if summ.get("prep"):
        pr = summ["prep"]
        print(f"    prep: 고른 도면 {pr['sheets']}장(범위 지정 {pr['cropped']}), 묶음 {pr['group'] or '-'}")
    if summ.get("diag"):
        d = summ["diag"]
        print(f"    진단 루프: {d['status']} ({d['reason']}), 반복 {d['iterations']}, 결함 {d['initial_defect']} → "
              f"{d['final_defect']}, 채택 {d['accepted']}, 되돌림 {d['rolled_back']}")
    if summ["error"]:
        print(f"    {summ['error']}")
    return 0 if summ["error"] is None and res.spec is not None else 1


def cmd_agent(args) -> int:
    """LLM 주도 에이전트: 도면 폴더 → LLM이 도구를 불러 명세·3D·대조 → agent/(trace·result·report) + spec.json + model.glb.

    모든 LLM 호출은 out/llm/calls.jsonl에 기록되고 --llm replay --replay <그 파일>로 같은 단계를 다시 만든다.
    --llm script는 mock 정답을 아는 대본 작업자(통로 확인용, 품질 근거 아님): 폴더에 truth.json이 있어야 한다.
    """
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from .agent import rules_runner, run_agent
    from .io.dwg import explain, prepare_drawings, scan_input
    from .llm import LLMError, RecordingClient, make_client
    cfg = load_config(args.config)
    if args.max_steps:
        cfg.setdefault("agent", {})["max_steps"] = args.max_steps
    src, out = Path(args.path), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    scan = scan_input(src)
    if scan["reason"]:
        print(f"[FAIL] {explain(scan)}")
        return 1
    dxf_dir, conv = prepare_drawings(src, out, cfg.get("dwg") or {})
    from .pipeline.session import dxf_files
    files = dxf_files(dxf_dir)
    if not files:
        codes = conv.codes() if conv is not None else {}
        print(f"[FAIL] DXF 없음 {codes or ''}: {src} — DWG면 dwg.converter 설정 확인(python run.py selftest)")
        return 1
    kind = args.llm or cfg["llm"].get("client", "none")
    rec = out / "llm" / "calls.jsonl"
    if kind != "replay":
        rec.parent.mkdir(parents=True, exist_ok=True)
        if rec.exists():
            rec.unlink()
    try:
        if kind == "script":
            from mock.agent_script import ScriptedAgent
            tp = src / "truth.json"
            if not tp.exists():
                print(f"[FAIL] --llm script는 mock 모음 폴더(truth.json)에서만: {src} — python run.py mock agent-sets 로 생성")
                return 1
            faults = [x for x in (args.faults or "").split(",") if x]
            client = RecordingClient(ScriptedAgent(json.loads(tp.read_text(encoding="utf-8")), faults), rec)
        else:
            client = make_client(cfg, None, kind, rec if kind != "replay" else None,
                                 Path(args.replay) if args.replay else None)
    except LLMError as e:
        print(f"[FAIL] LLM 설정: {e}")
        return 1
    instr = list(args.instr or [])
    res = run_agent(files, cfg, client, out, instructions=instr, eq_id=args.eq or src.name,
                    rules=rules_runner(files), run_id=args.run_id)
    s = res.summary()
    print(f"[{'OK' if res.end == 'done' else 'END'}] {res.end} 단계 {res.stage}({s.get('stage_name', '')}) "
          f"도구 {len(res.steps)}회, LLM {res.llm_calls}회 {res.llm_chars}자 {res.llm_seconds:.0f}s, "
          f"형식 오류 {res.format_errors}, 도구 오류 {res.tool_errors}, 대조 {s['score'] if s['score'] is not None else '-'} → {out}")
    print("    " + (res.report.splitlines() or [""])[0][:200])
    if kind != "replay":
        print(f"    기록 {rec} (다시 보기: python run.py agent {src} --out <새 폴더> --llm replay --replay {rec})")
    return 0 if res.end == "done" else 2


def _script_factory(faults: Optional[str] = None):
    """작업대용 대본 작업자(밖 시험·시연 전용). 도면 폴더(또는 올린 폴더)의 truth.json이 정답."""
    from mock.agent_script import ScriptedAgent

    from .llm import RecordingClient
    from .ui.workbench import WorkbenchError

    def make(src: Path, kind, rec: Path):
        tp = Path(src) / "truth.json"
        if not tp.exists():
            raise WorkbenchError(f"script는 truth.json이 있는 mock 모음에서만: {src} (python run.py mock agent-sets)")
        fl = [x for x in (faults or "").split(",") if x]
        return RecordingClient(ScriptedAgent(json.loads(tp.read_text(encoding="utf-8")), fl), rec)
    return make


def cmd_ui(args) -> int:
    """작업대 화면(localhost). 도면 | 명세 | 3D, 사람 확인 큐, 명세 수정. 결과는 --work 폴더에 CLI와 같은 파일로."""
    from .pipeline.session import RunOptions
    from .ui.app import serve
    cfg = load_config(args.config)
    ucfg = cfg.get("ui", {}) or {}
    work = Path(args.work or ucfg.get("work_dir") or (ROOT / cfg.get("run_dir", "runs") / "ui"))
    start = Path(args.path) if args.path else None
    fx = args.fixture
    if fx == "auto" and start is not None:
        fx = str(start / "labels.json") if (start / "labels.json").exists() else None
    factory = None
    if args.llm == "script":
        factory = _script_factory(args.faults)
    if args.mode:
        cfg.setdefault("agent", {})["mode"] = args.mode
    opts = RunOptions(llm=None if args.llm == "script" else args.llm, fixture=fx, diag=True if args.diag else None)
    serve(cfg, work, args.host or ucfg.get("host", "127.0.0.1"), int(args.port or ucfg.get("port", 8000)),
          start, opts, open_browser=not args.no_browser, agent_factory=factory)
    return 0


def cmd_parse(args) -> int:
    """DXF 파일(또는 폴더) → DrawingIR JSON, 선택적으로 PNG."""
    from .io.dxf_parser import parse_dxf
    import logging

    from .io.render import render_ir
    logging.getLogger("ezdxf").setLevel(logging.ERROR)  # 손상 파일 복구 안내는 warnings 수로만 표시
    src = Path(args.path)
    files = sorted(p for p in src.rglob("*") if p.suffix.lower() == ".dxf") if src.is_dir() else [src]
    out = Path(args.out) if args.out else None
    fails = 0
    for f in files:
        try:
            r = parse_dxf(f)
        except Exception as ex:  # noqa: BLE001
            fails += 1
            print(f"[FAIL] {f.name}: {type(ex).__name__} {ex}")
            continue
        ir = r.ir
        print(f"[OK] {f.name} entities={len(ir.entities)} dims={len(ir.dimensions)} texts={len(ir.texts)} "
              f"tables={len(ir.tables)} leaders={len(ir.leaders)} inserts={len(ir.blocks)} warnings={len(r.warnings)}")
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{f.stem}.ir.json").write_text(ir.model_dump_json(indent=1), encoding="utf-8")
            if args.png:
                render_ir(ir, out / f"{f.stem}.png")
    print(f"합계 {len(files)}, 실패 {fails}")
    return 0 if files and not fails else 1


def cmd_build(args) -> int:
    """설비 명세 JSON → glb(노드 계층·관절) + 관절 표 JSON (+ PNG 미리보기)."""
    from .geom.build import Assembly
    from .spec.schema import EquipmentSpec
    spec = EquipmentSpec.model_validate_json(Path(args.spec).read_text(encoding="utf-8"))
    asm = Assembly(spec, args.root)
    for j in args.joint or []:
        uid, q = j.split("=")
        asm.set_joint(uid, float(q))
    out = Path(args.out)
    asm.export_glb(out)
    lo, hi = asm.bounds()
    print(f"[OK] {spec.equipment.id} 인스턴스 {len(asm.order)}, 관절 {len(asm.joint_table()['joints'])}, "
          f"크기 {hi[0] - lo[0]:.0f} x {hi[1] - lo[1]:.0f} x {hi[2] - lo[2]:.0f} mm → {out}")
    if args.png:
        from .geom.preview import render_assembly
        render_assembly(asm, out.with_suffix(".png"), title=spec.equipment.id)
    return 0


def _safe_console() -> None:
    """콘솔 인코딩(cp949, cp1252 등)으로 표현할 수 없는 글자가 있어도 출력이 멈추지 않게 한다."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def main(argv=None) -> int:
    _safe_console()
    p = argparse.ArgumentParser(prog="run.py", description=f"eqtwin {__version__}")
    p.add_argument("--config", help="덮어쓸 설정 파일 (예: config/inhouse.yaml)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sites", help="판단 자리 목록·정의")
    s.add_argument("action", choices=["list", "show"])
    s.add_argument("site_id", nargs="?")
    s.set_defaults(fn=cmd_sites)
    sc = sub.add_parser("schema", help="JSON schema 파일 출력")
    sc.add_argument("--out", default=str(ROOT / "docs" / "schema"))
    sc.set_defaults(fn=cmd_schema)
    st = sub.add_parser("selftest", help="설치 확인 (mock 1건 end-to-end 포함)")
    st.add_argument("--quick", action="store_true", help="mock end-to-end 생략")
    st.add_argument("--report", help="결과 JSON 경로")
    st.set_defaults(fn=cmd_selftest)
    dw = sub.add_parser("dwg", help="DWG → DXF 변환 (설정 dwg.converter)")
    dw.add_argument("path", help="DWG 파일 또는 폴더")
    dw.add_argument("--out", required=True, help="DXF 출력 폴더")
    dw.add_argument("--converter", choices=["accoreconsole", "oda", "command", "none"], help="기본: 설정 dwg.converter")
    dw.set_defaults(fn=cmd_dwg)
    bt = sub.add_parser("batch", help="여러 설비 폴더 일괄 실행 → batch.json (설비 1대 실패는 기록하고 계속)")
    bt.add_argument("root", help="설비 폴더들이 든 기준 폴더 (설비 1대 = DXF·DWG 폴더 1개)")
    bt.add_argument("--out", help="출력 폴더 (기본 <run_dir>/batch/<날짜_시각>)")
    bt.add_argument("--llm", choices=["none", "mock", "openai", "rawhttp"], help="기본: 설정 llm.client")
    bt.add_argument("--fixture", choices=["auto"], help="auto: 폴더의 labels.json을 정답 fixture로 (mock 전용)")
    bt.add_argument("--diag", action="store_true", help="자기 대조 불통 시 진단 루프")
    bt.add_argument("--max-iter", type=int, default=None)
    bt.add_argument("--limit", type=int, help="앞에서 N대만")
    bt.add_argument("--only", help="설비 폴더 이름 (쉼표)")
    bt.add_argument("--resume", action="store_true", help="이미 끝난 설비는 이전 결과를 다시 씀")
    bt.add_argument("--export", help="끝난 뒤 반출 요약을 이 폴더에")
    bt.add_argument("--prep", choices=["auto"], help="auto: 설비마다 도면 조사 → 제안대로 고른 도면·범위로 실행 "
                                                     "(폴더에 다른 설비 도면·메모가 섞였을 때)")
    bt.set_defaults(fn=cmd_batch)
    ex = sub.add_parser("export-summary", help="batch.json 또는 bench.json(agent-bench) → 반출용 요약(숫자·코드만, 도면 내용 없음)")
    ex.add_argument("batch_dir", help="batch 또는 agent-bench 출력 폴더 (batch.json·bench.json이 있는 곳)")
    ex.add_argument("--out", help="기본 <batch_dir>/export")
    ex.set_defaults(fn=cmd_export_summary)
    mk = sub.add_parser("mock", help="mock 도면 묶음 생성(gen)·검사(check)·파서 측정(eval-parse)·3D 대조 측정(eval-verify)"
                                     "·판단 자리 채점(eval-sites)·세트 A 생성(gen-seta)·G1 채점(eval-flow)")
    mk.add_argument("action", choices=["gen", "check", "eval-parse", "eval-verify", "eval-sites", "eval-llm",
                                           "eval-diag", "eval-ui", "gen-d2", "eval-prep", "eval-region", "gen-d3",
                                           "eval-shape", "agent-sets", "gen-seta", "eval-flow"])
    mk.add_argument("--quick", action="store_true", help="agent-sets: 단품·조립·배치 각 1개만")
    mk.add_argument("--no-e2e", action="store_true", help="eval-shape: 전체 통로 채점 생략(형상 자리 단독만)")
    mk.add_argument("--no-baseline", action="store_true", help="eval-prep: prep 없이 돌린 비교 생략")
    mk.add_argument("--limit", type=int, default=0, help="eval-region: 앞에서 N개 묶음만 (0 = 전부)")
    mk.add_argument("--configs", help="eval-diag 구성 (쉼표: rule,rule_oracle,llm_oracle,rule_mock20,llm_mock20,llm_mock50)")
    mk.add_argument("--bundles", help="eval-diag 묶음 이름 (쉼표, 기본 m1·m2 d0 s000~004)")
    mk.add_argument("--captures", help="eval-ui 캡처 PNG 폴더")
    mk.add_argument("--no-smoke", action="store_true", help="eval-ui: node 화면 조작 시험 생략")
    mk.add_argument("--paths", action="store_true", help="eval-diag: 주체별(rule·llm·human) 전체 통로도 측정 (G2)")
    mk.add_argument("--error-rate", type=float, default=0.2, help="eval-llm MockClient 오류 비율")
    mk.add_argument("--seed", type=int, default=0, help="eval-llm MockClient 시드")
    mk.add_argument("--inject", default="all", help="eval-verify 오류 주입: all | none | 종류 1개")
    mk.add_argument("--report", help="eval-verify·eval-sites 보고 JSON 경로")
    mk.add_argument("--kind", default="all", choices=["all", "m1", "m2", "m3"])
    mk.add_argument("--difficulty", default="all", choices=["all", "d0", "d1"])
    mk.add_argument("--seeds", default="0-9")
    mk.add_argument("--out", default=str(ROOT / "mock" / "out"))
    mk.set_defaults(fn=cmd_mock)
    fl = sub.add_parser("flow", help="도구형 워크플로우(문서 08) 한 장: DXF → 영역(S1)·해석 계획(S2)·치수 결합·형상·검증·수정(S6)")
    fl.add_argument("--dxf", required=True, help="DXF 파일 1장")
    fl.add_argument("--plan", help="해석 계획 JSON(번호 C·L·D로 씀). 주면 S2 LLM 호출 없음")
    fl.add_argument("--llm", help="openai | rawhttp | exchange:폴더 | none (기본: 설정 llm.client)")
    fl.add_argument("--regions", help="확정한 regions.json(작업대 또는 앞 실행이 쓴 것). 주면 S1 호출 없음")
    fl.add_argument("--regions-confirm", default="human", choices=["human", "auto", "none"],
                    help="human = 영역 확인에서 멈춤(기본), auto = 규칙·LLM 라벨이 같으면 진행, none = 멈추지 않음")
    fl.add_argument("--instr", action="append", help="사람 지시(S2에 붙음)")
    fl.add_argument("--max-calls", type=int, default=None, help="한 장 LLM 호출 상한(기본 config flow.max_calls = 4)")
    fl.add_argument("--out", default="runs/flow/one", help="산출 폴더")
    fl.set_defaults(fn=cmd_flow)
    fb = sub.add_parser("flow-bench", help="폴더의 DXF 전부에 워크플로우를 무개입으로 → flow_bench.json(장별 상태·호출·토큰·시간)")
    fb.add_argument("root", help="DXF 폴더(하위 폴더 포함) 또는 파일 1개")
    fb.add_argument("--llm", help="openai | rawhttp | exchange:폴더 (기본: 설정 llm.client)")
    fb.add_argument("--out", default=None, help="결과 폴더(기본 runs/flow/<시각>)")
    fb.add_argument("--limit", type=int, default=None)
    fb.add_argument("--max-calls", type=int, default=None)
    fb.add_argument("--instr", action="append")
    fb.add_argument("--export", nargs="?", const="__out__", default=None, help="반출 요약 폴더(숫자만, 도면 이름 없음)")
    fb.set_defaults(fn=cmd_flow_bench)
    ih = sub.add_parser("inhouse", help="사내 실행 한 번: 판 확인 → llm-probe → 권장 설정 → flow-bench → 반출 묶음(export/)")
    ih.add_argument("root", help="DXF 폴더(하위 폴더 포함). DWG는 먼저 python run.py dwg")
    ih.add_argument("--llm", help="openai | rawhttp | exchange:폴더 | mock(구조 확인) (기본: 설정 llm.client)")
    ih.add_argument("--probe", default="quick", choices=["quick", "full", "skip"],
                    help="llm-probe 범위(quick 기본 약 40회 호출, full 약 160회, skip = 지금 설정 그대로)")
    ih.add_argument("--limit", type=int, default=None, help="bench에 돌릴 DXF 수 상한")
    ih.add_argument("--out", default=None, help="결과 폴더(기본 runs/inhouse/<시각>)")
    ih.add_argument("--mock-error-rate", type=float, default=None, help=argparse.SUPPRESS)
    ih.set_defaults(fn=cmd_inhouse)
    pl = sub.add_parser("pipeline", help="DXF 폴더(설비 1대) → 설비 명세·glb·호출 기록·사람 확인 큐")
    pl.add_argument("path", help="설비 1대의 DXF 폴더")
    pl.add_argument("--out", required=True, help="출력 폴더")
    pl.add_argument("--fixture", help="정답 레이블 JSON(mock labels.json). LLM 자리를 정답으로 채울 때만")
    pl.add_argument("--fixture-sites", default="S08,S20", help="fixture로 채울 자리 (쉼표, 빈 값이면 fixture 안 씀)")
    pl.add_argument("--llm", choices=["none", "mock", "openai", "rawhttp", "replay"],
                    help="LLM 클라이언트 (기본: 설정 llm.client). mock은 --fixture 정답을 oracle로 쓴다")
    pl.add_argument("--replay", help="--llm replay일 때 기록 파일 (llm/calls.jsonl)")
    pl.add_argument("--diag", action="store_true", help="자기 대조 불통 시 진단 루프(S22~S24) 실행 → diag.json")
    pl.add_argument("--max-iter", type=int, default=None, help="진단 루프 반복 상한 (기본 설정 diag.max_iter)")
    pl.add_argument("--answers", help="사람 답 JSON (작업대가 저장한 human_answers.json)")
    pl.add_argument("--edits", help="사람 명세 수정 패치 JSON (작업대가 저장한 edits.json)")
    pl.add_argument("--prep", help="도면 고르기·범위 JSON (prep 명령 또는 작업대가 저장한 prep.json)")
    pl.set_defaults(fn=cmd_pipeline)
    pp = sub.add_parser("prep", help="도면 폴더 조사: 파일별 처리 가능성·도번 묶음 → survey.json + prep.json(고를 도면·범위 제안)")
    pp.add_argument("path", help="도면 폴더 (DXF 또는 DWG; 다른 설비 도면이 섞여 있어도 됨)")
    pp.add_argument("--out", required=True, help="출력 폴더")
    pp.add_argument("--llm", choices=["none", "mock", "openai", "rawhttp", "replay"],
                    help="규칙이 확신 못 한 도면의 판정을 LLM에 물음 (기본: 설정 llm.client)")
    pp.add_argument("--replay", help="--llm replay일 때 기록 파일")
    pp.add_argument("--answers", help="사람 판정 JSON {\"S26|sheet:<도면>\": {\"verdict\": …}}")
    pp.set_defaults(fn=cmd_prep)
    lm = sub.add_parser("llm", help="LLM 연결 확인(ping)·프롬프트 파일 확인(prompts)·프롬프트 보기(show)")
    lm.add_argument("action", choices=["ping", "prompts", "show"])
    lm.add_argument("site_id", nargs="?", help="show: 자리 id")
    lm.add_argument("--client", choices=["mock", "openai", "rawhttp"], help="기본: 설정 llm.client")
    lm.add_argument("--image", action="store_true", help="ping에 작은 그림을 붙여 비전 입력도 확인")
    lm.set_defaults(fn=cmd_llm)
    lp = sub.add_parser("llm-probe", help="사내 LLM 성능 점검(JSON 준수·도면 종류·뷰 상자·치수 읽기·그림 장 수·입력 길이·응답 시간)"
                                         " → probe.json(숫자만) + probe_recommend.yaml")
    lp.add_argument("--llm", choices=["mock", "openai", "rawhttp"], help="기본: 설정 llm.client")
    lp.add_argument("--out", default="runs/probe", help="결과 폴더 (기본 runs/probe)")
    lp.add_argument("--quick", action="store_true", help="짧은 점검(약 20회 호출). 기본은 전체(약 70회)")
    lp.add_argument("--items", help="쉼표로 항목 선택: json,sheet_type,views,dims,images,context")
    lp.add_argument("--retries", type=int, default=2, help="형식 오류 시 재요청 횟수 (기본 2)")
    lp.add_argument("--replay", help="calls.jsonl 기록으로 다시 채점(LLM 호출 없음)")
    lp.add_argument("--mock-error-rate", type=float, help="mock: 오답·형식 오류 비율(재요청 경로 확인)")
    lp.set_defaults(fn=cmd_llm_probe)
    ag = sub.add_parser("agent", help="LLM 주도 에이전트: LLM이 도구(보기·뷰·유닛·형상·배치·3D·대조)를 불러 도면 폴더를 3D로"
                                      " → agent/ 기록·보고 + spec.json + model.glb")
    ag.add_argument("path", help="도면 폴더 (DXF 또는 DWG)")
    ag.add_argument("--out", required=True, help="출력 폴더")
    ag.add_argument("--llm", choices=["openai", "rawhttp", "replay", "script"],
                    help="기본: 설정 llm.client. script = mock 대본 작업자(통로 확인 전용)")
    ag.add_argument("--replay", help="--llm replay일 때 기록 파일 (이전 실행의 llm/calls.jsonl)")
    ag.add_argument("--instr", action="append", help="사람 지시(여러 번). 예: \"유닛은 프레임·모터 2개만\"")
    ag.add_argument("--max-steps", type=int, help="도구 호출 상한 (기본 설정 agent.max_steps)")
    ag.add_argument("--eq", help="설비 id (기본 폴더 이름)")
    ag.add_argument("--run-id", default="agent", help="기록 키 접두어 (replay는 같은 값)")
    ag.add_argument("--faults", help="script 전용 오류 주입 (쉼표: format,wrong_box,wrong_shape,give_up)")
    ag.set_defaults(fn=cmd_agent)
    pa = sub.add_parser("parse", help="DXF → DrawingIR JSON (파일 또는 폴더)")
    pa.add_argument("path")
    pa.add_argument("--out", help="IR JSON·PNG 출력 폴더")
    pa.add_argument("--png", action="store_true", help="IR을 PNG로도 출력")
    pa.set_defaults(fn=cmd_parse)
    ab = sub.add_parser("agent-bench", help="여러 설비 폴더에 LLM 에이전트를 무개입으로 돌려 숫자 모음(사내 품질 판정) → bench.json")
    ab.add_argument("root", help="설비 폴더들이 든 상위 폴더(또는 설비 폴더 1개). 설비 폴더에 instr.txt(지시)·expect.json({\"units\": N}) 선택")
    ab.add_argument("--out", default=None, help="결과 폴더(기본 runs/bench/<시각>)")
    ab.add_argument("--llm", default=None, choices=["openai", "rawhttp", "script"], help="기본 = 설정 llm.client. script = mock 대본(통로 확인)")
    ab.add_argument("--instr", action="append", default=None, help="모든 설비에 줄 지시(여러 번 가능, 지시 횟수로 셈)")
    ab.add_argument("--max-steps", type=int, default=None)
    ab.add_argument("--max-minutes", type=float, default=None)
    ab.add_argument("--only", default=None, help="이 이름의 설비 폴더만(쉼표)")
    ab.add_argument("--limit", type=int, default=None)
    ab.add_argument("--faults", default=None, help="script 오류 주입: format,wrong_box,wrong_shape,give_up")
    ab.add_argument("--export", default=None, help="끝나면 이 폴더에 반출 요약까지")
    ab.set_defaults(fn=cmd_agent_bench)

    ui = sub.add_parser("ui", help="작업대 화면 (localhost): 도면 | 명세 | 3D, 사람 확인 큐, 명세 수정")
    ui.add_argument("path", nargs="?", help="시작할 때 열 설비 DXF 폴더 (없으면 화면에서 고름)")
    ui.add_argument("--work", help="작업 폴더 (기본 <run_dir>/ui). 설비마다 하위 폴더에 CLI와 같은 파일 저장")
    ui.add_argument("--host", help="기본 설정 ui.host (127.0.0.1)")
    ui.add_argument("--port", type=int, help="기본 설정 ui.port (8000)")
    ui.add_argument("--llm", choices=["none", "mock", "openai", "rawhttp", "script"],
                    help="기본: 설정 llm.client. script = 에이전트를 mock 대본 작업자로(밖 시험·시연, truth.json 필요)")
    ui.add_argument("--mode", choices=["flow", "agent", "sites"], help="작업대 방식 (기본 설정 agent.mode = flow)")
    ui.add_argument("--faults", help="script 전용 오류 주입 (쉼표: format,wrong_box,wrong_shape,give_up)")
    ui.add_argument("--fixture", help="정답 레이블 JSON 또는 auto(폴더의 labels.json, mock 전용)")
    ui.add_argument("--diag", action="store_true", help="자기 대조 불통 시 진단 루프")
    ui.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    ui.set_defaults(fn=cmd_ui)

    bd = sub.add_parser("build", help="설비 명세 JSON → glb + 관절 표")
    bd.add_argument("spec")
    bd.add_argument("--out", required=True, help="glb 경로")
    bd.add_argument("--root", help="이 유닛 하위 트리만 (조립도 기준)")
    bd.add_argument("--joint", action="append", help="관절 값 U02=500 (여러 번)")
    bd.add_argument("--png", action="store_true", help="3D 미리보기 PNG")
    bd.set_defaults(fn=cmd_build)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
