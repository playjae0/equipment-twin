"""P5 기준(계획서 11 6절): 추론 실험 v1 입력(스캔 a·b·c 각 8장, PPT 4장)으로 장면 초안을 만들고 v1과 같은 채점.

LLM은 exchange 폴더로 주고받는다(요청 파일을 쓰고 멈춤 → 답 파일이 생기면 다시 실행해 이어 감).
사용: python tools/draft_eval/run_eval.py --trial <infer_trial 폴더> --ex <주고받기 폴더> --work <작업 폴더> [--score out.json]
실험 폴더(입력·정답·채점 코드)는 레포 밖에 있다(정답 STEP·실도면은 반입하지 않음).
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from eqtwin.llm.calls import CallLog, Caller            # noqa: E402
from eqtwin.llm.clients import ExchangeClient, ExchangePending   # noqa: E402
from eqtwin.scene import draft as D, schema as SC, pptread   # noqa: E402
from eqtwin.scene.build import write_step                 # noqa: E402
from eqtwin.cad import export as E                        # noqa: E402

PARTS = ("m01", "m04", "m05", "m07", "m09", "m13", "side", "bp")
PPT = {"p1": ("p1_part_3view", "m13"), "p2": ("p2_part_sketch", "m09"), "p3": ("p3_equip_layout", "eq"), "p4": ("p4_equip_iso", "eq")}
UNIT = {"L3a": "dims", "L3b": "nodims", "L3c": "nodims", "L4": "ppt"}


def png_bytes(path: Path) -> bytes:
    """JPG → 같은 화소의 PNG(주고받기 폴더는 그림을 .png로 쓰므로)."""
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.open(path).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def items(trial: Path):
    for c in ("L3a", "L3b", "L3c"):
        for k in PARTS:
            yield c, k, k, {"image": png_bytes(trial / "inputs/scan" / c / f"{k}.jpg")}
    for pid, (stem, truth) in PPT.items():
        sh = pptread.read_pptx((trial / "inputs/ppt" / f"{stem}.pptx").read_bytes())
        yield "L4", pid, truth, {"image": pptread.render_png(sh), "shapes": sh}


def run(trial: Path, ex: Path, work: Path):
    rows, wait = [], 0
    for c, k, truth, inp in items(trial):
        d = work / c / k
        d.mkdir(parents=True, exist_ok=True)
        caller = Caller(ExchangeClient(ex / c), CallLog(d, "exchange"))
        try:
            r = D.run_draft(caller, UNIT[c], image=inp["image"], shapes=inp.get("shapes"), name=k, file=k)
        except ExchangePending as e:
            wait += 1
            rows.append({"cond": c, "k": k, "status": "wait", "request": e.request_path.name})
            continue
        SC.save(r["scene"], d / "scene.json")
        write_step(r["scene"], d / "scene.step")
        E.write_step(D.fused(r["scene"]), d / "draft.step")       # 채점은 합친 솔리드(겹친 덩어리 이중 계산 방지)
        if r["first_scene"] is not None:
            E.write_step(D.fused(r["first_scene"]), d / "first.step")
        rows.append({"cond": c, "k": k, "truth": truth, "status": "done", "calls": r["calls"], "check": r["check"],
                     "warnings": r["warnings"], "n_parts": sum(1 for n in r["scene"]["nodes"] if n["kind"] == "part")})
    return rows, wait


def sampled_iou(truth_step: Path, cand_step: Path, rotation, f: float, n: int = 48) -> float:
    """불리언 교집합이 실패(0)한 경우의 예비 계산: 외곽 격자 n³ 점이 두 솔리드 안에 드는지로 잰 부피 IoU."""
    import numpy as np
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.gp import gp_Pnt
    from evaluate import rot, scaled
    t = E.to_origin(E.load(truth_step))
    c = E.to_origin(scaled(rot(E.load(cand_step), tuple(rotation)), f))
    bt, bc = t.BoundingBox(), c.BoundingBox()
    hi = [max(bt.xmax, bc.xmax), max(bt.ymax, bc.ymax), max(bt.zmax, bc.zmax)]
    axes = [(np.arange(n) + 0.5) / n * h for h in hi]
    ct = BRepClass3d_SolidClassifier(t.wrapped)
    cc = BRepClass3d_SolidClassifier(c.wrapped)
    inter = union = 0
    for x in axes[0]:
        for y in axes[1]:
            for z in axes[2]:
                q = gp_Pnt(float(x), float(y), float(z))
                ct.Perform(q, 1e-6)
                cc.Perform(q, 1e-6)
                a = ct.State() in (TopAbs_IN, TopAbs_ON)
                b = cc.State() in (TopAbs_IN, TopAbs_ON)
                inter += a and b
                union += a or b
    return round(inter / union, 4) if union else 0.0


def score(trial: Path, work: Path, rows):
    sys.path.insert(0, str(trial / "scripts"))
    from evaluate import score as sc   # 실험 v1과 같은 채점(24자세 맞춤, 축척 무관·기준 1개·그대로)
    for r in rows:
        if r["status"] != "done":
            continue
        d = work / r["cond"] / r["k"]
        t = trial / "truth" / f"{r['truth']}.step"
        r["final"] = sc(r["truth"], t, d / "draft.step")
        r["first"] = sc(r["truth"], t, d / "first.step") if (d / "first.step").exists() else None
        for m in ("ref", "free", "abs"):    # 불리언 실패(윤곽은 맞는데 IoU 0)만 격자 표본으로 다시 잼, 따로 표시
            fm = r["final"].get(m) or {}
            if not fm.get("vol_iou") and min(fm.get("sil_iou") or [0]) >= 0.5:
                fm["vol_iou_boolean"] = fm.get("vol_iou")
                fm["vol_iou"] = sampled_iou(t, d / "draft.step", r["final"]["rotation"], fm["scale"] if abs(fm["scale"] - 1) >= 2e-3 else 1.0)
                fm["iou_method"] = "sampled"
        print(r["cond"], r["k"], r["final"].get("kind_ok"), (r["final"].get("ref") or {}).get("vol_iou"), flush=True)
    return rows


def summary(rows, v1):
    med = lambda xs: round(statistics.median(xs), 3) if xs else None
    out = {}
    allref, allok, n = [], 0, 0
    for c in ("L3a", "L3b", "L3c", "L4"):
        rs = [r for r in rows if r["cond"] == c and r.get("final") and "error" not in r["final"]]
        ok = sum(1 for r in rs if r["final"]["kind_ok"])
        ref = [r["final"]["ref"]["vol_iou"] or 0.0 for r in rs]
        free = [r["final"]["free"]["vol_iou"] or 0.0 for r in rs]
        v = v1.get(c, {})
        out[c] = {"n": len(rs), "kind_ok": ok, "v1_kind_ok": v.get("kind_ok"), "ref_iou_median": med(ref),
                  "v1_ref_iou_median": v.get("ref_iou_median"), "free_iou_median": med(free),
                  "calls_per_item": round(sum(r["calls"] for r in rs) / max(1, len(rs)), 2),
                  "no_change": sum(1 for r in rs if r["check"] == "no_change")}
        allref += ref
        allok += ok
        n += len(rs)
    out["all"] = {"n": n, "kind_ok": allok, "v1_kind_ok": sum((v1.get(c, {}).get("kind_ok") or 0) for c in UNIT),
                  "ref_iou_median": med(allref)}
    out["gate"] = {"kind_ok_ge_v1": all(out[c]["kind_ok"] >= (out[c]["v1_kind_ok"] or 0) for c in UNIT),
                   "ref_iou_median_ge_0.95": (out["all"]["ref_iou_median"] or 0) >= 0.95,
                   "no_empty_scene": all(r.get("n_parts", 0) >= 1 for r in rows if r["status"] == "done")}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--trial", required=True, type=Path)
    ap.add_argument("--ex", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--score", type=Path)
    ap.add_argument("--v1", type=Path, help="v1 조건별 요약 JSON {조건: {kind_ok, ref_iou_median}}")
    a = ap.parse_args()
    rows, wait = run(a.trial, a.ex, a.work)
    print(f"done {sum(1 for r in rows if r['status'] == 'done')}, wait {wait}")
    if a.score and wait == 0:
        rows = score(a.trial, a.work, rows)
        v1 = json.loads(a.v1.read_text()) if a.v1 else {}
        res = {"rows": rows, "summary": summary(rows, v1)}
        a.score.write_text(json.dumps(res, ensure_ascii=False, indent=1))
        print(json.dumps(res["summary"], ensure_ascii=False, indent=1))
