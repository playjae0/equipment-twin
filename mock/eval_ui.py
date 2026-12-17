"""R8 작업대 점검: 화면(작업대 서버) 결과 = CLI 결과, 사람 확인 큐 처리 후 명세 반영, 화면 조작 시험, 캡처.

묶음마다(기본 mock/out 40개)
1. 작업대(Workbench)로 열기 → 사람 확인 큐의 각 항목을 정답 레이블(labels.json)로 답 → 다시 실행
2. 반영 확인: 답한 S08(이름·기능 분류)·S20(관절 종류·축)이 명세에 그대로 들어갔는지, 큐에서 빠졌는지
3. 명세 편집 1건(첫 유닛 이름) 적용
4. 같은 사람 답·편집 파일로 CLI `run.py pipeline --answers --edits` 실행 → 산출물 비교
   (spec.json, model.glb, model.joints.json, human_queue.json, report.json(초 제외) 바이트 일치)
5. 관절 자세: 움직이는 관절마다 범위 가운데 값으로 화면 /api/pose 계산과 CLI `build --joint` 계산의 world 행렬 비교

화면 조작 시험(js_smoke): 작업대 서버를 띄우고 실제 화면 로직(eqtwin/ui/static/app.js)을 node로 돌려
열기→선택·강조→도면·3D 클릭→큐 답→다시 실행→관절 슬라이더→편집·되돌리기 순서를 사람 조작대로 실행한다.
브라우저 화면 캡처는 이 환경에서 만들 수 없어, 같은 데이터로 서버가 그리는 3분할 캡처(도면|명세|3D)를 남긴다.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from eqtwin.geom.build import Assembly
from eqtwin.pipeline.session import ANSWERS_FILE, EDITS_FILE, RunOptions
from eqtwin.spec.schema import EquipmentSpec
from eqtwin.ui.workbench import Workbench

ROOT = Path(__file__).resolve().parents[1]
COMPARED = ["spec.json", "model.glb", "model.joints.json", "human_queue.json", "report.json"]
CAPTURE_BUNDLES = ["m1_d0_s000", "m2_d0_s000"]


def _same(a: Path, b: Path, name: str) -> bool:
    if not (a / name).exists() and not (b / name).exists():
        return True
    if not (a / name).exists() or not (b / name).exists():
        return False
    if name == "report.json":
        ja = json.loads((a / name).read_text(encoding="utf-8"))
        jb = json.loads((b / name).read_text(encoding="utf-8"))
        for j in (ja, jb):  # 걸린 시간만 다르다
            j.pop("seconds", None)
            (j.get("summary") or {}).pop("seconds", None)
        return ja == jb
    return (a / name).read_bytes() == (b / name).read_bytes()


def _cli(argv: List[str]) -> int:
    from eqtwin.cli import main
    with contextlib.redirect_stdout(io.StringIO()):
        return main(argv)


def check_bundle(cfg: dict, bundle: Path, tmp: Path, capture_dir: Optional[Path] = None) -> dict:
    labels = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))["sites"]
    wb = Workbench(cfg, tmp / "ui")
    st = wb.open(bundle, RunOptions(), resume=False)
    q0 = st["summary"]["human_queue"]
    answered, rejected, unlabeled = {}, [], 0
    for it in wb.queue():
        truth = (labels.get(it["site"]) or {}).get(it["scope"])
        if truth is None:
            unlabeled += 1
            continue
        r = wb.answer(it["key"], truth)
        if r["ok"]:
            answered[it["key"]] = truth
        else:
            rejected.append({"key": it["key"], "errors": r["errors"]})
    st = wb.rerun()
    q1 = st["summary"]["human_queue"]
    spec = wb.res.spec
    still_queued = [k for k in answered if k in wb.res.runner.queue.items]
    reflect_bad = []
    for key, truth in answered.items():
        site, scope = key.split("|", 1)
        if not scope.startswith("unit:"):
            continue
        u = spec.unit(scope[5:])
        if site == "S08" and (u.name != truth["name"] or u.function_class != truth["function_class"]):
            reflect_bad.append(key)
        if site == "S20":
            ax = None if u.joint.axis is None else [float(x) for x in u.joint.axis]
            tax = None if truth.get("axis") is None else [float(x) for x in truth["axis"]]
            if u.joint.type != truth["type"] or (tax is not None and (ax is None or not np.allclose(ax, tax))):
                reflect_bad.append(key)
    # 명세 편집 1건
    uid = spec.units[0].id
    fields = wb.unit(uid)["fields"]
    fields["name"] = (fields.get("name") or uid) + " EDITED"
    er = wb.edit_unit(uid, fields)
    edit_ok = bool(er["ops"]) and wb.res.spec.unit(uid).provenance.fields.get("name") == "human:edit"
    # 관절 자세: 화면 계산
    joints = wb.model()["joints"]
    q = {}
    for j in joints:
        lo, hi = j["range"] if j["range"] else (j["home"] - 50.0, j["home"] + 50.0)
        q[j["unit"]] = round((lo + hi) / 2 + 7.0, 3)
    ui_pose = wb.pose(q)["instances"] if q else []
    work = wb.work
    if capture_dir is not None:
        capture_dir.mkdir(parents=True, exist_ok=True)
        sheet = wb.sheets()[0]["stem"]
        mov = next((j["unit"] for j in joints), None) or uid
        for name, unit in (("all", None), (mov, mov)):
            wb.capture(capture_dir / f"{bundle.name}_{name}.png", unit=unit, sheet=sheet,
                       title=f"{bundle.name} · 사람 답 {len(answered)} · 편집 1 · 관절 {q}")
    # CLI 같은 입력
    cli_out = tmp / "cli"
    argv = ["pipeline", str(bundle), "--out", str(cli_out)]
    if (work / ANSWERS_FILE).exists():
        argv += ["--answers", str(work / ANSWERS_FILE)]
    if (work / EDITS_FILE).exists():
        argv += ["--edits", str(work / EDITS_FILE)]
    rc = _cli(argv)
    same = {n: _same(work, cli_out, n) for n in COMPARED}
    # CLI build --joint 계산
    pose_diff = 0.0
    if q:
        cspec = EquipmentSpec.model_validate_json((cli_out / "spec.json").read_text(encoding="utf-8"))
        asm = Assembly(cspec, None)
        for k, v in q.items():
            asm.set_joint(k, v)
        for it in ui_pose:
            m = np.array(it["m"]).reshape(4, 4)
            pose_diff = max(pose_diff, float(np.abs(m - asm.nodes[it["key"]].world).max()))
    return {"bundle": bundle.name, "queue_before": q0, "answered": len(answered), "rejected": rejected,
            "unlabeled": unlabeled, "queue_after": q1, "still_queued": still_queued, "reflect_bad": reflect_bad,
            "edit_ok": edit_ok, "cli_rc": rc, "same": same, "identical": all(same.values()) and rc == 0,
            "joints": len(joints), "pose_max_abs_diff": pose_diff, "pose_ok": pose_diff <= 1e-4,
            "verify_ok": st["summary"]["verify_ok"], "verify_sheets": st["summary"]["verify_sheets"]}


def js_smoke(cfg: dict, bundle: Path, work: Path, timeout: int = 300) -> dict:
    """작업대 서버를 띄우고 화면 로직(app.js)을 node로 사람 조작 순서대로 돌린다."""
    node = shutil.which("node")
    if node is None:
        return {"skipped": "node 없음"}
    import uvicorn
    from eqtwin.ui.app import create_app
    cfg = dict(cfg, ui=dict(cfg.get("ui") or {}, drawings_root=str(bundle.parent)))  # 폴더 목록 = 묶음 폴더
    app = create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, work)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "js" / "smoke_ui.js"), f"http://127.0.0.1:{port}",
                            str(bundle.resolve()), str(ROOT / "eqtwin" / "ui" / "static" / "index.html")],
                           capture_output=True, text=True, timeout=timeout, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        out = json.loads(line)
    except json.JSONDecodeError:
        out = {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}
    out["returncode"] = r.returncode
    return out


SMOKE_CHECKS = {
    # 점검표 번호: (설명, 판정 함수)
    "F01": ("설비 폴더 목록·열기·실행", lambda r: r.get("init_ok") and r.get("folders", 0) > 0 and r.get("open_ok")),
    "F02": ("도면 탭·SVG 그리기", lambda r: r.get("sheets", 0) > 0 and r.get("svg_nodes", 0) > 0),
    "F03": ("유닛 목록·사람 확인 큐 목록", lambda r: r.get("unit_rows", 0) > 0 and r.get("queue_rows", 0) > 0),
    "F04": ("3D 모델 표시", lambda r: (r.get("model") or {}).get("meshes", 0) > 0),
    "F05": ("명세에서 유닛 선택 → 도면·3D 동시 강조",
            lambda r: r.get("select_2d_hl", 0) > 0 and r.get("select_2d_only_unit") and r.get("select_3d_hl") == ["U02"]),
    "F06": ("도면 클릭 → 유닛 선택", lambda r: r.get("pick_2d_got") == r.get("pick_2d_expected") is not None),
    "F07": ("3D 클릭 → 유닛 선택·빈 곳 클릭 해제", lambda r: r.get("pick_3d_got") == "U03" and r.get("pick_none_cleared")),
    "F08": ("큐 답 저장·잘못된 답 거절", lambda r: r.get("answer_saved") == 2 and r.get("bad_answer_rejected")
            and r.get("bad_json_rejected")),
    "F09": ("다시 실행 → 답이 명세에 반영·큐 감소",
            lambda r: r.get("rerun_ok") and r.get("queue_after") == r.get("queue_before", 0) - 2
            and r.get("u02_name") == "X GANTRY BEAM" and r.get("u02_joint") == "prismatic" and r.get("applied_rows") == 2),
    "F10": ("관절 슬라이더 → 3D 자세 갱신", lambda r: r.get("joint_sliders", 0) > 0 and r.get("pose_updates", 0) > 0),
    "F11": ("명세 편집 적용·출처 human:edit·되돌리기",
            lambda r: r.get("edit_ok") and r.get("edit_name") == "BASE FRAME EDITED" and r.get("edit_human") == ["name"]
            and r.get("undo_human") == [] and r.get("edits") == 1),
    "F12": ("잘못된 편집 거절(명세 그대로)", lambda r: r.get("bad_edit_rejected")),
    "F13": ("산출물 파일 저장·내려받기 목록",
            lambda r: {"spec.json", "model.glb", "human_answers.json", "edits.json"} <= set(r.get("files") or [])),
    "F14": ("원위치(관절·시점)", lambda r: r.get("home_reset")),
}


def run(cfg: dict, root: Path, bundles: Optional[Sequence[str]] = None, capture_dir: Optional[Path] = None,
        smoke: bool = True) -> dict:
    names = list(bundles) if bundles else sorted(p.name for p in root.iterdir() if (p / "labels.json").exists())
    t0 = time.time()
    rows = []
    for name in names:
        with tempfile.TemporaryDirectory() as td:
            cap = capture_dir if (capture_dir is not None and name in CAPTURE_BUNDLES) else None
            rows.append(check_bundle(cfg, root / name, Path(td), cap))
    sm = {}
    if smoke:
        first = "m1_d0_s000" if "m1_d0_s000" in names else names[0]
        with tempfile.TemporaryDirectory() as td:
            sm = js_smoke(cfg, root / first, Path(td))
    checks = {}
    for k, (desc, fn) in SMOKE_CHECKS.items():
        checks[k] = {"item": desc, "ok": None if "skipped" in sm or not sm else bool(fn(sm))}
    n = len(rows)
    tot = {
        "bundles": n,
        "identical": sum(r["identical"] for r in rows),
        "answered": sum(r["answered"] for r in rows),
        "rejected": sum(len(r["rejected"]) for r in rows),
        "queue_before": sum(r["queue_before"] for r in rows),
        "queue_after": sum(r["queue_after"] for r in rows),
        "still_queued": sum(len(r["still_queued"]) for r in rows),
        "reflect_bad": sum(len(r["reflect_bad"]) for r in rows),
        "edit_ok": sum(r["edit_ok"] for r in rows),
        "pose_checked": sum(1 for r in rows if r["joints"]),
        "pose_ok": sum(1 for r in rows if r["joints"] and r["pose_ok"]),
        "pose_max_abs_diff": max((r["pose_max_abs_diff"] for r in rows), default=0.0),
        "file_mismatch": {f: sum(1 for r in rows if not r["same"][f]) for f in COMPARED},
        "seconds": round(time.time() - t0, 1),
    }
    crit = {
        "화면 결과 = CLI 결과 100% (5종 파일 일치)": n > 0 and tot["identical"] == n,
        "human 큐 처리 후 명세 반영 (답한 항목 전부 반영·큐에서 빠짐)": tot["answered"] > 0 and tot["reflect_bad"] == 0
        and tot["still_queued"] == 0 and tot["rejected"] == 0,
        "명세 편집 적용 (출처 human:edit)": tot["edit_ok"] == n,
        "관절 자세 화면 = CLI build --joint": tot["pose_ok"] == tot["pose_checked"],
        "화면 조작 점검표 전 항목": bool(checks) and all(c["ok"] for c in checks.values()),
    }
    return {"total": tot, "criteria": crit, "checklist": checks, "smoke": sm, "bundles": rows}
