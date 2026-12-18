"""G2 채점(문서 08 10.2): 외부 모델이 LLM 자리(S1 영역 라벨·S2 계획·S6 수정)를 맡았을 때 단계별·연쇄 점수.

흐름:
  prep  : 세트 A에서 DXF만 work/dxf 로 복사(정답 파일 없음). 모델 역할은 이 폴더와 요청 파일만 본다.
  step  : 한 장을 exchange 클라이언트로 실행. 답 대기면 요청 파일 경로를 찍고 멈춤, 답을 쓰고 다시 step.
          연쇄 실행(work/chain/<장>)이 끝나면, S1 라벨이 정답과 다를 때만 정답 영역으로 S2 단독 실행(work/std/<장>).
  rule  : LLM 없이 규칙 기준선(규칙 라벨 + 후보 대조 1위)
  score : 정답(truth.json·truth.glb)과 대조해 단계별 점수 → g2.json

점수 정의:
  S1  상자 IoU(정답 뷰마다 같은 이름의 예측 영역), 라벨 정확도(정답 뷰·도곽 중 종류·뷰 이름이 맞은 비율), 자동 확정 비율
  S2  (앞 단계를 정답으로 고정한 입력) 형상 종류 엄격(정답 종류와 같음)·동등(정답 종류 또는 결과 부피 IoU ≥ 0.98),
      축, 특징 재현율·정밀도(빈 곳 = 구멍·속빔이 가리킨 원 번호, 모따기 = 위치), 치수 참조(D#로 준 값이 정답 계획의 같은 값)
  S3  파라미터 근거 100%, S4 생성 성공, S5 틀린 통과(검증 통과인데 IoU < 0.95) 0
  연쇄  부피 IoU 중앙·최소, 장당 호출 ≤ 4, 토큰 기록
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import shutil
import statistics as stats
import sys
from pathlib import Path
from typing import Dict, List, Optional

from eqtwin.geom import parts as P
from eqtwin.flow import regions as RG
from eqtwin.flow.index import build_index
from eqtwin.flow.llm_plan import evaluate, ranked_candidates
from eqtwin.flow.plan import normalize
from eqtwin.flow.run import run_flow
from eqtwin.flow.shapes import shape_mesh
from eqtwin.io.dxf_parser import parse_dxf
from eqtwin.llm.clients import ExchangeClient

from .eval_flow import load_glb, vol_iou
from .set_a import resolve_plan

TARGETS = {"s1_box_iou_median": 0.9, "s1_label": 0.95, "s2_kind": 0.95, "s2_axis": 0.95, "s2_feat_recall": 0.9,
           "s2_feat_precision": 0.9, "s2_dim_ref": 0.9, "s3_source": 1.0, "s4_build": 1.0, "s5_wrong_pass": 0,
           "iou_median": 0.98, "iou_min": 0.95, "calls_max": 4}


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def truth_regions_doc(idx, truth_regs: List[dict]) -> dict:
    """정답 영역(뷰·도곽) → regions.json 모양(S2 단독 입력)."""
    regs = [{"id": f"R{i}", "box": r["box"], "kind": r["kind"], "view": r["view"], "source": "human"}
            for i, r in enumerate([r for r in truth_regs if r["kind"] in ("view", "frame")], 1)]
    regs.sort(key=lambda r: (r["kind"] != "frame",))
    for i, r in enumerate(regs, 1):
        r["id"] = f"R{i}"
    return {"regions": regs, "confirmed": True, "confirmed_by": "truth"}


# ---- 실행 ---------------------------------------------------------------------------------------
def prep(truth_root: Path, work: Path, names: Optional[List[str]] = None) -> List[str]:
    """도면을 G01.. 별칭으로 복사한다. 파일·폴더 이름과 표제란 도면 번호에서 형상 이름을 지워
    외부 모델이 이름으로 형상 종류를 알 수 없게 한다. 별칭 대응은 alias.json에 둔다."""
    import ezdxf
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    work = Path(work)
    (work / "dxf").mkdir(parents=True, exist_ok=True)
    alias = {}
    for d in sorted(Path(truth_root).iterdir()):
        if not (d / "truth.json").exists() or (names and d.name not in names):
            continue
        a = f"G{len(alias) + 1:02d}"
        doc = ezdxf.readfile(str(next(d.glob("*.dxf"))))
        for e in doc.modelspace().query("TEXT MTEXT"):
            t = e.dxf.text if e.dxftype() == "TEXT" else e.text
            if d.name in t:
                t = t.replace(d.name, a)
                if e.dxftype() == "TEXT":
                    e.dxf.text = t
                else:
                    e.text = t
        doc.saveas(str(work / "dxf" / f"{a}.dxf"))
        alias[a] = d.name
    (work / "alias.json").write_text(json.dumps(alias, indent=1), encoding="utf-8")
    return [f"{a} {n}" for a, n in alias.items()]


def _tname(work: Path, alias: str) -> str:
    ap = Path(work) / "alias.json"
    return json.loads(ap.read_text(encoding="utf-8")).get(alias, alias) if ap.exists() else alias


def step(work: Path, name: str, truth_root: Optional[Path] = None) -> dict:
    """한 장 진행. 반환 status: pending(요청 경로 포함) | done."""
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    work = Path(work)
    dxf = work / "dxf" / f"{name}.dxf"
    ex = ExchangeClient(work / "ex" / name)
    rep = run_flow(dxf, work / "chain" / name, client=ex, confirm="none")
    if rep["status"] == "pending":
        return {"status": "pending", "request": rep["pending"]}
    if truth_root is not None:
        need = _s1_differs(work, name, truth_root)
        if need:
            doc = truth_regions_doc(None, need)
            rep2 = run_flow(dxf, work / "std" / name, client=ex, regions=doc, confirm="none", max_fix=0)
            if rep2["status"] == "pending":
                return {"status": "pending", "request": rep2["pending"]}
    return {"status": "done", "result": rep["status"]}


def _s1_differs(work: Path, name: str, truth_root: Path) -> Optional[List[dict]]:
    """연쇄 실행의 S1 결과가 정답 영역과 다르면 정답 영역 목록, 같으면 None."""
    rp = work / "chain" / name / "regions.json"
    if not rp.exists():
        return None
    tr = json.loads((Path(truth_root) / _tname(work, name) / "truth.json").read_text(encoding="utf-8"))["truth"]["regions"]
    s1 = score_s1(json.loads(rp.read_text(encoding="utf-8")), tr)
    return tr if (s1["label_ok"] < s1["label_n"] or s1["box_iou_min"] < 0.9) else None


# ---- 채점 ---------------------------------------------------------------------------------------
def score_s1(doc: dict, truth_regs: List[dict]) -> dict:
    regs = doc["regions"]
    ious, ok, n = [], 0, 0
    for t in truth_regs:
        if t["kind"] not in ("view", "frame"):
            continue
        n += 1
        if t["kind"] == "view":
            m = [r for r in regs if r["kind"] == "view" and r.get("view") == t["view"]]
            if m:
                ious.append(_iou(m[0]["box"], t["box"]))
                ok += 1
            else:
                ious.append(0.0)
        else:
            m = [r for r in regs if r["kind"] == "frame"]
            ok += bool(m)
    return {"box_iou": [round(x, 4) for x in ious], "box_iou_min": min(ious) if ious else 0.0,
            "label_ok": ok, "label_n": n, "auto": bool(doc.get("auto", {}).get("ok"))}


def _bore_circle(d_ref: str, idx, axis: Optional[str]) -> str:
    """bore 지름 참조를 축 방향 뷰의 같은 지름 원 번호로 바꾼다. 못 찾으면 'bore'."""
    if d_ref.startswith("measure:"):
        return d_ref.split(":", 1)[1]
    try:
        dm = idx.get(d_ref)
        val = float(dm.value) * (2 if dm.kind == "radius" else 1)
    except Exception:  # noqa: BLE001
        return "bore"
    los = P.LOS_VIEW.get(axis or "")
    r = idx.view_region(los) if los else None
    cs = [c for c in idx.circles if c.role != "center" and (r is None or c.region == r.id)]
    hit = [c for c in cs if abs(2 * c.r - val) <= max(0.05, 0.005 * val)]
    return hit[0].id if hit else "bore"


def _feat_items(plan: dict, idx=None) -> set:
    items = set()
    part = plan["parts"][0]
    axis = (part.get("base") or {}).get("axis")
    for f in part.get("features") or []:
        if f["kind"] == "hole":
            items |= {f"void:{c}" for c in f.get("circles") or []}
        elif f["kind"] == "bore":
            d = (f.get("ref") or {}).get("d", "")
            items.add("void:" + (_bore_circle(d, idx, axis) if idx is not None else
                                 (d.split(":", 1)[1] if d.startswith("measure:") else "bore")))
        elif f["kind"] == "chamfer":
            items.add(f"chamfer:{f.get('at')}")
    return items


def _ref_measured(p: dict, idx, key: str) -> Optional[float]:
    """참조 key를 빼고 다시 묶어 코드가 뷰에서 잰 값. 잴 수 없으면 None."""
    q = copy.deepcopy(p)
    (q["parts"][0]["base"].get("ref") or {}).pop(key, None)
    try:
        e = evaluate(q, idx)
    except Exception:  # noqa: BLE001
        return None
    v = (e.get("binder").values.get(key) or {}) if e.get("binder") is not None else {}
    return v.get("value") if v.get("source") == "measure" else None


def score_s2(plan: dict, idx, oracle_plan: dict, truth_m) -> dict:
    """plan, oracle_plan = 번호 계획. 부피 IoU로 동등 판정."""
    try:
        p = normalize(plan)
        o = normalize(oracle_plan)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"형식: {e}"}
    pb, ob = p["parts"][0]["base"], o["parts"][0]["base"]
    ev = evaluate(p, idx)
    eo = evaluate(o, idx)
    iou = None
    if ev["ok"]:
        iou = vol_iou(truth_m, shape_mesh(ev["shape"]), ev["shape"])["mesh"]
    fi, fo = _feat_items(p, idx), _feat_items(o, idx)
    refs = {k: v for k, v in (pb.get("ref") or {}).items() if isinstance(v, str) and v.startswith("D")}
    ref_ok = 0
    if ev["ok"] and eo["ok"]:
        for k in refs:
            # 치수 참조가 맞다 = 고른 치수 값이 같은 파라미터를 뷰 기하로 잰 값과 같다.
            # 잴 수 없는 파라미터만 정답 계획의 같은 파라미터 값과 비교한다.
            a = ev["binder"].values.get(k, {}).get("value")
            b = _ref_measured(p, idx, k)
            if b is None:
                b = eo["binder"].values.get(k, {}).get("value")
            if a is not None and b is not None and abs(a - b) <= max(0.05, 0.01 * abs(b)):
                ref_ok += 1
    elif refs and not eo["ok"]:
        ref_ok = 0
    axis_needed = ob.get("kind") != "hull"
    return {"ok": ev["ok"], "kind": pb.get("kind"), "oracle_kind": ob.get("kind"),
            "kind_strict": pb.get("kind") == ob.get("kind"),
            "kind_equiv": pb.get("kind") == ob.get("kind") or (iou is not None and iou >= 0.98),
            "axis_ok": (not axis_needed) or pb.get("axis") == ob.get("axis") or (iou is not None and iou >= 0.98),
            "feat_tp": len(fi & fo), "feat_pred": len(fi), "feat_true": len(fo),
            "refs": len(refs), "refs_ok": ref_ok, "iou": iou, "pass": bool(ev.get("verify", {}).get("pass"))}


def score(work: Path, truth_root: Path, names: Optional[List[str]] = None) -> dict:
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    work, truth_root = Path(work), Path(truth_root)
    rows = []
    for d in sorted((work / "chain").iterdir()):
        name = d.name
        tn = _tname(work, name)
        if names and name not in names and tn not in names:
            continue
        if not (d / "report.json").exists():
            continue
        rep = json.loads((d / "report.json").read_text(encoding="utf-8"))
        if rep["status"] == "pending":
            continue
        rec = json.loads((truth_root / tn / "truth.json").read_text(encoding="utf-8"))
        truth_m = load_glb(truth_root / tn / "truth.glb")
        ir = parse_dxf(str(work / "dxf" / f"{name}.dxf")).ir
        row = {"name": tn, "alias": name, "kind_set": rec["truth"]["kind_set"], "status": rep["status"]}
        s1 = score_s1(json.loads((d / "regions.json").read_text(encoding="utf-8")), rec["truth"]["regions"])
        row["s1"] = s1
        # S2 단독: S1이 정답과 같으면 연쇄 S2가 곧 단독, 다르면 std 실행
        src = d if not (work / "std" / name / "plan_s2.json").exists() else work / "std" / name
        if src == d and (s1["label_ok"] < s1["label_n"] or s1["box_iou_min"] < 0.9):
            row["s2"] = {"ok": False, "error": "S2 단독 실행 없음"}
        else:
            doc = json.loads((src / "regions.json").read_text(encoding="utf-8"))
            idx = build_index(ir, name, regions=RG.given_regions(doc))
            p2 = json.loads((src / "plan_s2.json").read_text(encoding="utf-8"))
            row["s2_how"] = p2["how"]
            row["s2"] = score_s2(p2["plan"], idx, resolve_plan(rec["oracle"], idx), truth_m)
        # 연쇄
        row["calls"] = rep.get("llm", {}).get("total", {}).get("calls", 0)
        row["tokens"] = rep.get("llm", {}).get("total", {})
        row["chain_pass"] = bool(rep.get("pass"))
        row["fixes"] = rep.get("fixes", 0)
        if (d / "model.glb").exists() and (d / "shape.json").exists():
            shape = json.loads((d / "shape.json").read_text(encoding="utf-8"))
            row["chain_iou"] = vol_iou(truth_m, load_glb(d / "model.glb"), shape)["mesh"]
            b = json.loads((d / "bound.json").read_text(encoding="utf-8"))
            row["s3_unbound"] = len(b.get("unbound", []))
            row["s4_build"] = True
        else:
            row["chain_iou"] = 0.0
            row["s4_build"] = False
            row["s3_unbound"] = None
        rows.append(row)
    return {"rows": rows, "summary": summarize(rows)}


def summarize(rows: List[dict]) -> dict:
    n = len(rows)
    if not n:
        return {"n": 0}
    s2 = [r["s2"] for r in rows if r["s2"].get("ok") is not None]
    ious = [r["s1"]["box_iou_min"] for r in rows]
    lab = sum(r["s1"]["label_ok"] for r in rows) / max(1, sum(r["s1"]["label_n"] for r in rows))
    tp = sum(x.get("feat_tp", 0) for x in s2)
    pred = sum(x.get("feat_pred", 0) for x in s2)
    true = sum(x.get("feat_true", 0) for x in s2)
    refs = sum(x.get("refs", 0) for x in s2)
    chain = [r["chain_iou"] for r in rows]
    built = [r for r in rows if r["s4_build"]]
    m = {
        "n": n,
        "s1_box_iou_median": round(stats.median(ious), 4), "s1_label": round(lab, 4),
        "s1_auto_rate": round(sum(r["s1"]["auto"] for r in rows) / n, 4),
        "s2_kind_strict": round(sum(bool(x.get("kind_strict")) for x in s2) / n, 4),
        "s2_kind": round(sum(bool(x.get("kind_equiv")) for x in s2) / n, 4),
        "s2_axis": round(sum(bool(x.get("axis_ok")) for x in s2) / n, 4),
        "s2_feat_recall": round(tp / true, 4) if true else 1.0,
        "s2_feat_precision": round(tp / pred, 4) if pred else 1.0,
        "s2_dim_ref": round(sum(x.get("refs_ok", 0) for x in s2) / refs, 4) if refs else 1.0,
        "s2_dim_refs_given": refs,
        "s2_how": {k: sum(1 for r in rows if r.get("s2_how") == k) for k in sorted({str(r.get("s2_how")) for r in rows})},
        "s3_source": round(sum(1 for r in built if r["s3_unbound"] == 0) / max(1, len(built)), 4),
        "s4_build": round(len(built) / n, 4),
        "s5_wrong_pass": sum(1 for r in rows if r["chain_pass"] and r["chain_iou"] < 0.95),
        "iou_median": round(stats.median(chain), 4), "iou_min": round(min(chain), 4),
        "chain_pass": sum(r["chain_pass"] for r in rows), "fixes": sum(r["fixes"] for r in rows),
        "calls_max": max(r["calls"] for r in rows), "calls_mean": round(sum(r["calls"] for r in rows) / n, 2),
        "tokens_in": sum(r["tokens"].get("in_tokens", 0) for r in rows),
        "tokens_out": sum(r["tokens"].get("out_tokens", 0) for r in rows),
        "tokens_kind": sorted({r["tokens"].get("tokens", "-") for r in rows}),
    }
    met = {}
    for k, v in TARGETS.items():
        if k == "s5_wrong_pass":
            met[k] = m[k] <= v
        elif k == "calls_max":
            met[k] = m[k] <= v
        else:
            met[k] = m[k] >= v
    m["met"] = met
    m["G2"] = all(met.values())
    return m


def rule_baseline(truth_root: Path, names: Optional[List[str]] = None) -> dict:
    """LLM 없음: 규칙 영역 + 후보 대조 1위."""
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    rows = []
    for d in sorted(Path(truth_root).iterdir()):
        if not (d / "truth.json").exists() or (names and d.name not in names):
            continue
        rec = json.loads((d / "truth.json").read_text(encoding="utf-8"))
        ir = parse_dxf(str(next(d.glob("*.dxf")))).ir
        idx = build_index(ir, d.name)
        rs = ranked_candidates(idx)
        r = {"name": d.name, "pass": bool(rs and rs[0]["pass"])}
        if rs:
            r.update(score_s2(rs[0]["plan"], idx, resolve_plan(rec["oracle"], idx), load_glb(d / "truth.glb")))
        rows.append(r)
    n = len(rows)
    iou = [x.get("iou") or 0.0 for x in rows]
    return {"n": n, "pass": sum(x["pass"] for x in rows), "kind_equiv": sum(bool(x.get("kind_equiv")) for x in rows),
            "iou_median": round(stats.median(iou), 4) if iou else 0, "iou_min": round(min(iou), 4) if iou else 0,
            "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mock.eval_g2")
    ap.add_argument("action", choices=["prep", "step", "score", "rule", "status"])
    ap.add_argument("--truth", default="mock/out/seta")
    ap.add_argument("--work", default="runs/g2")
    ap.add_argument("--names", default="")
    ap.add_argument("--name", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    names = [x for x in a.names.split(",") if x] or None
    if a.action == "prep":
        print("\n".join(prep(Path(a.truth), Path(a.work), names)))
        return 0
    if a.action == "step":
        r = step(Path(a.work), a.name, Path(a.truth))
        if r["status"] == "pending":
            print("PENDING", r["request"])
        else:
            print("DONE", r["result"])
        return 0
    if a.action == "status":
        for f in sorted((Path(a.work) / "dxf").glob("*.dxf")):
            rp = Path(a.work) / "chain" / f.stem / "report.json"
            st = json.loads(rp.read_text(encoding="utf-8"))["status"] if rp.exists() else "-"
            print(f.stem, _tname(Path(a.work), f.stem), st)
        return 0
    if a.action == "rule":
        r = rule_baseline(Path(a.truth), names)
        print(json.dumps({k: v for k, v in r.items() if k != "rows"}, ensure_ascii=False))
    else:
        r = score(Path(a.work), Path(a.truth), names)
        print(json.dumps(r["summary"], ensure_ascii=False, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
