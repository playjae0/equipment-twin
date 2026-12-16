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
    mk = sub.add_parser("mock", help="mock 도면 묶음 생성(gen)·검사(check)·파서 측정(eval-parse)")
    mk.add_argument("action", choices=["gen", "check", "eval-parse"])
    mk.add_argument("--kind", default="all", choices=["all", "m1", "m2"])
    mk.add_argument("--difficulty", default="all", choices=["all", "d0", "d1"])
    mk.add_argument("--seeds", default="0-9")
    mk.add_argument("--out", default=str(ROOT / "mock" / "out"))
    mk.set_defaults(fn=cmd_mock)
    pa = sub.add_parser("parse", help="DXF → DrawingIR JSON (파일 또는 폴더)")
    pa.add_argument("path")
    pa.add_argument("--out", help="IR JSON·PNG 출력 폴더")
    pa.add_argument("--png", action="store_true", help="IR을 PNG로도 출력")
    pa.set_defaults(fn=cmd_parse)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
