"""R11 도면 고르기·범위·처리 가능성(S26): 섞인 폴더(D2 mock)에서 고를 도면·범위를 정하고 같은 결과를 낸다."""
from __future__ import annotations

import json
import shutil
import warnings
from pathlib import Path

import pytest

from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.pipeline import prep as P
from eqtwin.pipeline.session import NoDrawingsError, RunOptions, run_bundle
from eqtwin.pipeline.survey import survey

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture(scope="module")
def d2(tmp_path_factory):
    from mock.messy import write_messy
    r = tmp_path_factory.mktemp("d2")
    return write_messy(r, "m1", 0), write_messy(r, "m2", 2)


@pytest.fixture(scope="module")
def d1(tmp_path_factory):
    from mock.build import write_bundle
    r = tmp_path_factory.mktemp("d1")
    return write_bundle(r, "m1", "d1", 0)


def _truth(b: Path) -> dict:
    return json.loads((b / "prep_labels.json").read_text(encoding="utf-8"))


def test_d2_bundle_shape(d2):
    b = d2[0]
    t = _truth(b)
    names = sorted(p.name for p in b.glob("*.dxf"))
    assert names == sorted(t["files"])
    assert sum(1 for v in t["files"].values() if v["use"]) == 3
    assert {v["feasibility"] for v in t["files"].values()} == {"auto", "needs_region", "hard"}
    assert t["files"]["M1-0000-001.dxf"]["foreign_box"] is not None      # 다른 설비 GA가 붙은 seed
    assert _truth(d2[1])["files"]["M2-0002-001.dxf"]["foreign_box"] is None   # 메모·스케치만 붙은 seed


def test_crop_restores_d1_sheet(d2, d1):
    """다른 설비 GA·메모가 붙은 외형도를 정답 범위로 자르면 D1 외형도와 도형 id·글자·치수가 같다."""
    t = _truth(d2[0])["files"]["M1-0000-001.dxf"]
    mixed = parse_dxf(d2[0] / "M1-0000-001.dxf").ir
    clean = parse_dxf(d1 / "M1-0000-001.dxf").ir
    assert len(mixed.entities) > len(clean.entities)
    cut = P.crop_ir(mixed, t["crop"])
    assert {e.id for e in cut.entities} == {e.id for e in clean.entities}
    assert sorted(x.text for x in cut.texts) == sorted(x.text for x in clean.texts)
    assert len(cut.dimensions) == len(clean.dimensions) and len(cut.tables) == len(clean.tables)


def test_frames_and_title(d2):
    t = _truth(d2[0])["files"]["M1-0000-001.dxf"]
    ir = parse_dxf(d2[0] / "M1-0000-001.dxf").ir
    fr = P.find_frames(ir)
    assert len(fr) == 2
    assert P.iou(fr[0], t["crop"]) > 0.99 and P.iou(fr[1], t["foreign_box"]) > 0.99
    assert P.frame_title(ir, fr[0])["drawing_no"] == "M1-0000-001"
    assert P.frame_title(ir, fr[1])["drawing_no"] == t["foreign_drawing_no"]
    assert P.group_key("M1-0000-001") == "M1-0000" and P.group_key("AB_12_3") == "AB_12"
    assert P.group_key("X-100-7A", r"^(X-\d+)") == "X-100" and P.group_key(None) is None


def test_survey_matches_truth(d2):
    for b in d2:
        t = _truth(b)
        sv = survey(b)
        assert sv["proposed_group"] == t["group"]
        for f in sv["files"]:
            tf = t["files"][f["file"]]
            assert f["selected"] == tf["use"], f["file"]
            assert f["verdict"] == tf["feasibility"], f["file"]
            assert f["reasons"]
            if tf["crop"]:
                assert P.iou(f["crops"][0], tf["crop"]) > 0.99
        assert [s["file"] for s in sv["prep"]["sheets"]] == [s["file"] for s in t["prep"]["sheets"]]
        assert not sv["queue"]


def test_prep_check_errors(tmp_path):
    for bad, msg in (({"sheets": "x"}, "형식"), ({"sheets": [{"file": "../a.dxf"}]}, "경로"),
                     ({"sheets": [{"file": "a.dxf", "crop": [0, 0, 1]}]}, "숫자 4개"),
                     ({"sheets": [{"file": "a.dxf", "crop": [5, 0, 1, 1]}]}, "0 이하"),
                     ({"sheets": [{"file": "a.dxf", "name": "x"}, {"file": "b.dxf", "name": "x"}]}, "같은 이름")):
        with pytest.raises(P.PrepError, match=msg):
            P.check_prep(bad)
    two = P.sources_from_prep(tmp_path, {"sheets": [{"file": "a.dxf", "crop": [0, 0, 1, 1]},
                                                    {"file": "a.dxf", "crop": [2, 0, 3, 1]}]}, check_files=False)
    assert [s.stem for s in two] == ["a_f1", "a_f2"]
    with pytest.raises(P.PrepError, match="폴더에 없음"):
        P.sources_from_prep(tmp_path, {"sheets": [{"file": "a.dxf"}]})


def test_cli_prep_then_pipeline(d2, tmp_path, capsys):
    """prep 명령 → prep.json → pipeline --prep: 정답 유닛 수, 자기 대조 전부, prep 없이 돌린 것보다 낫다."""
    b = d2[1]
    assert main(["prep", str(b), "--out", str(tmp_path / "p"), "--llm", "none"]) == 0
    out = capsys.readouterr().out
    assert "needs_region" in out and "hard" in out and "묶음 제안 M2-0002" in out
    pf = tmp_path / "p" / "prep.json"
    assert json.loads(pf.read_text(encoding="utf-8"))["sheets"]
    rc = main(["pipeline", str(b), "--out", str(tmp_path / "o"), "--llm", "none", "--fixture",
               str(b / "labels.json"), "--prep", str(pf)])
    out = capsys.readouterr().out
    assert rc == 0 and "prep: 고른 도면 2장(범위 지정 1)" in out
    rep = json.loads((tmp_path / "o" / "report.json").read_text(encoding="utf-8"))["summary"]
    spec = json.loads((b / "spec.json").read_text(encoding="utf-8"))
    assert rep["units"] == len(spec["units"]) and rep["verify_ok"] == rep["verify_sheets"] == 2
    assert rep["prep"] == {"sheets": 2, "cropped": 1, "group": "M2-0002"}
    assert (tmp_path / "o" / "prep.json").read_bytes() == pf.read_bytes()
    main(["pipeline", str(b), "--out", str(tmp_path / "n"), "--llm", "none", "--fixture", str(b / "labels.json")])
    capsys.readouterr()
    raw = json.loads((tmp_path / "n" / "report.json").read_text(encoding="utf-8"))["summary"]
    assert raw["verify_ok"] < raw["verify_sheets"]


def test_pipeline_bad_prep(d2, tmp_path, capsys):
    pf = tmp_path / "bad.json"
    pf.write_text(json.dumps({"version": 1, "sheets": [{"file": "NOPE.dxf"}]}), encoding="utf-8")
    assert main(["pipeline", str(d2[0]), "--out", str(tmp_path / "o"), "--prep", str(pf)]) == 1
    assert "폴더에 없음" in capsys.readouterr().out
    with pytest.raises(NoDrawingsError) as ei:
        run_bundle(d2[0], load_config(None), RunOptions(llm="none", prep=str(pf)))
    assert ei.value.code == "PREP_INVALID"
    pf.write_text(json.dumps({"version": 1, "sheets": []}), encoding="utf-8")
    with pytest.raises(NoDrawingsError) as ei:
        run_bundle(d2[0], load_config(None), RunOptions(llm="none", prep=str(pf)))
    assert ei.value.code == "PREP_EMPTY"


def test_s26_rule_cases():
    from eqtwin.sites.base import SiteInput
    from eqtwin.sites.registry import SiteRegistry
    from eqtwin.sites.rules.sheet_rules import s26_feasibility
    site = SiteRegistry.load().get("S26")

    def run(**st):
        base = {"geom_entities": 200, "texts": 30, "dimensions": 10, "n_frames": 1, "outside_ratio": 0.0,
                "frames": [{"bbox": [0, 0, 10, 10], "geom_entities": 200, "drawing_no": "A-1"}]}
        base.update(st)
        return s26_feasibility(site, SiteInput(site_id="S26", scope_id="sheet:x", context={"stats": base}))

    assert run().output["verdict"] == "auto" and run().confidence >= 0.8
    assert run(geom_entities=5).output["verdict"] == "hard"
    p = run(outside_ratio=0.2)
    assert p.output["verdict"] == "needs_region" and p.output["regions"] == [(0, 0, 10, 10)]
    p = run(n_frames=0, frames=[])
    assert p.output["verdict"] == "auto" and p.confidence < 0.8          # 도곽 없음 → LLM·사람 확인


def test_workbench_survey_queue_and_prep(d2, tmp_path):
    """도곽 없는 도면은 사람 확인 → 작업대에서 판정 저장 → 고르기 저장 → 열기에 그대로 적용(= CLI --prep)."""
    import ezdxf
    from eqtwin.ui.workbench import Workbench, WorkbenchError
    src = tmp_path / "eq"
    shutil.copytree(d2[1], src)
    doc = ezdxf.readfile(src / "M2-0002-002.dxf")
    for e in list(doc.modelspace().query("LWPOLYLINE")):
        if e.closed and len(e) == 4:
            doc.modelspace().delete_entity(e)       # 도곽(닫힌 사각형)을 지움
    doc.saveas(src / "M2-0002-002.dxf")
    cfg = load_config(None)
    wb = Workbench(cfg, tmp_path / "ui")
    sv = wb.survey(src)
    q = [x["key"] for x in sv["queue"]]
    assert "S26|sheet:M2-0002-002" in q
    row = next(f for f in sv["files"] if f["file"] == "M2-0002-002.dxf")
    assert row["queued"] and row["by"] == "rule(임시)"
    sv = wb.survey_answer(src, "S26|sheet:M2-0002-002", {"verdict": "auto", "reasons": ["사람 확인: 단독 도면"]})
    row = next(f for f in sv["files"] if f["file"] == "M2-0002-002.dxf")
    assert not row["queued"] and row["by"] == "human" and row["selected"]
    with pytest.raises(WorkbenchError, match="판정 형식"):
        wb.survey_answer(src, "S26|sheet:M2-0002-002", {"verdict": "maybe"})
    with pytest.raises(WorkbenchError, match="고른 도면이 없음"):
        wb.save_prep(src, {"version": 1, "sheets": []})
    with pytest.raises(WorkbenchError, match="폴더에 없음"):
        wb.save_prep(src, {"version": 1, "sheets": [{"file": "ZZ.dxf"}]})
    r = wb.save_prep(src, sv["prep"])
    assert r["sheets"] == 2 and r["cropped"] == 1
    assert wb.survey(src)["saved_prep"] == sv["prep"]
    png = wb.thumb(src, "M2-0002-001.dxf", sv["prep"]["sheets"][0]["crop"] or None, px=200)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    st = wb.open(src, RunOptions(llm="none", fixture=str(src / "labels.json")))
    assert st["summary"]["prep"]["sheets"] == 2
    assert st["summary"]["verify_ok"] == st["summary"]["verify_sheets"] == 2
    # 같은 prep으로 CLI → 같은 명세
    assert main(["pipeline", str(src), "--out", str(tmp_path / "cli"), "--llm", "none", "--fixture",
                 str(src / "labels.json"), "--prep", str(tmp_path / "ui" / "eq" / "prep.json")]) == 0
    assert (tmp_path / "cli" / "spec.json").read_bytes() == (tmp_path / "ui" / "eq" / "spec.json").read_bytes()
    st = wb.open(src, RunOptions(llm="none", fixture=str(src / "labels.json")), use_prep=False)
    assert "prep" not in st["summary"]
    wb.clear_prep(src)
    assert wb.survey(src)["saved_prep"] is None


def test_api_routes(d2, tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    c = TestClient(create_app({**load_config(None), "agent": {**(load_config(None).get("agent") or {}), "mode": "sites"}}, tmp_path / "ui"))
    r = c.post("/api/survey", json={"path": str(d2[0]), "llm": "none"})
    assert r.status_code == 200 and r.json()["counts"]["selected"] == 3
    prep = r.json()["prep"]
    assert c.post("/api/prep", json={"path": str(d2[0]), "prep": prep}).json()["cropped"] == 1
    assert c.get("/api/thumb.png", params={"path": str(d2[0]), "file": "M1-0000-900.dxf"}).headers[
        "content-type"] == "image/png"
    assert c.get("/api/thumb.png", params={"path": str(d2[0]), "file": "x.dxf", "box": "1,2"}).status_code == 400
    assert c.get("/api/thumb.png", params={"path": str(d2[0]), "file": "../x.dxf"}).status_code == 400
    assert c.post("/api/prep/clear", json={"path": str(d2[0])}).json() == {"cleared": True}


def test_batch_prep_auto(d2, tmp_path, capsys):
    """batch --prep auto: 설비마다 조사 → 제안 prep으로 실행. 섞인 폴더에서도 대조 전부 통과."""
    root = tmp_path / "root"
    for b in d2:
        shutil.copytree(b, root / b.name)
    rc = main(["batch", str(root), "--out", str(tmp_path / "out"), "--llm", "none", "--fixture", "auto",
               "--prep", "auto", "--export", str(tmp_path / "exp")])
    out = capsys.readouterr().out
    assert rc == 0 and "도면 조사: 3/5장 고름, 범위 1, 어려움 1" in out
    bj = json.loads((tmp_path / "out" / "batch.json").read_text(encoding="utf-8"))
    assert bj["run"]["prep_auto"] is True
    for it in bj["items"]:
        assert it["codes"] == ["OK"], it["codes"]
        assert it["summary"]["verify_ok"] == it["summary"]["verify_sheets"]
        assert (tmp_path / "out" / it["name"] / "prep.json").exists()
