"""R21 agent-bench: 여러 설비 폴더 무개입 실행 → bench.json(사내 보관) → 반출 요약(숫자·코드만, 누출 검사).

밖에서는 대본 작업자(--llm script)로 통로만 확인한다. 품질 판정은 사내 LLM 숫자(D-118).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from eqtwin.agent.bench import BENCH_FILE, SUMMARY_JSON, SUMMARY_MD, build_summary, check_summary
from eqtwin.cli import main
from mock.agent_script import make_sets


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    r = tmp_path_factory.mktemp("bench_sets")
    sets = make_sets(r, quick=True)
    for v in sets.values():
        (v["dir"] / "truth.json").write_text(json.dumps(v["truth"], ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(r / "_bundles")
    # 사람 지시·유닛 기대값(설비 폴더마다 선택)
    asm = next(v for v in sets.values() if v["kind"] == "assembly")["dir"]
    (asm / "instr.txt").write_text("# 주석은 무시\n비밀프로젝트X 유닛은 부품표 이름으로\n", encoding="utf-8")
    part = next(v for v in sets.values() if v["kind"] == "part")["dir"]
    (part / "expect.json").write_text(json.dumps({"units": 2}), encoding="utf-8")
    # 실패 설비: 도면 없음, 정답(truth) 없는 도면
    (r / "zz_empty").mkdir()
    nd = r / "zz_no_truth"
    nd.mkdir()
    for p in part.glob("*.dxf"):
        shutil.copy(p, nd / p.name)
    return r


@pytest.fixture(scope="module")
def bench(root, tmp_path_factory):
    out = tmp_path_factory.mktemp("bench_out")
    rc = main(["agent-bench", str(root), "--llm", "script", "--out", str(out / "b"), "--export", str(out / "x")])
    return rc, out


def test_bench_runs_and_counts(bench):
    rc, out = bench
    assert rc == 0
    rep = json.loads((out / "b" / BENCH_FILE).read_text(encoding="utf-8"))
    items = {Path(it["src"]).name: it for it in rep["items"]}
    assert len(items) == 5
    ok = [it for n, it in items.items() if not n.startswith("zz_")]
    assert all(it["codes"] == ["done"] and it["result"]["pass"] and it["result"]["stage"] == 5 for it in ok)
    assert items["zz_empty"]["codes"] == ["NO_DRAWINGS"] and items["zz_empty"]["result"] is None
    assert items["zz_no_truth"]["codes"] == ["LLM_SETUP"]
    asm = next(it for n, it in items.items() if n.startswith("assembly"))
    assert asm["instructions_given"] == 1
    part = next(it for n, it in items.items() if n.startswith("part"))
    assert part["result"]["units_expected"] == 2 and part["result"]["units_diff"] == -1
    a = rep["aggregate"]
    assert a["equipment"] == 5 and a["ran"] == 3 and a["pass"] == 3 and a["done"] == 3
    assert a["stage_hist"]["s5"] == 3 and a["reached"]["s3"] == 3
    assert a["no_instruction"] == {"n": 2, "pass": 2, "stage_mean": 5}
    assert a["instructions_total"] == 1 and a["units_abs_diff_mean"] == 1
    assert a["by_code"] == {"LLM_SETUP": 1, "NO_DRAWINGS": 1, "done": 3}
    assert a["llm_calls"] > 0 and a["format_error_rate"] == 0 and a["tool_error_rate"] == 0
    # 설비마다 agent 명령과 같은 파일
    e = out / "b" / asm["alias"]
    for f in ("agent/trace.jsonl", "agent/result.json", "agent/report.txt", "spec.json", "model.glb", "llm/calls.jsonl"):
        assert (e / f).exists(), f


def test_export_numbers_only(bench, root):
    rc, out = bench
    s = json.loads((out / "x" / SUMMARY_JSON).read_text(encoding="utf-8"))
    assert check_summary(s) == []
    text = (out / "x" / SUMMARY_JSON).read_text(encoding="utf-8") + (out / "x" / SUMMARY_MD).read_text(encoding="utf-8")
    # 폴더·도면 이름, 지시 글, 경로, 보고 글이 없다
    for bad in ["비밀프로젝트X", "zz_", "assembly_", "part_", "layout_", str(root), "M1-", "truth", "calls.jsonl", ":\\"]:
        assert bad not in text, bad
    assert [e["id"] for e in s["equipment"]] == ["E001", "E002", "E003", "E004", "E005"]
    assert s["aggregate"]["pass"] == 3 and s["run"]["llm_client"] == "script"


def test_export_summary_detects_bench(bench, tmp_path):
    rc, out = bench
    assert main(["export-summary", str(out / "b"), "--out", str(tmp_path / "e")]) == 0
    assert (tmp_path / "e" / SUMMARY_JSON).exists()
    assert main(["export-summary", str(tmp_path / "nothing")]) == 1


def test_check_summary_catches_leaks(bench):
    rc, out = bench
    rep = json.loads((out / "b" / BENCH_FILE).read_text(encoding="utf-8"))
    s = build_summary(rep)
    s["equipment"][0]["note"] = "x"
    s["equipment"][1]["codes"].append("C:/drawings/A-100.dxf")
    s["aggregate"]["coords"] = [1.0, 2.0]
    bad = check_summary(s)
    assert any("note" in b for b in bad) and any("A-100" in b for b in bad) and any("coords" in b for b in bad)
    # 반출 요약은 bench.json의 이상한 값을 옮기지 않는다
    rep["items"][0]["codes"].append("도면 A-100")
    rep["items"][0]["result"]["tools"]["rm -rf"] = 1
    rep["run"]["llm_client"] = "http://10.0.0.1/v1"
    s2 = build_summary(rep)
    assert check_summary(s2) == [] and s2["run"]["llm_client"] == "none"


def test_bench_faults_give_up(root, tmp_path):
    rc = main(["agent-bench", str(root), "--llm", "script", "--faults", "give_up", "--only",
               ",".join(p.name for p in root.iterdir() if p.name.startswith(("part", "layout"))), "--out", str(tmp_path / "b")])
    assert rc == 0
    rep = json.loads((tmp_path / "b" / BENCH_FILE).read_text(encoding="utf-8"))
    assert rep["aggregate"]["by_code"] == {"give_up": 2} and rep["aggregate"]["pass"] == 0
    assert all((tmp_path / "b" / it["alias"] / "agent" / "report.txt").exists() for it in rep["items"])


def test_bench_rejects_bad_llm(root, tmp_path):
    assert main(["agent-bench", str(root), "--out", str(tmp_path / "n")]) == 1          # 기본 설정 llm none
    assert main(["agent-bench", str(tmp_path / "없음"), "--llm", "script"]) == 1


def test_config_only_from_probe(root, tmp_path):
    """완료 기준: 사내 첫 실행은 probe 권장값을 inhouse.yaml에 붙여 넣는 설정 변경만으로 돈다.

    inhouse.example.yaml 복사 → llm-probe(mock) 권장 agent: 절 붙여 넣기 → 설정에 반영 → agent-bench가 그 설정으로 끝까지.
    """
    import yaml

    from eqtwin.config import ROOT, load_config
    pr = tmp_path / "probe"
    assert main(["llm-probe", "--llm", "mock", "--quick", "--out", str(pr)]) == 0
    rec = (pr / "probe_recommend.yaml").read_text(encoding="utf-8")
    inh = tmp_path / "inhouse.yaml"
    inh.write_text((ROOT / "config" / "inhouse.example.yaml").read_text(encoding="utf-8") + "\n" + rec,
                   encoding="utf-8")
    want = yaml.safe_load(rec)["agent"]
    cfg = load_config(inh)
    for k, v in want.items():
        assert cfg["agent"][k] == v, k
    assert cfg["agent"]["mode"] == "flow" and cfg["agent"]["verify_pass"] == 0.9  # 기본값은 남음(R24부터 mode 기본 flow)
    out = tmp_path / "b"
    one = next(p.name for p in sorted(root.iterdir()) if p.name.startswith("part_"))
    assert main(["--config", str(inh), "agent-bench", str(root), "--llm", "script", "--only", one,
                 "--out", str(out)]) == 0
    b = json.loads((out / BENCH_FILE).read_text(encoding="utf-8"))
    assert b["aggregate"]["done"] == 1
    assert b["run"]["agent"]["image_px"] == want["image_px"]
