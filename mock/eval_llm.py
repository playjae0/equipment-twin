"""R6 LLM 통로 측정 (mock-llm-1.0).

A 왕복: 프롬프트가 있는 19자리 전부를 LLM resolver만으로 푼다(MockClient 오류 0, 정답 oracle).
   mock 묶음에 정답이 있는 16자리는 40묶음 전체, 정답이 없는 S22·S23·S25는 합성 입력으로.
B 오류 주입: 같은 16자리를 오류 비율 r(기본 0.2)의 MockClient로 푼다. 첫 응답 오류 종류별로 최종 결과
   (재요청으로 회복 / 사람 확인 큐 / 틀린 값 채택)를 센다.
C 기록·replay: 전체 통로(규칙 + LLM 자리 S08·S20, 오류 0.2)를 기록하며 돌린 뒤, 기록만으로 다시 돌려
   명세·호출 기록·사람 확인 큐가 원 실행과 같은지 비교한다.

MockClient oracle은 '입력의 id 체계로 쓴 정답'이다. S03(뷰 간 대응)은 정답 레이블이 유닛 키로 되어 있어
입력의 형상 묶음 id로 바꿔 준다(bbox IoU 최대).
"""
from __future__ import annotations

import json
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from eqtwin.llm import MockClient, RecordingClient, ReplayClient, build_resolver
from eqtwin.pipeline import context as C
from eqtwin.sites.base import SiteInput
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import SiteRegistry
from mock.eval_sites import _score, load_bundle, single_site

EVAL_VERSION = "mock-llm-1.0"
LABELED_LLM_SITES = ["S01", "S02", "S03", "S05", "S06", "S07", "S08", "S09", "S10", "S11", "S13", "S14",
                     "S15", "S19", "S20", "S21"]
SYNTH_SITES = ["S22", "S23", "S25"]
CFG = {"llm": {"max_retries": 2, "images": {"enabled": True, "max_px": 800}}}


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def oracle_for(bundle: Path) -> Dict[Tuple[str, str], dict]:
    lab, b = load_bundle(bundle)
    board = C.Board.from_labels(lab["sites"])
    out = {(s, sc): v for s, d in lab["sites"].items() for sc, v in d.items()}
    for sd in b.sheets:
        sc = sd.scope
        truth = lab["sites"].get("S03", {}).get(sc)
        if truth is None:
            continue
        groups = C.ctx_s03(sd, board)["view_groups"]
        tb = {(v, u["unit_key"]): bb for u in lab["sites"]["S07"][sc]["units"] for v, bb in u["view_bbox"].items()}

        def gid(view, key):
            bb = tb.get((view, key))
            cands = groups.get(view, [])
            if bb is None or not cands:
                return key
            return max(cands, key=lambda g: _iou(g["bbox"], bb))["gid"]
        out[("S03", sc)] = {"pairs": [{"view_a": p["view_a"], "group_a": gid(p["view_a"], p["group_a"]),
                                       "view_b": p["view_b"], "group_b": gid(p["view_b"], p["group_b"])}
                                      for p in truth["pairs"]]}
    return out


class SwitchOracle:
    """묶음마다 정답표를 바꿔 끼우는 oracle (클라이언트·resolver는 한 번만 만든다)."""

    def __init__(self):
        self.table: Dict[Tuple[str, str], dict] = {}

    def __call__(self, site: str, scope: str) -> Optional[dict]:
        return self.table.get((site, scope))


def _bundles(root: Path) -> List[Path]:
    return sorted(p for p in root.iterdir() if (p / "labels.json").exists())


# ---- A·B: 자리별 LLM 단독 -------------------------------------------------------------
def llm_single(root: Path, error_rate: float, seed: int = 0, sites: Optional[List[str]] = None,
               bundles: Optional[List[Path]] = None) -> dict:
    sites = sites or LABELED_LLM_SITES
    reg = SiteRegistry.load()
    oracle = SwitchOracle()
    client = MockClient(oracle, error_rate=error_rate, seed=seed)
    res = build_resolver(CFG, client, reg)
    runner = SiteRunner(reg, {"llm": res}, overrides={s: ["llm"] for s in sites})
    items: List[dict] = []
    t0 = time.time()
    for b in bundles or _bundles(root):
        oracle.table = oracle_for(b)
        n0 = len(res.trace)
        r = single_site(b, runner, sites)
        tr = {(t["site"], t["scope"]): t for t in res.trace[n0:]}
        for site, lst in r.items():
            for i in lst:
                t = tr.get((site, i["scope"]), {})
                items.append({"bundle": b.name, "site": site, "scope": i["scope"], "score": i["score"],
                              "accepted": i["accepted"], "error": i["error"], "attempts": t.get("attempts", 0),
                              "outcome": t.get("outcome"), "kinds": t.get("kinds", [])})
    return {"items": items, "seconds": round(time.time() - t0, 1)}


def classify(i: dict) -> str:
    if i["accepted"] and i["score"] >= 1.0 - 1e-9:
        return "accepted_correct"
    if i["accepted"]:
        return "accepted_wrong"
    return "to_human"


def summarize(items: List[dict]) -> dict:
    by_site: Dict[str, Counter] = {}
    first: Dict[str, Counter] = {}
    for i in items:
        c = classify(i)
        by_site.setdefault(i["site"], Counter())[c] += 1
        k0 = i["kinds"][0] if i["kinds"] else "none"
        first.setdefault(k0, Counter())[c] += 1
    tot = Counter(classify(i) for i in items)
    n = len(items)
    err_first = [i for i in items if i["kinds"] and i["kinds"][0] != "ok"]
    # 최종 응답이 틀린 값인 경우(형식 오류는 재요청으로 넘어감): 마지막 kind가 wrong_*
    wrong_final = [i for i in items if i["kinds"] and i["kinds"][-1] in ("wrong_low", "wrong_high")]
    fmt_first = [i for i in items if i["kinds"] and i["kinds"][0] in ("format", "schema")]
    return {
        "n": n, "totals": dict(tot),
        "accepted_correct_rate": round(tot["accepted_correct"] / n, 4) if n else None,
        "first_response_error": len(err_first),
        "format_or_schema_first": len(fmt_first),
        "recovered_by_retry": sum(1 for i in fmt_first if classify(i) == "accepted_correct"),
        "wrong_value_final": len(wrong_final),
        "wrong_value_to_human": sum(1 for i in wrong_final if classify(i) == "to_human"),
        "wrong_value_accepted": sum(1 for i in wrong_final if classify(i) == "accepted_wrong"),
        "wrong_value_harmless": sum(1 for i in wrong_final if classify(i) == "accepted_correct"),
        "error_to_human_rate": round(sum(1 for i in err_first if classify(i) == "to_human") / len(err_first), 4)
        if err_first else None,
        "by_first_kind": {k: dict(v) for k, v in sorted(first.items())},
        "by_site": {k: dict(v) for k, v in sorted(by_site.items())},
        "max_attempts": max((i["attempts"] for i in items), default=0),
    }


# ---- A: 정답이 없는 자리(S22·S23·S25) 합성 왕복 -------------------------------------------
def synth_cases() -> List[Tuple[str, str, dict, dict]]:
    box = {"kind": "box", "params": {"size": [200.0, 200.0, 200.0]}}
    spec = {"equipment": {"id": "EQ", "name": "SYNTH"},
            "units": [{"id": "U01", "name": "BASE FRAME", "shape": box},
                      {"id": "U02", "name": "X AXIS", "parent": "U01", "attach": {"pos": [1200.0, 0.0, 500.0]},
                       "shape": box},
                      {"id": "U03", "name": "GRIPPER", "parent": "U02", "shape": box}]}
    report = {"ok": False, "defect": 1.2, "sheets": [{"sheet": "M1-0000-001", "root_unit": None, "ok": False}],
              "flags": [{"sheet": "M1-0000-001", "view": "V1", "view_kind": "front", "key": "U02",
                         "status": "mismatch", "iou": 0.62, "dc_mm": 120.0, "dsize_mm": 0.0,
                         "d_lo": {"X": 120.0, "Z": 0.0}, "d_hi": {"X": 120.0, "Z": 0.0}}],
              "units": {"U02": {"d_center": {"X": 120.0, "Z": 0.0}, "d_size": {"X": 0.0, "Z": 0.0}}},
              "missing_in": {}, "extra_in": {}, "ok_in": {"U01": ["M1-0000-001"]},
              "spec_units": ["U01", "U02", "U03"]}
    s22 = {"causes": [{"type": "position", "unit": "U02",
                       "evidence": ["front 뷰 중심 X 120 mm 차이, 크기 차 0"], "note": ""}]}
    s23 = {"patch": [{"op": "replace", "path": "/units/U02/attach/pos", "value": [1320.0, 0.0, 500.0]}],
           "rationale": "U02 X 위치를 120 mm 옮긴다"}
    tags = [{"tag": "X_POS", "address": "D100"}, {"tag": "GRIP_CLOSE", "address": "M20"},
            {"tag": "LINE_ALARM", "address": "M99"}]
    s25 = {"mappings": [{"tag": "X_POS", "unit": "U02", "role": "position"},
                        {"tag": "GRIP_CLOSE", "unit": "U03", "role": "state"},
                        {"tag": "LINE_ALARM", "unit": None, "role": "alarm"}]}
    causes = s22["causes"]
    return [("S22", "eq:EQ", {"compare_report": report, "spec": spec}, s22),
            ("S23", "eq:EQ", {"causes": causes, "spec": spec, "compare_report": report}, s23),
            ("S25", "eq:EQ", {"tags": tags, "spec": spec}, s25)]


def synth_roundtrip(error_rate: float = 0.0, seed: int = 0) -> List[dict]:
    reg = SiteRegistry.load()
    cases = synth_cases()
    table = {(s, sc): out for s, sc, _, out in cases}
    client = MockClient(lambda s, sc: table.get((s, sc)), error_rate=error_rate, seed=seed)
    res = build_resolver(CFG, client, reg)
    runner = SiteRunner(reg, {"llm": res}, overrides={s: ["llm"] for s in SYNTH_SITES})
    rows = []
    for s, sc, ctx, truth in cases:
        d = runner.run(SiteInput(site_id=s, scope_id=sc, context=ctx))
        out = d.output.model_dump(mode="json") if d.accepted else None
        want = reg.output_model(s).model_validate(truth).model_dump(mode="json")
        rows.append({"site": s, "scope": sc, "accepted": d.accepted, "score": 1.0 if out == want else 0.0,
                     "error": "", "attempts": res.trace[-1]["attempts"], "outcome": res.trace[-1]["outcome"],
                     "kinds": res.trace[-1]["kinds"]})
    return rows


# ---- C: 기록 → replay -------------------------------------------------------------------
def _calls_view(calls) -> List[dict]:
    return [{k: v for k, v in c.model_dump(mode="json").items() if k != "ts"} for c in calls]


def _pipeline(bundle: Path, client) -> dict:
    from eqtwin.pipeline.run import Pipeline, default_runner
    lab = json.loads((bundle / "labels.json").read_text(encoding="utf-8"))
    res_llm = build_resolver(CFG, client)
    res = Pipeline(default_runner(llm=res_llm)).run([bundle / sh["file"] for sh in lab["sheets"]])
    return {"spec": res.spec.model_dump(mode="json") if res.spec is not None else None,
            "calls": _calls_view(res.runner.log.calls),
            "queue": sorted(res.runner.queue.items), "summary": res.summary(), "trace": res_llm.trace,
            "result": res}


def record_replay(root: Path, error_rate: float = 0.2, seed: int = 0, bundles: Optional[List[Path]] = None) -> dict:
    from mock.eval_sites import RULE_SITES
    t0 = time.time()
    rows = []
    with tempfile.TemporaryDirectory() as d:
        for b in bundles or _bundles(root):
            log = Path(d) / f"{b.name}.jsonl"
            oracle = SwitchOracle()
            oracle.table = oracle_for(b)
            a = _pipeline(b, RecordingClient(MockClient(oracle, error_rate=error_rate, seed=seed), log))
            rp = ReplayClient(log)
            r = _pipeline(b, rp)
            same = {"spec": a["spec"] == r["spec"], "calls": a["calls"] == r["calls"], "queue": a["queue"] == r["queue"]}
            lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
            llm_acc = []
            for s in ("S08", "S20"):
                for sc, truth in lab["sites"].get(s, {}).items():
                    llm_acc.append(_score(s, a["result"].board.get(s, sc), truth, {}, lab, sc))
            n_llm = sum(1 for c in a["calls"] if c["resolver"] == "llm")
            rows.append({"bundle": b.name, "identical": all(same.values()), "same": same,
                         "llm_calls": n_llm, "llm_requests": sum(1 for _ in log.open(encoding="utf-8")),
                         "replay_misses": len(rp.misses), "llm_site_accuracy": round(sum(llm_acc) / len(llm_acc), 4),
                         "human_queue": a["summary"]["human_queue"], "units": a["summary"]["units"],
                         "verify_ok": a["summary"]["verify_ok"], "verify_sheets": a["summary"]["verify_sheets"],
                         "error": a["summary"]["error"]})
    return {"bundles": len(rows), "identical": sum(r["identical"] for r in rows),
            "replay_misses": sum(r["replay_misses"] for r in rows),
            "llm_requests": sum(r["llm_requests"] for r in rows),
            "completed": sum(1 for r in rows if r["error"] is None and r["units"] > 0),
            "llm_site_accuracy": round(sum(r["llm_site_accuracy"] for r in rows) / len(rows), 4) if rows else None,
            "human_queue": sum(r["human_queue"] for r in rows),
            "seconds": round(time.time() - t0, 1), "rows": rows}


def run(root: Path, error_rate: float = 0.2, seed: int = 0) -> dict:
    a_items = llm_single(root, 0.0, seed)
    a_syn = synth_roundtrip(0.0, seed)
    a_all = a_items["items"] + a_syn
    rt = {}
    for i in a_all:
        r = rt.setdefault(i["site"], {"n": 0, "ok": 0, "accepted": 0, "correct": 0})
        r["n"] += 1
        r["ok"] += i["outcome"] == "ok"
        r["accepted"] += bool(i["accepted"])
        r["correct"] += i["score"] >= 1.0 - 1e-9
    b_items = llm_single(root, error_rate, seed)
    b_syn = synth_roundtrip(error_rate, seed)
    c = record_replay(root, error_rate, seed)
    roundtrip_ok = all(r["ok"] == r["n"] == r["accepted"] == r["correct"] for r in rt.values())
    return {"version": EVAL_VERSION, "error_rate": error_rate, "seed": seed,
            "A_roundtrip": {"sites": len(rt), "all_ok": roundtrip_ok, "by_site": rt, "seconds": a_items["seconds"]},
            "B_error_injection": {**summarize(b_items["items"] + b_syn), "seconds": b_items["seconds"]},
            "C_record_replay": c}
