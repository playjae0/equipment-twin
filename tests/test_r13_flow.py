"""R13 단계 막대·처음 쓰는 사람 시나리오: 안내 글자와 노란 테두리만 따라 섞인 도면 1대를 3D까지, 화면 결과 = CLI."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
import warnings
from pathlib import Path

import pytest
import yaml

from eqtwin.cli import main
from eqtwin.config import load_config

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"
warnings.filterwarnings("ignore", category=DeprecationWarning)

# 시험 환경 설정: mock LLM이 정답을 낮은 신뢰도로 내서 전부 제안 카드로 온다(사내 LLM이 확신 못 하는 경우와 같은 모양)
ENV = {"llm": {"client": "mock", "mock": {"error_rate": 1.0, "kinds": ["right_low"]}}, "ui": {"fixture_sites": ""}}


def _merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        a[k] = _merge(a.get(k) or {}, v) if isinstance(v, dict) else v
    return a


@pytest.fixture(scope="module")
def D2(tmp_path_factory):
    from mock.messy import write_messy
    return write_messy(tmp_path_factory.mktemp("r13d2"), "m1", 0)


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def flow_smoke(cfg: dict, folder: Path, work: Path, crops: dict, variant: str = "") -> dict:
    import uvicorn
    from eqtwin.ui.app import create_app
    srv = uvicorn.Server(uvicorn.Config(create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, work), host="127.0.0.1", port=_free_port(), log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    try:
        r = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "js" / "smoke_flow.js"),
                            f"http://127.0.0.1:{srv.config.port}", str(folder), str(STATIC / "index.html"), json.dumps(crops)] + ([variant] if variant else []),
                           capture_output=True, text=True, timeout=600, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}


FLOW_CHECKS = {
    # 점검표 번호: (설명, 판정 함수)
    "F27": ("처음 화면: 단계 ①이 켜지고 '끌어다 놓으세요' 안내",
            lambda r: r.get("init_ok") and r.get("start_step") == 1 and "끌어다 놓" in (r.get("start_todo") or "")),
    "F28": ("섞인 도면을 끌어다 놓으면 바로 실행하지 않고 도면 고르기(②·③)에서 멈춤",
            lambda r: r.get("uploaded", 0) >= 4 and r.get("after_drop_opened") is False and r.get("after_drop_step") in (2, 3)),
    "F29": ("안내와 노란 테두리만 따라 ①→⑤ 끝까지(막힘 없음)",
            lambda r: r.get("stuck") is None and r.get("final_done") and r.get("steps") == [3, 2, 4, 5]
            and all(c.endswith("done") for c in r.get("flow_bar") or ["x"])),
    "F30": ("결과: 유닛 수 = 정답, 자기 대조 전부 통과, 큐 0, 3D 인스턴스 있음, 고른 도면 범위 적용",
            lambda r: r.get("units") == r.get("truth_units") and r.get("verify_all") and r.get("queue_left") == 0
            and r.get("model_instances", 0) > 0 and (r.get("prep") or {}).get("cropped", 0) >= 1),
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_first_time_user_flow_and_cli_match(D2, tmp_path):
    cfg = _merge(load_config(), json.loads(json.dumps(ENV)))
    (tmp_path / "root").mkdir()
    cfg["ui"]["drawings_root"] = str(tmp_path / "root")
    cfg["ui"]["upload_dir"] = str(tmp_path / "up")
    pl = json.loads((D2 / "prep_labels.json").read_text(encoding="utf-8"))
    crops = {f: v["crop"] for f, v in pl["files"].items() if v.get("crop")}
    r = flow_smoke(cfg, D2, tmp_path / "work", crops)
    assert "fatal" not in r, r.get("fatal")
    r["truth_units"] = len(json.loads((D2 / "spec.json").read_text(encoding="utf-8"))["units"])
    a, b = (r.get("verify") or "0/1").split("/")
    r["verify_all"] = a == b and b.isdigit() and int(b) > 0
    bad = {k: d for k, (d, fn) in FLOW_CHECKS.items() if not fn(r)}
    assert not bad, (bad, r)
    # 화면 = CLI: 화면이 남긴 prep.json·human_answers.json으로 CLI pipeline → 같은 spec.json·model.glb
    src, work = Path(r["src"]), Path(r["work"])
    conf = tmp_path / "env.yaml"
    conf.write_text(yaml.safe_dump(ENV, allow_unicode=True), encoding="utf-8")
    rc = main(["--config", str(conf), "pipeline", str(src), "--out", str(tmp_path / "cli"), "--fixture", str(src / "labels.json"),
               "--fixture-sites", "", "--prep", str(work / "prep.json"), "--answers", str(work / "human_answers.json")])
    assert rc == 0
    for name in ("spec.json", "model.glb"):
        assert (work / name).read_bytes() == (tmp_path / "cli" / name).read_bytes(), name
    # 제안 범위를 믿지 않고 [상자 그리기]로 다시 그리는 사람도 같은 결과
    cfg["ui"]["upload_dir"] = str(tmp_path / "up2")
    r2 = flow_smoke(cfg, D2, tmp_path / "work2", crops, "redraw")
    assert "fatal" not in r2, r2.get("fatal")
    assert r2.get("stuck") is None and r2.get("final_done") and r2.get("draws", 0) >= 1 and r2.get("redraw_clicks", 0) >= 1, r2
    assert r2.get("units") == r["truth_units"] and (r2.get("prep") or {}).get("cropped", 0) >= 1, r2


def test_index_flow_bar():
    h = (STATIC / "index.html").read_text(encoding="utf-8")
    for i in ("flowBar", "flow1", "flow2", "flow3", "flow4", "flow5", "flowTodo", "flowWhy", "btnCropOk"):
        assert f'id="{i}"' in h, i
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "function computeFlow" in js and "flowHl" in js
