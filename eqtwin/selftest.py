"""설치 확인(`python run.py selftest`). 회사 PC에서 pip 설치 직후 처음 돌리는 명령.

FAIL이 하나라도 있으면 종료 코드 1. WARN은 사내 설정(DWG 변환 도구, LLM 주소)이 비어 있는 등 쓰기 전에 채울 항목이다.
통로 확인: CadQuery·HLR 투영 → 제한 실행기(금지 코드 거부·정답 모델 실행) → 시험 도면 1장 생성·다시 읽기 → probe(가짜 LLM).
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
PACKAGES = ["pydantic", "yaml", "ezdxf", "numpy", "trimesh", "matplotlib", "fastapi", "uvicorn", "httpx", "cadquery", "OCP"]
MIN_PY = (3, 11)

Check = Tuple[str, str, str]   # (OK|WARN|FAIL, 항목, 설명)


def _python() -> Check:
    v = sys.version_info
    s = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) < MIN_PY:
        return "FAIL", "Python", f"{s} (CadQuery 2.8 때문에 3.11 이상 필요)"
    if (v.major, v.minor) > (3, 12):
        return "WARN", "Python", f"{s} (시험한 범위 3.11~3.12 밖)"
    return "OK", "Python", s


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


def _ui() -> Check:
    try:
        from .ui.app import STATIC, create_app  # noqa: F401
        need = [
            "app/aging.js",
            "app/cargo.js",
            "app/direct.js",
            "app/factory.js",
            "app/flow.js",
            "app/motion.js",
            "app/teaching.js",
            "app/app.css",
            "app/app.js",
            "app/example.js",
            "app/index.html",
            "app/live.js",
            "vendor/three-r159/three.min.js"
        ]
        miss = [n for n in need if not (STATIC / n).exists()]
        if miss:
            return "FAIL", "작업대 화면 파일", "없음 " + ", ".join(miss)
        return "OK", "작업대 화면 파일", f"/app 파일 {len(need)}개"
    except Exception as e:  # noqa: BLE001
        return "FAIL", "작업대 화면 파일", f"{type(e).__name__}: {e}"


def _dwg(cfg: dict) -> Check:
    from .io.dwg import tool_status
    st, msg = tool_status(cfg.get("dwg") or {})
    return st, "DWG 변환 도구", msg + ("" if st == "OK" else " — DXF는 그대로 쓸 수 있음")


def _llm(cfg: dict) -> Check:
    kind = cfg["llm"].get("client", "none")
    if kind == "none":
        return "WARN", "LLM 설정", "llm.client = none. 사내 config/inhouse.yaml에 client: openai와 주소·모델을 적는다"
    if kind == "openai":
        o = cfg["llm"].get("openai") or {}
        env = o.get("api_key_env", "EQTWIN_LLM_KEY")
        miss = [k for k in ("base_url", "model") if not o.get(k)]
        if miss:
            return "WARN", "LLM 설정", f"openai: {', '.join(miss)} 비어 있음"
        if not os.environ.get(env):
            return "WARN", "LLM 설정", f"openai: 환경변수 {env} 없음"
        return "OK", "LLM 설정", "openai (주소·모델·키 있음, 연결은 `llm-probe`로 확인)"
    if kind == "rawhttp":
        r = cfg["llm"].get("rawhttp") or {}
        return ("OK" if r.get("url") else "WARN"), "LLM 설정", "rawhttp " + ("url 있음" if r.get("url") else "url 비어 있음")
    return "OK", "LLM 설정", kind


def _cad() -> List[Check]:
    """CadQuery 형상·HLR 투영(숨은선 포함)·STEP 쓰기."""
    import cadquery as cq

    from .cad import export as E
    from .cad.hlr import project
    t0 = time.time()
    b = cq.Workplane("XY").box(40, 30, 10, centered=False).faces(">Z").workplane().center(-10, -5).hole(8)
    pr = project(b.val(), "front")
    vis, hid = len(pr.get("visible", [])), len(pr.get("hidden", []))
    with tempfile.TemporaryDirectory(prefix="eqtwin_cad_") as td:
        p = E.write_step(b.val(), Path(td) / "t.step")
        back = E.load(p)
        iou = E.volume_iou(back, b.val())
    ok = vis > 0 and hid > 0 and iou > 0.999
    return [("OK" if ok else "FAIL", "CadQuery·HLR 투영·STEP",
             f"정면 보이는 선 {vis}, 숨은선 {hid}, STEP 왕복 IoU {iou:.4f}, {time.time() - t0:.1f} s")]


BAD_CODE = [
    "import os\ndef build(dwg):\n    return None",
    "def build(dwg):\n    open('x', 'w')",
    "import cadquery as cq\ndef build(dwg):\n    cq.exporters.export(None, 'x')",
]


def _sandbox() -> List[Check]:
    from .cad.sandbox import check_code, run_code
    rejected = sum(1 for c in BAD_CODE if check_code(c))
    code = "import cadquery as cq\n\ndef build(dwg):\n    return cq.Workplane('XY').box(dwg.size[0], 10, 10)\n"
    with tempfile.TemporaryDirectory(prefix="eqtwin_sb_") as td:
        r = run_code(code, {"size": [25, 10, 10]}, Path(td) / "r")
    ok = rejected == len(BAD_CODE) and r.ok
    return [("OK" if ok else "FAIL", "제한 실행기", f"금지 코드 거부 {rejected}/{len(BAD_CODE)}, 실행 "
             + ("성공" if r.ok else r.error_line()) + f" {r.seconds:.1f} s")]


def _testset() -> List[Check]:
    from .testset.gen import generate
    with tempfile.TemporaryDirectory(prefix="eqtwin_ts_") as td:
        rep = generate(Path(td) / "ts", Path(td) / "w", only=["v05_layer_hidden"])
    ok = rep["ok"] == 1 and not rep["failed"]
    return [("OK" if ok else "FAIL", "시험 도면 1장 생성·다시 읽기",
             f"성공 {rep['ok']}/1" + (f", 문제 {rep['failed'][0]['problems'][:2]}" if rep["failed"] else ""))]


def _assembly() -> List[Check]:
    """시험 조립도 1장(부품도 정답 STEP) → 배치 → 노드 glb(m)."""
    from .assy import run as AR
    from .cad import export as E
    from .testset import assy as TA
    with tempfile.TemporaryDirectory(prefix="eqtwin_assy_") as td:
        t = Path(td)
        ans = TA.make_assembly("a01_bracket_unit", t / "a", t / "w")
        TA.write_part_models("a01_bracket_unit", t / "m", t / "w")
        rep = AR.assemble(t / "a" / "a01_bracket_unit", t / "o", models=t / "m")
        ev = AR.evaluate(rep, ans)
        j = E.read_glb_json(t / "o" / "assembly.glb")
    ok = ev["pos_ok"] and ev["link_ok"] and ev["solid_ok"] and len(j["nodes"]) == 5
    return [("OK" if ok else "FAIL", "조립 통로(시험 조립도 1장)",
             f"부품표 연결 {'OK' if ev['link_ok'] else 'FAIL'}, 위치 오차 최대 {ev['err_rel_max']}, 노드 {len(j['nodes'])}")]


def _twin() -> List[Check]:
    """mock 설비 → 노드 장면·태그 표(없는 노드·없는 태그는 경고)·가짜 신호 상태."""
    from .twin import scene as TS
    from .twin.mock import make_mock
    with tempfile.TemporaryDirectory(prefix="eqtwin_twin_") as td:
        m = make_mock(Path(td))
        tw = TS.Twin(m["glb"], m["tags"])
        s0, s1 = tw.state(0.0), tw.state(37.0)
    codes = sorted(w["code"] for w in tw.warnings)
    tagged = [k for k, v in s0["nodes"].items() if v["tag"]]
    ok = codes == ["node_no_tag", "tag_no_node"] and len(tagged) == 3 and s0["nodes"] != s1["nodes"]
    return [("OK" if ok else "FAIL", "트윈 장면(mock 설비)",
             f"태그 연결 노드 {len(tagged)}, 경고 {codes}, 상태 {s1['counts']}")]


def _probe() -> List[Check]:
    from .llm import ScriptClient
    from .llm.probe import check_exportable, oracle, run_probe
    with tempfile.TemporaryDirectory(prefix="eqtwin_probe_") as td:
        res = run_probe(ScriptClient(fn=oracle), Path(td))
    it = res["items"]
    ok = (all(v["final_ok"] == 1.0 for v in it.values()) and it["cadquery"].get("iou") == 1.0
          and res["tokens_measured"] and not check_exportable(res))
    return [("OK" if ok else "FAIL", "llm-probe 통로(가짜 LLM)",
             f"항목 {len(it)}, CadQuery IoU {it['cadquery'].get('iou')}, 반출 검사 {'통과' if ok else '실패'}")]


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
        checks.append(_ui())
        checks.append(_dwg(cfg))
        checks.append(_llm(cfg))
        if e2e:
            for name, fn in (("CadQuery", _cad), ("제한 실행기", _sandbox), ("시험 도면", _testset), ("조립 통로", _assembly),
                             ("트윈 장면", _twin), ("llm-probe 통로", _probe)):
                try:
                    checks += fn()
                except Exception as e:  # noqa: BLE001
                    checks.append(("FAIL", name, f"{type(e).__name__}: {e}"))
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
