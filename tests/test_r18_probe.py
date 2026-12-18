"""R18 사내 LLM 성능 점검(llm-probe)."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.llm import LLMError, MockClient
from eqtwin.llm.probe import (ITEMS, build_cases, check_exportable, contiguous_max, error_code, iou, norm_box,
                              oracle_for, recommend, run_probe, score_dims, score_views)


@pytest.fixture(scope="module")
def quick_cases(tmp_path_factory):
    from mock.probe_sheets import make_flow_sheets, make_sheets
    return build_cases(tmp_path_factory.mktemp("w"), quick=True, sheets_fn=make_sheets, flow_fn=make_flow_sheets)


def test_quick_mock_all_right(quick_cases, tmp_path):
    client = MockClient(oracle_for(quick_cases))
    res = run_probe(client, quick_cases, tmp_path, quick=True, client_kind="mock", version="t", log=lambda s: None)
    it = res["items"]
    assert set(it) == set(ITEMS) | {"latency"}
    assert it["json"]["first_pass"] == 1.0 and it["json"]["exact"] == 1.0
    assert it["sheet_type"]["acc"] == 1.0 and set(it["sheet_type"]["by_type"]) == {"ga", "assembly", "part", "layout",
                                                                                     "excluded"}
    for v in it["views"]["by_px"].values():
        assert v["iou_median"] == 1.0 and v["count_acc"] == 1.0
    assert it["dims"]["recall"] == 1.0 and it["dims"]["n_values"] > 5
    assert it["context"]["max_ok_chars"] == 32000
    assert (tmp_path / "probe.json").exists() and (tmp_path / "probe_recommend.yaml").exists()
    saved = json.loads((tmp_path / "probe.json").read_text(encoding="utf-8"))
    assert saved["format"] == "eqtwin-probe/1" and check_exportable(saved) == []
    assert "agent:" in (tmp_path / "probe_recommend.yaml").read_text(encoding="utf-8")


def test_retry_path_and_replay(tmp_path):
    rc = main(["llm-probe", "--llm", "mock", "--quick", "--out", str(tmp_path / "a"), "--mock-error-rate", "0.4"])
    assert rc == 0
    a = json.loads((tmp_path / "a" / "probe.json").read_text(encoding="utf-8"))
    j = a["items"]["json"]
    assert j["first_pass"] < 1.0 <= j["after_retry"] + 1e-9 or j["after_retry"] >= j["first_pass"]
    assert any(c["attempts"] > 1 for c in a["cases"])
    rc = main(["llm-probe", "--replay", str(tmp_path / "a" / "llm" / "calls.jsonl"), "--quick",
               "--out", str(tmp_path / "b")])
    assert rc == 0
    b = json.loads((tmp_path / "b" / "probe.json").read_text(encoding="utf-8"))
    assert a["items"] == b["items"] and a["recommend"] == b["recommend"]


def test_none_client_fails(tmp_path, capsys):
    assert main(["llm-probe", "--out", str(tmp_path)]) == 1
    assert "none" in capsys.readouterr().out


def test_errors_recorded(quick_cases, tmp_path):
    class Down:
        name = "down"

        def complete(self, req):
            raise LLMError("HTTP 413: too large")
    res = run_probe(Down(), quick_cases[:3], tmp_path, client_kind="openai", log=lambda s: None)
    assert res["items"]["latency"]["errors"] == {"http_413": 3}
    assert all(c["error"] == "http_413" and not c["final_ok"] for c in res["cases"])
    assert error_code(LLMError("ReadTimeout: timed out")) == "timeout"


def test_norm_box_and_scores():
    lim = (0.0, 0.0, 200.0, 100.0)
    assert norm_box([0, 50, 100, 100], lim) == [0.0, 0.0, 0.5, 0.5]
    assert iou([0, 0, 1, 1], [0, 0, 1, 1]) == 1.0 and iou([0, 0, 1, 1], [2, 2, 3, 3]) == 0.0
    t = {"views": [{"kind": "front", "box": [0, 0, 0.5, 0.5]}, {"kind": "top", "box": [0.5, 0.5, 1, 1]}]}
    s = score_views({"views": [{"kind": "front", "box": [0, 0, 0.5, 0.5]}]}, t)
    assert s["count_ok"] == 0.0 and s["iou_min"] == 0.0 and s["kind_acc"] == 0.5
    d = score_dims({"values": [100, "200.2", "x", 300]}, {"values": [100.0, 200.0, 400.0]})
    assert d["recall"] == pytest.approx(2 / 3) and d["precision"] == pytest.approx(2 / 3)


def test_recommend_contiguous():
    assert contiguous_max({1: True, 2: False, 4: True}) == 1
    items = {"json": {"first_pass": 0.97, "after_retry": 1.0,
                      "by_depth": {"1": {"exact": 1.0}, "2": {"exact": 0.5}, "3": {"exact": 1.0}}},
             "views": {"by_px": {"768": {"iou_median": 0.4, "count_acc": 1.0, "kind_acc": 1.0, "iou_min": 0.1},
                                 "1600": {"iou_median": 0.7, "count_acc": 1.0, "kind_acc": 1.0, "iou_min": 0.2}}},
             "images": {"by_n": {"1": {"all_ok": 1.0}, "2": {"all_ok": 0.0}, "4": {"all_ok": 1.0}}},
             "context": {"max_ok_chars": 64000},
             "sheet_type": {"acc": 0.9},
             "dims": {"recall": 0.5, "precision": 0.9},
             "latency": {"p90": 12.0}}
    rec, why = recommend(items)
    assert rec["format_retries"] == 1 and rec["args_depth"] == 1 and rec["image_px"] == 1600
    assert rec["max_images"] == 1 and rec["context_chars"] == 44000 and rec["vision"] == "strong"
    assert rec["dims_from"] == "entities" and rec["max_minutes"] == 21   # ceil(12 s × 80단계 × 1.3 / 60)
    assert set(why) == set(rec)


def test_exportable_rejects_text():
    assert check_exportable({"a": 1, "b": "ok_code", "c": [0.5, None, True]}) == []
    assert check_exportable({"note": "도면 제목 GANTRY TRANSFER"}) == ["$.note"]


def test_layout_and_part_mocks():
    from mock.build import check_bundle, write_bundle
    from mock.layout import layout_sheet
    a, ta = layout_sheet(3)
    b, _ = layout_sheet(3)
    assert a == b and ta["sheet_type"] == "layout" and len(ta["equipment"]) >= 3
    with tempfile.TemporaryDirectory() as d:
        for s in range(4):
            r = check_bundle(write_bundle(Path(d), "m4", "d0", s))
            assert r["ok"], r["errors"]


def test_agent_config_block():
    a = load_config(None)["agent"]
    for k in ("mode", "image_px", "max_images", "context_chars", "format_retries", "args_depth", "max_steps",
              "max_minutes", "verify_pass", "vision", "dims_from"):
        assert k in a
