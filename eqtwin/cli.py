"""명령행 진입점. `python run.py <명령>`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import ROOT, load_config

LLM_HELP = "openai | rawhttp | exchange:폴더 | script(통로 확인) (기본: 설정 llm.client)"


def _quiet_ezdxf() -> None:
    import logging
    logging.getLogger("ezdxf").setLevel(logging.ERROR)


def _run_dir(cfg: dict) -> Path:
    p = Path(cfg.get("run_dir", "runs"))
    return p if p.is_absolute() else ROOT / p


def cmd_selftest(args) -> int:
    """설치 확인: 패키지·설정·화면 파일·반입 묶음·DWG·LLM 설정·CadQuery·제한 실행기·시험 도면·probe 통로."""
    from .selftest import run
    _quiet_ezdxf()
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


def cmd_testset(args) -> int:
    """정답 CadQuery 모델 → 삼면도 DXF 시험 세트(작도 습관 변형 포함)와 장마다 정답 JSON. 다시 읽기 검사까지."""
    from .testset.gen import generate
    _quiet_ezdxf()
    cfg = load_config(args.config)
    out = Path(args.out) if args.out else _run_dir(cfg) / "testset"
    rep = generate(out, only=args.only or None)
    for f in rep["failed"]:
        print(f"[FAIL] {f['sheet']}: {'; '.join(f['problems'][:3])}")
    print(f"시험 세트 {out}: {rep['ok']}/{len(rep['sheets'])}장 다시 읽기 통과")
    ok = bool(rep["sheets"]) and not rep["failed"]
    if getattr(args, "read", False):
        from .read.evaluate import evaluate
        ev = evaluate(out)
        (out / "read_eval.json").write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
        for k, v in ev["rate"].items():
            print(f"  읽기 {k:10s} {v * 100:6.1f}%")
        for s_ in ev["sheets"]:
            for k, w in s_["why"].items():
                print(f"  [FAIL] {s_['sheet']} {k}: {'; '.join(w[:2])}")
        print(f"도면 읽기 채점 {out / 'read_eval.json'}: {'전부 통과' if ev['all_pass'] else '미달 있음'}")
        ok = ok and ev["all_pass"]
    return 0 if ok else 1


def cmd_read(args) -> int:
    """DXF 한 장을 손실 없이 읽어 시트·뷰·선계산 결과를 쓴다."""
    from .read import crop as RC
    from .read import run as RR
    _quiet_ezdxf()
    res = RR.read_file(Path(args.dxf))
    files = RR.write(res, Path(args.out))
    RC.write_crops(res, Path(args.out) / "crops")
    for sh in res["s1"]["sheets"]:
        print(f"{sh['id']} 투영 {sh['method']}({sh['method_why']}) 부품 {len(sh['parts'])} 부품표 {len(sh['bom'])}행")
    for p in res["parts"]:
        sm = p["summary"]
        ok = sum(1 for d in sm["dimensions"] if d["link"].get("ok"))
        print(f"  {p['sheet']}.{p['part']} 크기 {sm['size']} 뷰 {[v['name'] for v in sm['views']]} "
              f"치수 연결 {ok}/{len(sm['dimensions'])} 경고 {[w['code'] for w in sm['consistency']]}")
    print(f"결과 {res['code']} 파일 경고 {[w['code'] for w in res['warnings']]}")
    print("파일: " + ", ".join(Path(f).name for f in files.values()) + ", crops/")
    return 0 if res["parts"] else 1


def _model_client(cfg: dict, kind: str):
    from .inhouse import _client
    if kind in ("none", ""):
        return None
    if kind == "script":
        return "script"
    return _client(cfg, kind)


def cmd_model(args) -> int:
    """DXF 한 장: 읽기 → 부품마다 S2 코드 → 실행 → S5 대조 → 수정 → model.py·verify.json·model.step·model.glb."""
    from .llm.calls import CallLog, Caller
    from .llm.clients import ExchangePending
    from .model.pipeline import run_code_part, run_part
    from .read import run as RR
    _quiet_ezdxf()
    cfg = load_config(args.config)
    out = Path(args.out)
    res = RR.read_file(Path(args.dxf))
    RR.write(res, out / "read")
    print(f"읽기 {res['code']}: 부품 {len(res['parts'])}개")
    if args.code:
        # 사람이 고친 코드로 다시 돌리기: LLM 없이 S4 실행 → S5 대조
        keys = [f"{p['sheet']}.{p['part']}" for p in res["parts"]]
        key = args.part or (keys[0] if len(keys) == 1 else None)
        if key not in keys:
            print(f"[FAIL] --code에는 --part가 필요 (부품: {', '.join(keys) or '없음'})")
            return 1
        p = next(pp for pp in res["parts"] if f"{pp['sheet']}.{pp['part']}" == key)
        r = run_code_part(p, Path(args.code).read_text(encoding="utf-8"), out / key,
                          timeout_s=float((cfg.get("cad") or {}).get("timeout_s", 60)))
        last = r["attempts"][-1]
        v = last.get("verify") or {}
        print(f"{key}: {r['code']} (고친 코드, 시도 {last['n']}) 점수 {v.get('score')} 치수 {v.get('dims_ok')}/"
              f"{v.get('dims_checked')}" + (f" 실행 오류 {(last['run'].get('error') or {}).get('type')}"
                                            if not last["run"]["ok"] else ""))
        return 0 if r["code"] != "MODEL_FAIL" else 1
    kind = args.llm or cfg["llm"].get("client", "none")
    client = _model_client(cfg, kind)
    if client == "script":
        print("[FAIL] script는 model-bench(시험 세트)에서만 쓴다")
        return 1
    rc = 0
    for p in res["parts"]:
        key = f"{p['sheet']}.{p['part']}"
        if args.part and key != args.part:
            continue
        log = CallLog(out / key, getattr(client, "name", "llm"), echo=print)
        try:
            sh = next((x for x in res["s1"]["sheets"] if x["id"] == p["sheet"]), None)
            r = run_part(p, Caller(client, log) if client else None, out / key, log=print, sheet=sh)
        except ExchangePending as e:
            print(f"{key}: 답 대기 → {e.request_path} 에 답을 쓰고 같은 명령을 다시 실행")
            rc = 2
            continue
        t = log.totals()["total"]
        print(f"{key}: {r['code']} 호출 {r['calls']} 입력 {t['in_tokens']} 출력 {t['out_tokens']} 토큰({t['tokens']})")
    return rc


def cmd_assembly(args) -> int:
    """설비 폴더(조립도 + 부품도) → 부품 배치 → assembly.glb(설비→유닛→부품 노드, m)·assembly.json·U1.step."""
    from .assy import run as AR
    _quiet_ezdxf()
    cfg = load_config(args.config)
    folder = Path(args.folder)
    if not folder.exists():
        print(f"[FAIL] 폴더 없음: {folder}")
        return 1
    from .io.dwg import prepare_drawings
    dxf_dir, rep_c = prepare_drawings(folder, Path(args.out) / "work", cfg.get("dwg") or {})
    if rep_c is not None:
        print(f"DWG {len(rep_c.items)}개 → DXF {rep_c.ok}개")
    model_fn = None
    kind = args.llm or cfg["llm"].get("client", "none")
    client = _model_client(cfg, kind)
    if client and client != "script":
        from .cad import export as E
        from .llm.calls import CallLog, Caller
        from .model.pipeline import run_part

        def model_fn(part, d):
            r = run_part(part, Caller(client, CallLog(d, getattr(client, "name", "llm"))), d, log=print)
            return E.load(d / "model.step") if (d / "model.step").exists() and r["code"] != "MODEL_FAIL" else None
    rep = AR.assemble(dxf_dir, Path(args.out), models=Path(args.models) if args.models else None,
                      purchased=Path(args.purchased) if args.purchased else None, model_fn=model_fn, log=print)
    n = AR.numbers(rep)
    print(f"유닛 {n['units']} 부품표 행 {n['items']} 연결 {n['linked']} 배치 {n['instances']}/{n['qty_total']} "
          f"출처 {n['source']} 사유 {n['reasons']} 경고 {n['warnings']}")
    print(f"결과: {Path(args.out) / 'assembly.glb'} (단위 m), assembly.json")
    return 0


def cmd_twin(args) -> int:
    """트윈 장면: assembly.glb(또는 조립 결과 폴더) + 태그 CSV + 신호 → 화면(/twin). --mock이면 mock 설비 1대를 만든다."""
    from .twin.scene import Twin, write_tag_template
    _quiet_ezdxf()
    cfg = load_config(args.config)
    path, tags = args.path, args.tags
    if args.mock:
        from .twin.mock import make_mock
        m = make_mock(Path(args.mock))
        path, tags = str(m["glb"]), tags or str(m["tags"])
        print(f"mock 설비: {m['glb']} · 태그 표 {m['tags']} · 도면 {m['drawings']}")
    if not path:
        print("[FAIL] glb 또는 조립 결과 폴더를 주거나 --mock <폴더>")
        return 1
    try:
        tw = Twin(Path(path), Path(tags) if tags else None, Path(args.signals) if args.signals else None)
    except (OSError, ValueError, KeyError) as e:
        print(f"[FAIL] 장면을 열지 못함: {type(e).__name__}: {e}")
        return 1
    if args.write_tags:
        print(f"태그 표 틀: {write_tag_template(tw.scene['nodes'], Path(args.write_tags))}")
    from collections import Counter
    print(f"부품 노드 {len(tw.part_ids)} · 태그 연결 {len(tw.table)} · 신호 {tw.mode} · 경고 "
          f"{dict(Counter(w['code'] for w in tw.warnings))}")
    if args.no_serve:
        st = tw.state(0.0)
        print(f"상태(t=0): {st['counts']}")
        return 0
    from .ui.app import create_app
    import threading
    import webbrowser

    import uvicorn
    app = create_app(cfg)
    app.state.session.twin_open(path, tags, args.signals)
    url = f"http://{args.host}:{args.port}/twin"
    print(f"트윈 장면: {url}  (끝내려면 Ctrl+C)")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_scene(args) -> int:
    """장면 파일(scene-1.0): 도면·조립 결과 → 장면, 장면 → STEP·glb·삼면도 DXF, 장면 검사."""
    import json as _json

    from .scene import build as SB
    from .scene import inlet as SI
    from .scene import schema as SC
    _quiet_ezdxf()
    src = Path(args.src)
    out = Path(args.out) if args.out else None
    if args.action == "check":
        r = SC.check(_json.loads(src.read_text(encoding="utf-8")))
        print(f"오류 {len(r['errors'])} · 경고 {len(r['warnings'])}")
        for w, c in r["errors"]:
            print(f"  [FAIL] {w}: {c}")
        for w, c in r["warnings"]:
            print(f"  [WARN] {w}: {c}")
        return 1 if r["errors"] else 0
    if args.action == "from-dxf":
        scene = SI.from_dxf(src)
    elif args.action == "from-assembly":
        d = src if src.is_dir() else src.parent
        rep = _json.loads((d / "assembly.json").read_text(encoding="utf-8"))
        scene = SI.from_assembly(rep, d, Path(args.models) if args.models else None, d.name)
    else:
        scene = SC.load(src)
    out = out or (src.parent / (src.stem + "_scene"))
    rep = SB.export_all(SC.normalize(scene), out, base=src.parent)
    for k, ok in rep["files"].items():
        print(f"[{'OK' if ok else 'WARN'}] {out / k}")
    for w in rep["warnings"]:
        print(f"  [WARN] {w['file']}: {w['error']}")
    print(f"노드 {len(scene['nodes'])} · 부품 {len(SC.parts(scene))}")
    return 0


def cmd_photo(args) -> int:
    """사진 한 장 + 알려진 치수 → 부위별 상자·원통 근사(photo.glb·photo_parts.json). 해보기 기능."""
    from .twin.photo import run_photo
    cfg = load_config(args.config)
    if not (args.width_mm or args.height_mm):
        print("[FAIL] --width-mm 또는 --height-mm 하나가 필요")
        return 1
    known = {"width_mm": args.width_mm} if args.width_mm else {"height_mm": args.height_mm}
    client = None
    if not args.parts:
        kind = args.llm or cfg["llm"].get("client", "none")
        client = _model_client(cfg, kind)
        if client in (None, "script"):
            print("[FAIL] LLM 설정이 없음: --parts <parts.json>으로 부위를 직접 주거나 --llm으로 고른다")
            return 1
    from .llm.clients import ExchangePending
    try:
        rep = run_photo(Path(args.image), Path(args.out), known, client, Path(args.parts) if args.parts else None)
    except ExchangePending as e:
        print(f"답 대기 → {e.request_path} 에 답을 쓰고 같은 명령을 다시 실행")
        return 2
    except ValueError as e:
        print(f"[FAIL] {e}")
        return 1
    for r in rep["parts"]:
        print(f"  {r['name']}: {r['kind']} W×D×H {r['size'][0]}×{r['size'][1]}×{r['size'][2]} mm")
    print(f"부위 {len(rep['parts'])} · 축척 {rep['scale_mm_per_px']} mm/px · 경고 {[w['code'] for w in rep['warnings']]}")
    print(f"결과: {Path(args.out) / 'photo.glb'} (단위 m), photo_parts.json. 깊이는 추정값")
    return 0


def cmd_model_bench(args) -> int:
    """시험 세트에서 S2~S6 → model_bench.json(S5 통과·부피 IoU·특징 재현·호출·토큰)."""
    from .model.bench import run_bench
    _quiet_ezdxf()
    cfg = load_config(args.config)
    client = _model_client(cfg, args.llm or cfg["llm"].get("client", "none"))
    only = args.only.split(",") if args.only else None
    rep = run_bench(Path(args.testset), client, Path(args.out), only)
    for g, s in rep["summary"].items():
        print(f"[{g}] 부품 {s['parts']} S5 통과 {s['s5_pass']} IoU≥0.95 {s['iou_ge_095']} 둘 다 {s['pass_and_iou']} "
              f"IoU 중앙 {s['iou_median']} 특징 {s['features']} 부품당 호출 {s['calls_per_part']} "
              f"토큰 {s['tokens_in']}/{s['tokens_out']} 코드 {s['codes']}")
    return 2 if any(r["code"] == "PENDING" for r in rep["rows"]) else 0


def cmd_cad_run(args) -> int:
    """CadQuery 코드 파일(def build(dwg))을 제한 실행기로 돌려 STEP·glb를 만든다."""
    from .cad import export as E
    from .cad.sandbox import run_code
    code = Path(args.code).read_text(encoding="utf-8")
    dwg = json.loads(Path(args.dwg).read_text(encoding="utf-8")) if args.dwg else {}
    out = Path(args.out)
    r = run_code(code, dwg, out, timeout_s=args.timeout)
    if not r.ok:
        print(f"[FAIL] {r.error_line()}")
        return 1
    shp = E.load(r.brep)
    E.write_step(shp, out / "model.step")
    E.write_glb([("P1", shp)], out / "model.glb")
    print(f"[OK] {out / 'model.step'} · {E.stats(shp)} · {r.seconds:.1f} s")
    return 0


def cmd_llm_probe(args) -> int:
    """사내 LLM 점검: 연결·JSON·그림 읽기·CadQuery 코드(실행·IoU). 사례마다 한 줄, 결과 probe.json(숫자·코드만)."""
    from .inhouse import _client
    from .llm.base import LLMError
    from .llm.clients import ExchangePending
    from .llm.probe import ITEMS, lines, run_probe
    cfg = load_config(args.config)
    kind = args.llm or cfg["llm"].get("client", "none")
    if kind in ("none", ""):
        print("[FAIL] llm.client = none. config/inhouse.yaml에 client: openai와 주소·모델을 적거나 --llm으로 고른다")
        return 1
    out = Path(args.out) if args.out else _run_dir(cfg) / "probe"
    items = tuple(x for x in args.items.split(",") if x) if args.items else ITEMS
    try:
        client = _client(cfg, kind, None if kind.startswith("exchange") else out / "calls.jsonl")
        res = run_probe(client, out, items=items, retries=args.retries, echo=lambda s: print("  " + s, flush=True))
    except ExchangePending as e:
        print(f"[대기] exchange 답 필요: {e.request_path} — 답 파일을 채운 뒤 같은 명령을 다시 실행")
        return 2
    except LLMError as e:
        print(f"[FAIL] {type(e).__name__}: {str(e)[:300]}")
        return 1
    for ln in lines(res):
        print(ln)
    print(f"결과: {out / 'probe.json'}")
    return 0


def cmd_inhouse(args) -> int:
    """사내 실행 한 번: 판 확인 → llm-probe → 도면 읽기 → 부품 모델 → 조립 → 합성 세트 정확도 → 반출 묶음."""
    from .inhouse import run_inhouse
    _quiet_ezdxf()
    cfg = load_config(args.config)
    kind = args.llm or cfg["llm"].get("client", "none")
    code, _ = run_inhouse(Path(args.root), cfg, kind, Path(args.out) if args.out else None, probe=args.probe,
                          limit=args.limit, log=lambda s: print(s, flush=True), model=args.model, bench=args.bench)
    return code


def cmd_export_check(args) -> int:
    """반출 전 검사: JSON 파일에 숫자·코드 외 글자(이름·문장)가 없는지 본다."""
    from .llm.probe import check_exportable
    bad = []
    for p in args.files:
        probs = check_exportable(json.loads(Path(p).read_text(encoding="utf-8")))
        bad += [f"{p}: {x}" for x in probs]
        print(f"[{'OK' if not probs else 'FAIL'}] {p} ({len(probs)}건)")
    for x in bad[:20]:
        print("    " + x)
    return 0 if not bad else 1


def cmd_ui(args) -> int:
    """작업대 화면(localhost): 폴더 열기·올리기, 도면 그림과 영역, 단계별 실행, 3D 보기, 내려받기."""
    from .ui.app import serve
    _quiet_ezdxf()
    cfg = load_config(args.config)
    ucfg = cfg.setdefault("ui", {})
    if args.work:
        ucfg["work_dir"] = args.work
    serve(cfg, args.host or ucfg.get("host", "127.0.0.1"), int(args.port or ucfg.get("port", 8000)),
          Path(args.path) if args.path else None, open_browser=not args.no_browser)
    return 0


def _safe_console() -> None:
    """콘솔 인코딩(cp949, cp1252 등)으로 표현할 수 없는 글자가 있어도 출력이 멈추지 않게 한다."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run.py", description=f"eqtwin {__version__}")
    p.add_argument("--config", help="덮어쓸 설정 파일 (기본: config/inhouse.yaml이 있으면 그것)")
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("selftest", help="설치 확인 (CadQuery·제한 실행기·시험 도면·probe 통로 포함)")
    st.add_argument("--quick", action="store_true", help="패키지·설정만 보고 통로 확인은 생략")
    st.add_argument("--report", help="결과 JSON 경로")
    st.set_defaults(fn=cmd_selftest)
    dw = sub.add_parser("dwg", help="DWG → DXF 변환 (설정 dwg.converter)")
    dw.add_argument("path", help="DWG 파일 또는 폴더")
    dw.add_argument("--out", required=True, help="DXF 출력 폴더")
    dw.add_argument("--converter", choices=["accoreconsole", "oda", "command", "none"], help="기본: 설정 dwg.converter")
    dw.set_defaults(fn=cmd_dwg)
    ts = sub.add_parser("testset", help="정답 모델 → 삼면도 DXF 시험 세트 생성·다시 읽기 검사")
    ts.add_argument("--out", help="출력 폴더 (기본 <run_dir>/testset, 화면의 기본 폴더 목록)")
    ts.add_argument("--only", nargs="*", help="만들 장 이름 (예: m07_flange v01_bulge)")
    ts.add_argument("--read", action="store_true", help="만든 뒤 도면 읽기 채점(18항목)까지")
    ts.set_defaults(fn=cmd_testset)
    rd = sub.add_parser("read", help="DXF 한 장 → 도면 읽기 결과(drawing·regions·summary·dwg.json, 뷰 크롭 PNG)")
    rd.add_argument("dxf")
    rd.add_argument("--out", required=True)
    rd.set_defaults(fn=cmd_read)
    cr = sub.add_parser("cad-run", help="CadQuery 코드 파일(def build(dwg))을 제한 실행기로 → STEP·glb")
    cr.add_argument("code")
    cr.add_argument("--dwg", help="dwg 자료 JSON")
    cr.add_argument("--out", required=True)
    cr.add_argument("--timeout", type=float, default=60.0)
    cr.set_defaults(fn=cmd_cad_run)
    md = sub.add_parser("model", help="DXF 한 장 → 부품마다 LLM CadQuery 코드·투영 대조·수정 → STEP·glb")
    md.add_argument("dxf")
    md.add_argument("--out", required=True)
    md.add_argument("--llm", help=LLM_HELP)
    md.add_argument("--part", help="부품 하나만 (예: S001.P1)")
    md.add_argument("--code", help="사람이 고친 코드 파일로 다시 돌리기(LLM 없이 실행·대조)")
    md.set_defaults(fn=cmd_model)
    asb = sub.add_parser("assembly", help="설비 폴더(조립도 + 부품도) → 부품 배치 → 노드 glb(m)·assembly.json")
    asb.add_argument("folder")
    asb.add_argument("--out", required=True)
    asb.add_argument("--models", help="부품 모델 폴더(<도면 이름>/model.step, model 명령 결과)")
    asb.add_argument("--purchased", help="구매품 STEP 폴더(<도면번호 또는 품명>.step)")
    asb.add_argument("--llm", help=LLM_HELP)
    asb.set_defaults(fn=cmd_assembly)
    tw = sub.add_parser("twin", help="트윈 장면: 노드 glb + 태그 CSV + 신호 → 화면(노드 선택·상태 색)")
    tw.add_argument("path", nargs="?", help="assembly.glb 또는 조립 결과 폴더")
    tw.add_argument("--tags", help="태그 연결표 CSV (node_id,tag,label,warn,alarm)")
    tw.add_argument("--signals", help="신호 스냅숏 CSV (tag,value). 없으면 가짜 신호")
    tw.add_argument("--mock", help="mock 설비 1대를 이 폴더에 만들고 연다")
    tw.add_argument("--write-tags", help="부품 노드마다 한 줄인 태그 표 틀을 쓴다")
    tw.add_argument("--no-serve", action="store_true", help="화면 없이 점검만")
    tw.add_argument("--host", default="127.0.0.1")
    tw.add_argument("--port", type=int, default=8000)
    tw.add_argument("--no-browser", action="store_true")
    tw.set_defaults(fn=cmd_twin)
    sc = sub.add_parser("scene", help="장면 파일(scene-1.0): 도면·조립 결과 → 장면 → STEP·glb·삼면도 DXF, 장면 검사")
    sc.add_argument("action", choices=["from-dxf", "from-assembly", "export", "check"])
    sc.add_argument("src", help="DXF 한 장 / 조립 결과 폴더 / scene.json")
    sc.add_argument("--out", help="산출 폴더(기본: 원본 옆 <이름>_scene)")
    sc.add_argument("--models", help="from-assembly: 부품 모델 폴더(작업대 결과)")
    sc.set_defaults(fn=cmd_scene)
    ph = sub.add_parser("photo", help="사진 한 장 + 알려진 치수 → 부위별 상자·원통 근사 glb(해보기)")
    ph.add_argument("image")
    ph.add_argument("--out", required=True)
    ph.add_argument("--width-mm", type=float, help="설비 전체 폭(mm)")
    ph.add_argument("--height-mm", type=float, help="설비 전체 높이(mm)")
    ph.add_argument("--parts", help="LLM 대신 부위 JSON(overall·parts 형식)")
    ph.add_argument("--llm", help=LLM_HELP)
    ph.set_defaults(fn=cmd_photo)
    mb = sub.add_parser("model-bench", help="시험 세트에서 S2~S6 채점(S5 통과·부피 IoU·특징 재현·호출·토큰)")
    mb.add_argument("testset")
    mb.add_argument("--out", required=True)
    mb.add_argument("--llm", help=LLM_HELP)
    mb.add_argument("--only", help="장 이름 쉼표 목록")
    mb.set_defaults(fn=cmd_model_bench)
    lp = sub.add_parser("llm-probe", help="사내 LLM 점검: 연결·JSON·그림·CadQuery 코드 → probe.json")
    lp.add_argument("--llm", help=LLM_HELP)
    lp.add_argument("--items", help="쉼표로: connect,json,image,cadquery (기본 전부)")
    lp.add_argument("--retries", type=int, default=1, help="형식이 틀리면 다시 묻는 횟수")
    lp.add_argument("--out", help="결과 폴더 (기본 <run_dir>/probe)")
    lp.set_defaults(fn=cmd_llm_probe)
    ih = sub.add_parser("inhouse", help="사내 실행 한 번: 판 확인 → llm-probe → 도면 읽기 → 부품 모델 → 조립 → 합성 세트 정확도 → 반출")
    ih.add_argument("root", help="도면 폴더 (DWG·DXF)")
    ih.add_argument("--llm", help=LLM_HELP)
    ih.add_argument("--probe", default="run", choices=["run", "skip"])
    ih.add_argument("--limit", type=int, default=None, help="읽을 도면 수 상한(부품 모델도 이 도면들만)")
    ih.add_argument("--model", default="run", choices=["run", "skip"], help="실도면 부품 모델 S2~S6")
    ih.add_argument("--bench", default="base",
                    help="합성 정답 세트 정확도: base = 단품 15장, all = 27장, skip, 또는 장 이름 쉼표 목록")
    ih.add_argument("--out", default=None, help="결과 폴더 (기본 runs/inhouse/<시각>)")
    ih.set_defaults(fn=cmd_inhouse)
    ec = sub.add_parser("export-check", help="반출 전 검사: JSON에 숫자·코드 외 글자가 없는지")
    ec.add_argument("files", nargs="+")
    ec.set_defaults(fn=cmd_export_check)
    ui = sub.add_parser("ui", help="작업대 화면 (localhost)")
    ui.add_argument("path", nargs="?", help="시작할 때 열 도면 폴더 (없으면 화면에서 고름)")
    ui.add_argument("--work", help="작업 폴더 (기본 <run_dir>/ui)")
    ui.add_argument("--host", help="기본 설정 ui.host (127.0.0.1)")
    ui.add_argument("--port", type=int, help="기본 설정 ui.port (8000)")
    ui.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    ui.set_defaults(fn=cmd_ui)
    return p


def main(argv=None) -> int:
    _safe_console()
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
