"""R12 상자 지정·제안 카드: 도면 위 상자 → 자리 답(S02·S07·S26), 잠정 답 [OK] → 큐 0·자동 다시 실행, 화면 시나리오(node)."""
from __future__ import annotations

import copy
import json
import shutil
import socket
import subprocess
import threading
import time
import warnings
from pathlib import Path

import pytest

from eqtwin.config import load_config
from eqtwin.llm.clients import LLMError, MockClient, make_client
from eqtwin.llm.protocol import LLMRequest
from eqtwin.pipeline.session import RunOptions
from eqtwin.ui import regions as R
from eqtwin.ui.cards import summarize
from eqtwin.ui.workbench import Workbench, WorkbenchError
from mock import eval_region as E

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"
warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture(scope="module")
def M(tmp_path_factory):
    from mock.build import write_bundle
    r = tmp_path_factory.mktemp("r12")
    return {"d0": write_bundle(r, "m1", "d0", 0), "m2": write_bundle(r, "m2", "d0", 1), "d1": write_bundle(r, "m1", "d1", 0)}


@pytest.fixture(scope="module")
def D2(tmp_path_factory):
    from mock.messy import write_messy
    return write_messy(tmp_path_factory.mktemp("r12d2"), "m1", 0)


def _lab(b: Path) -> dict:
    return json.loads((b / "labels.json").read_text(encoding="utf-8"))


# ---------- 상자 → 자리 답 ----------

def test_norm_box_and_s02_names():
    assert R.norm_box([10, 20, 0, 5]) == (0, 5, 10, 20)
    with pytest.raises(R.RegionError):
        R.norm_box([1, 1, 1, 5])
    a = R.apply_s02(None, [0, 0, 100, 100], "front")
    a = R.apply_s02(a, [200, 0, 300, 100], "front")          # 같은 종류 둘째 = front_1 (규칙과 같은 이름)
    a = R.apply_s02(a, [0, 150, 100, 250], "top", "TOP VIEW")
    assert [v["view_id"] for v in a["views"]] == ["front", "front_1", "top"]
    b = R.apply_s02(a, [1, 1, 101, 99], "side_right")         # 겹치면(IoU≥0.5) 그 뷰를 고침
    assert len(b["views"]) == 3 and b["views"][0]["kind"] == "side_right" and b["views"][0]["view_id"] == "side_right"
    with pytest.raises(R.RegionError):
        R.apply_s02(None, [0, 0, 1, 1], "nope")


def test_s07_and_s26(M):
    from eqtwin.io.dxf_parser import parse_dxf
    lab = _lab(M["d0"])
    sc = sorted(lab["sites"]["S07"])[0]
    ir = parse_dxf(M["d0"] / f"{sc[6:]}.dxf").ir
    views = lab["sites"]["S02"][sc]["views"]
    with pytest.raises(R.RegionError):
        R.apply_s07(None, ir, views, [1e7, 1e7, 1e7 + 5, 1e7 + 5])     # 어느 뷰에도 없음
    u = lab["sites"]["S07"][sc]["units"][0]
    vid, bb = next(iter(u["view_bbox"].items()))
    out = R.apply_s07(None, ir, views, bb)                      # 유닛 이름 없음 → N01, 뷰는 상자 중심으로
    assert [x["unit_key"] for x in out["units"]] == ["N01"]
    assert sorted(out["units"][0]["view_entities"][vid]) == sorted(u["view_entities"][vid])
    assert "_ties" in out
    s = R.apply_s26({"verdict": "auto", "reasons": ["x"], "regions": []}, [5, 5, 0, 0])
    assert s == {"verdict": "needs_region", "reasons": ["x", "사람이 범위를 지정함"], "regions": [[0, 0, 5, 5]]}


def test_box_scoring_d0_exact(M):
    """사람이 정답 bbox대로 그리면 D0는 뷰·유닛 요소가 정답과 같다(D1 결과는 보고서에 정직하게)."""
    lab = _lab(M["d0"])
    assert all(E.s02_boxes(lab).values())
    c = E.s07_boxes(M["d0"], lab)
    assert c["total"] > 0 and c["ok"] == c["total"]
    c1 = E.s07_boxes(M["d1"], _lab(M["d1"]))
    assert 0 < c1["ok"] <= c1["total"]


def test_summaries():
    assert summarize("S02", {"views": [{"view_id": "front", "kind": "front"}]}) == "뷰 1개: front 정면"
    assert summarize("S07", {"units": [{"unit_key": "U01@x", "view_entities": {"front": ["a", "b"]}}],
                             "unassigned": [{"entity_id": "c"}]}) == "유닛 1개: U01(2개 요소) · 어디에도 안 든 요소 1개"
    assert summarize("S26", {"verdict": "hard", "reasons": ["선 없음"], "regions": []}) == "3D화 어려움 — 선 없음"
    assert summarize("S08", {"name": "BASE", "function_class": "frame"}) == "이름 'BASE', 기능 frame"
    assert summarize("S04", {"unit": "mm", "scale": {"front": 1.0}}) == "unit mm, scale 1개"
    assert summarize("S01", None) == ""


def test_mock_right_low_and_kinds_config():
    truth = {"name": "A", "function_class": "frame"}
    c = MockClient(lambda s, sc: truth, error_rate=1.0, kinds=["right_low"])
    r = c.complete(LLMRequest(messages=[], meta={"site_id": "S08", "scope_id": "unit:U01", "attempt": 0}))
    assert r.usage["mock_kind"] == "right_low" and '"confidence": 0.6' in r.text and '"BASE"' not in r.text
    cfg = load_config()
    cfg["llm"]["mock"]["kinds"] = ["right_low"]
    assert make_client(cfg, None, "mock").kinds == ("right_low",)
    cfg["llm"]["mock"]["kinds"] = ["bogus"]
    with pytest.raises(LLMError):
        make_client(cfg, None, "mock")
    cfg["llm"]["mock"]["kinds"] = []
    assert "right_low" not in make_client(cfg, None, "mock").kinds      # 기본 오류 종류에는 없음


# ---------- 작업대: 제안 카드·상자 답 ----------

def test_ok_cards_flow(M, tmp_path):
    b = M["d0"]
    cfg = load_config()
    base = Workbench(cfg, tmp_path / "a")
    base.open(b, RunOptions(llm="none", fixture=str(b / "labels.json")))
    want = E._spec(base)
    c = copy.deepcopy(cfg)
    c["llm"]["mock"].update(error_rate=1.0, kinds=["right_low"])
    wb = Workbench(c, tmp_path / "b")
    wb.open(b, RunOptions(llm="mock", fixture=str(b / "labels.json"), fixture_sites=""))
    q = wb.queue()
    assert q and all(x["can_ok"] and x["summary"] for x in q)
    last = None
    for x in q[:-1]:
        last = wb.answer_ok(x["key"])
        assert last["ok"] and not last["rerun"]
    assert last["open"] == 1
    r = wb.answer_ok(q[-1]["key"])                      # 마지막 OK → 자동 다시 실행
    assert r["rerun"] and r["open"] == 0 and r["state"]["summary"]["human_queue"] == 0
    assert E._spec(wb) == want
    with pytest.raises(WorkbenchError):
        wb.answer_ok("S08|unit:NOPE")


def test_box_answers_make_spec(M, tmp_path):
    b = M["d0"]
    cfg = load_config()
    base = Workbench(cfg, tmp_path / "a")
    base.open(b, RunOptions(llm="none", fixture=str(b / "labels.json")))
    r = E.box_flow(b, cfg, tmp_path / "b", E._spec(base))
    assert r["spec_ok"] and r["left"] == 0 and r["rounds"] == 2 and r["boxes"] > 0


def test_box_answer_errors(M, tmp_path):
    b = M["d0"]
    c = load_config()
    c["sites"]["resolver_override"] = {"S02": ["human"]}
    wb = Workbench(c, tmp_path)
    wb.open(b, RunOptions(llm="none", fixture=str(b / "labels.json")))
    keys = {x["site"]: x for x in wb.queue()}
    assert keys["S02"]["box"] and not keys["S02"]["can_ok"] and keys["S02"]["provisional"] is None
    with pytest.raises(WorkbenchError):
        wb.box_answer("S20|unit:U01", [0, 0, 1, 1])               # 상자로 답할 수 없는 자리
    with pytest.raises(WorkbenchError):
        wb.box_answer(keys["S02"]["key"], [0, 0, 0, 1])           # 크기 0
    with pytest.raises(WorkbenchError):
        wb.answer_ok(keys["S02"]["key"])                          # 제안 없음
    r = wb.box_answer(keys["S02"]["key"], [0, 0, 100, 100], "front")
    assert r["ok"] and r["summary"] == "뷰 1개: front 정면" and r["open"] >= 1 and not r["rerun"]
    assert next(x for x in wb.queue() if x["key"] == keys["S02"]["key"])["answered"]


def test_survey_sheet_and_box(D2, tmp_path):
    t = json.loads((D2 / "prep_labels.json").read_text(encoding="utf-8"))
    f, v = next((k, v) for k, v in t["files"].items() if v["crop"])
    wb = Workbench(load_config(), tmp_path)
    sv = wb.survey(D2)
    d = wb.survey_sheet(D2, f)
    assert d["type"] == "survey" and d["entities"] and d["views"] and d["views"][0]["kind"] == "frame"
    with pytest.raises(WorkbenchError):
        wb.survey_sheet(D2, "../x.dxf")
    crop = [v["crop"][0] + 10, v["crop"][1] + 10, v["crop"][2] - 10, v["crop"][3] - 10]   # 사람 손: 조금 안쪽
    r = wb.survey_box(D2, f, crop)
    row = next(x for x in r["survey"]["files"] if x["file"] == f)
    assert row["verdict"] == "needs_region" and row["by"] == "human" and row["selected"] and row["crops"] == [crop]
    assert any(s["file"] == f and s["crop"] == crop for s in r["survey"]["prep"]["sheets"])
    assert len(sv["files"]) == len(r["survey"]["files"])
    p = r["survey"]["prep"]
    wb.save_prep(D2, p)
    st = wb.open(D2, RunOptions(llm="none", fixture=str(D2 / "labels.json")))
    assert st["summary"]["units"] == len(json.loads((D2 / "spec.json").read_text(encoding="utf-8"))["units"])
    assert st["summary"]["verify_ok"] == st["summary"]["verify_sheets"]


def test_api_endpoints(M, D2, tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    c = load_config()
    c["sites"]["resolver_override"] = {"S02": ["human"]}
    cl = TestClient(create_app({**c, "agent": {**(c.get("agent") or {}), "mode": "sites"}}, tmp_path / "ui"))
    b = M["d0"]
    assert cl.post("/api/open", json={"path": str(b), "fixture": "auto"}).status_code == 200
    q = next(x for x in cl.get("/api/queue").json() if x["site"] == "S02")
    sc = q["scope"]
    for v in _lab(b)["sites"]["S02"][sc]["views"]:
        r = cl.post("/api/answer/box", json={"key": q["key"], "box": v["bbox"], "kind": v["kind"]}).json()
        assert r["ok"]
    assert r["summary"].startswith(f"뷰 {len(_lab(b)['sites']['S02'][sc]['views'])}개")
    assert cl.post("/api/answer/box", json={"key": "S99|x", "box": [0, 0, 1, 1]}).status_code == 400
    assert cl.post("/api/answer/ok", json={"key": q["key"]}).status_code == 400     # 이미 답함·제안 없음
    f = sorted(p.name for p in D2.glob("*.dxf"))[0]
    assert cl.post("/api/survey", json={"path": str(D2)}).status_code == 200
    d = cl.get("/api/survey/sheet", params={"path": str(D2), "file": f}).json()
    assert d["entities"]
    r = cl.post("/api/survey/box", json={"path": str(D2), "file": f, "box": d["extents"]}).json()
    assert r["crop"] == [round(x, 3) for x in d["extents"]]


def test_eval_region_one_bundle(M):
    rep = E.eval_bundle(M["m2"], load_config())
    assert rep["s02"]["ok"] == rep["s02"]["sheets"] and rep["s07"]["ok"] == rep["s07"]["total"]
    assert rep["box_flow"]["spec_ok"] and rep["ok_flow"]["spec_ok"] and rep["ok_flow"]["left"] == 0


def test_index_has_region_controls():
    h = (STATIC / "index.html").read_text(encoding="utf-8")
    for i in ("btnSurvey", "btnBox", "boxKind", "boxUnit", "tabPick", "pickList", "btnPickSave", "btnPickClear",
              "btnOk", "btnFix", "btnSkip", "qCard", "qEdit"):
        assert f'id="{i}"' in h, i
    assert 'data-tab="pick"' in h


# ---------- 화면 로직(app.js) 시나리오 ----------

def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def region_smoke(cfg: dict, mode: str, folder: Path, work: Path, arg: str = "") -> dict:
    import uvicorn
    from eqtwin.ui.app import create_app
    srv = uvicorn.Server(uvicorn.Config(create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, work), host="127.0.0.1", port=_free_port(), log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    try:
        r = subprocess.run([shutil.which("node"), str(ROOT / "tests" / "js" / "smoke_region.js"), mode,
                            f"http://127.0.0.1:{srv.config.port}", str(folder), str(STATIC / "index.html")]
                           + ([arg] if arg else []), capture_output=True, text=True, timeout=300, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}


REGION_CHECKS = {
    # 점검표 번호: (설명, 판정 함수)
    "F21": ("[도면 고르기] → 도면마다 처리 가능성·이유 표, 고르기 체크 켜고 끄기",
            lambda r: r.get("survey_ok") and r.get("rows") == r.get("files") and r.get("tab_pick")
            and len(r.get("badges") or []) == r.get("files") and r.get("toggle_back") == r.get("proposed")),
    "F22": ("영역 지정 필요 도면 → 미리보기 → [상자 그리기]로 범위 → 고르기에 범위 반영",
            lambda r: r.get("preview_lines", 0) > 0 and r.get("box_enabled") and r.get("box_mode") and r.get("box_ok")
            and r.get("draft_crop") is not None and r.get("crop_drawn") == 1 and r.get("row_verdict") == "needs_region"),
    "F23": ("[고른 도면으로 저장·실행] → 고른 도면·범위로 실행, 유닛 생김",
            lambda r: r.get("run_ok") and r.get("units", 0) > 0 and r.get("prep_cropped", 0) >= 1 and r.get("box_off_after")),
    "F24": ("제안 카드: 한 줄 문장·[OK]·[건너뛰기]·[고치기]",
            lambda r: r.get("open_ok") and r.get("can_ok") == r.get("queue_before") and r.get("queue_before", 0) > 0
            and "제안:" in (r.get("card_text") or "") and r.get("ok_enabled") and r.get("edit_closed")
            and r.get("skip_moves") and r.get("fix_opens")),
    "F25": ("[OK]만 눌러 큐 0 → 마지막 OK에서 자동 다시 실행",
            lambda r: r.get("reran") and r.get("queue_after") == 0 and r.get("ok_clicks") == r.get("queue_before")
            and r.get("units", 0) > 0 and "다시 실행했습니다" in (r.get("status") or "")),
    "F26": ("큐 항목(S02)에 도면 위 상자로 답 → [다시 실행] → 유닛·자기 대조 통과",
            lambda r: r.get("open_ok") and r.get("units_before") == 0 and r.get("s02_items", 0) > 0 and r.get("box_enabled")
            and r.get("kind_shown") and r.get("boxes", 0) > 0 and r.get("rerun_ok") and r.get("units", 0) > 0
            and r.get("verify", "0/1").split("/")[0] == r.get("verify", "0/1").split("/")[1]),
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_js_region_smoke(M, D2, tmp_path):
    t = json.loads((D2 / "prep_labels.json").read_text(encoding="utf-8"))
    f, v = next((k, v) for k, v in t["files"].items() if v["crop"])
    rp = region_smoke(load_config(), "pick", D2, tmp_path / "p", json.dumps({"file": f, "box": v["crop"]}))
    c = load_config()
    c["llm"]["mock"].update(error_rate=1.0, kinds=["right_low"])
    c["ui"]["fixture_sites"] = ""
    rc = region_smoke(c, "cards", M["d0"], tmp_path / "c")
    c = load_config()
    c["sites"]["resolver_override"] = {"S02": ["human"]}
    views = {sc: [{"bbox": x["bbox"], "kind": x["kind"]} for x in v2["views"]] for sc, v2 in _lab(M["d0"])["sites"]["S02"].items()}
    rb = region_smoke(c, "box", M["d0"], tmp_path / "b", json.dumps(views))
    r = {**rp, **rc, **rb}
    for res in (rp, rc, rb):
        assert "fatal" not in res, res.get("fatal")
        assert res.get("init_ok"), res
    bad = {k: d for k, (d, fn) in REGION_CHECKS.items() if not fn({**r, **(rp if k in ("F21", "F22", "F23") else rc if k in ("F24", "F25") else rb)})}
    assert not bad, (bad, rp, rc, rb)
