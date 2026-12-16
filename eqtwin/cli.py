"""명령행 진입점. `python run.py <명령>`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
    """설치 확인. 회차가 진행되면서 확인 항목이 늘어난다."""
    from .sites.registry import SiteRegistry
    cfg = load_config(args.config)
    reg = SiteRegistry.load()
    checks = [("config", bool(cfg)), ("판단 자리 25개", len(reg) == 25)]
    ok = True
    for name, passed in checks:
        print(f"[{'OK' if passed else 'FAIL'}] {name}")
        ok &= passed
    return 0 if ok else 1


def cmd_mock(args) -> int:
    """mock 도면 묶음 생성·검사. 결과 한 줄 = 묶음 1개."""
    from mock.build import (DIFFICULTIES, GENERATORS, check_bundle, parse_seeds,
                            regen_matches_disk, write_bundle)
    out = Path(args.out)
    kinds = list(GENERATORS) if args.kind == "all" else [args.kind]
    diffs = list(DIFFICULTIES) if args.difficulty == "all" else [args.difficulty]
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


def cmd_pipeline(args) -> int:
    """도면 묶음(DXF 폴더) → 판단 자리 → 설비 명세 JSON + glb + 호출 기록 + 사람 확인 큐 + 보고."""
    import logging
    from .geom.build import Assembly
    from .pipeline.run import Pipeline, default_runner
    from .sites.policy import dump_calls
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    src = Path(args.path)
    files = sorted(p for p in src.iterdir() if p.suffix.lower() == ".dxf") if src.is_dir() else [src]
    if not files:
        print(f"[FAIL] DXF 없음: {src}")
        return 1
    fixture = None
    if args.fixture:
        lab = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        fixture = {(s, sc): v for s in args.fixture_sites.split(",") for sc, v in lab["sites"].get(s, {}).items()}
    res = Pipeline(default_runner(fixture)).run(files)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summ = res.summary()
    (out / "report.json").write_text(json.dumps({"summary": summ, "verify": res.verify,
                                                 "issues": [i.model_dump() for i in res.issues]},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "calls.jsonl").write_text(dump_calls(res.runner.log.calls), encoding="utf-8")
    (out / "human_queue.json").write_text(json.dumps(
        [{"key": k, "site": v.site_id, "scope": v.scope_id} for k, v in res.runner.queue.items.items()],
        ensure_ascii=False, indent=1), encoding="utf-8")
    if res.spec is not None:
        (out / "spec.json").write_text(res.spec.model_dump_json(indent=1), encoding="utf-8")
        try:
            Assembly(res.spec, None).export_glb(out / "model.glb")
        except Exception as e:  # noqa: BLE001
            summ["error"] = summ["error"] or f"glb: {type(e).__name__}: {e}"
    print(f"[{'OK' if summ['error'] is None else 'FAIL'}] {summ['equipment']} 도면 {len(summ['sheets'])}, "
          f"유닛 {summ['units']}, 자리 호출 {summ['site_calls']} (채택 {summ['accepted']}, 임시값 {summ['provisional']}), "
          f"사람 확인 {summ['human_queue']}, 자기 대조 {summ['verify_ok']}/{summ['verify_sheets']} → {out}")
    if summ["error"]:
        print(f"    {summ['error']}")
    return 0 if summ["error"] is None and res.spec is not None else 1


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
    st = sub.add_parser("selftest", help="설치 확인")
    st.set_defaults(fn=cmd_selftest)
    mk = sub.add_parser("mock", help="mock 도면 묶음 생성(gen)·검사(check)·파서 측정(eval-parse)·3D 대조 측정(eval-verify)"
                                     "·판단 자리 채점(eval-sites)")
    mk.add_argument("action", choices=["gen", "check", "eval-parse", "eval-verify", "eval-sites"])
    mk.add_argument("--inject", default="all", help="eval-verify 오류 주입: all | none | 종류 1개")
    mk.add_argument("--report", help="eval-verify·eval-sites 보고 JSON 경로")
    mk.add_argument("--kind", default="all", choices=["all", "m1", "m2"])
    mk.add_argument("--difficulty", default="all", choices=["all", "d0", "d1"])
    mk.add_argument("--seeds", default="0-9")
    mk.add_argument("--out", default=str(ROOT / "mock" / "out"))
    mk.set_defaults(fn=cmd_mock)
    pl = sub.add_parser("pipeline", help="DXF 폴더(설비 1대) → 설비 명세·glb·호출 기록·사람 확인 큐")
    pl.add_argument("path", help="설비 1대의 DXF 폴더")
    pl.add_argument("--out", required=True, help="출력 폴더")
    pl.add_argument("--fixture", help="정답 레이블 JSON(mock labels.json). LLM 자리를 정답으로 채울 때만")
    pl.add_argument("--fixture-sites", default="S08,S20", help="fixture로 채울 자리 (쉼표)")
    pl.set_defaults(fn=cmd_pipeline)
    pa = sub.add_parser("parse", help="DXF → DrawingIR JSON (파일 또는 폴더)")
    pa.add_argument("path")
    pa.add_argument("--out", help="IR JSON·PNG 출력 폴더")
    pa.add_argument("--png", action="store_true", help="IR을 PNG로도 출력")
    pa.set_defaults(fn=cmd_parse)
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
