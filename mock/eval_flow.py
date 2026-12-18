"""G1 채점(문서 08 10.3): 세트 A에서 정답 계획 → S3~S5 → 부피 IoU ≥ 0.98, 오답 통과 0.

오답 통과 = 검증(S5)은 통과했는데 정답과 부피 IoU < 0.98. 정답 통과율과 함께 본다.
부피 IoU는 같은 무작위 점에서 정답 glb와 우리 glb를 +Z 반직선 홀짝으로 비교하고, 해석 형상(contains)도 함께 본다.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Dict, List

import numpy as np
import trimesh

from eqtwin.flow.index import build_index
from eqtwin.flow.plan import check_plan, normalize
from eqtwin.flow.shapes import ShapeError, build_part, shape_mesh
from eqtwin.flow.verify import verify
from eqtwin.geom import parts as P
from eqtwin.io.dxf_parser import parse_dxf

from .set_a import resolve_plan

IOU_PASS = 0.98
N_PTS = 20000


def inside(m: trimesh.Trimesh, pts: np.ndarray) -> np.ndarray:
    """+Z 방향 반직선이 닫힌 면을 지나는 횟수의 홀짝(닫힌 껍질 여러 개의 합집합에도 맞다). 격자로 후보 삼각형을 줄인다."""
    T = m.triangles
    # 세로 면(xy 투영 넓이 0)은 +Z 반직선과 만나지 않는다. 계단식 근사 메시는 대부분이 세로 면이다
    e1, e2 = T[:, 1, :2] - T[:, 0, :2], T[:, 2, :2] - T[:, 0, :2]
    T = T[np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1e-12]
    lo, hi = T[:, :, :2].min(1), T[:, :, :2].max(1)
    g0, g1 = np.minimum(lo.min(0), pts[:, :2].min(0)), np.maximum(hi.max(0), pts[:, :2].max(0))
    n = max(4, int(np.sqrt(len(T))))
    cs = (g1 - g0) / n + 1e-12
    ci0 = np.clip(((lo - g0) / cs).astype(int), 0, n - 1)
    ci1 = np.clip(((hi - g0) / cs).astype(int), 0, n - 1)
    # 삼각형 → 덮는 칸 목록(CSR)
    nx, ny = ci1[:, 0] - ci0[:, 0] + 1, ci1[:, 1] - ci0[:, 1] + 1
    k = nx * ny
    tid = np.repeat(np.arange(len(T)), k)
    off = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
    ii = ci0[tid, 0] + off // ny[tid]
    jj = ci0[tid, 1] + off % ny[tid]
    cell = ii * n + jj
    order = np.argsort(cell, kind="stable")
    cell, tid = cell[order], tid[order]
    start = np.searchsorted(cell, np.arange(n * n))
    end = np.searchsorted(cell, np.arange(n * n), side="right")
    pc = np.clip(((pts[:, :2] - g0) / cs).astype(int), 0, n - 1)
    pcell = pc[:, 0] * n + pc[:, 1]
    cnt_t = end[pcell] - start[pcell]
    pid = np.repeat(np.arange(len(pts)), cnt_t)
    poff = np.arange(cnt_t.sum()) - np.repeat(np.cumsum(cnt_t) - cnt_t, cnt_t)
    tri_i = tid[start[pcell[pid]] + poff]
    cnt = np.zeros(len(pts), int)
    CH = 2_000_000
    for c0 in range(0, len(pid), CH):
        pi, ti = pid[c0:c0 + CH], tri_i[c0:c0 + CH]
        a, b, c = T[ti, 0], T[ti, 1], T[ti, 2]
        q = pts[pi]
        v0, v1, v2 = (b - a)[:, :2], (c - a)[:, :2], (q - a)[:, :2]
        den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        ok = np.abs(den) > 1e-12
        den = np.where(ok, den, 1.0)
        u = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
        w = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
        hit = ok & (u >= 0) & (w >= 0) & (u + w <= 1)
        z = a[:, 2] + u * (b - a)[:, 2] + w * (c - a)[:, 2]
        np.add.at(cnt, pi[hit & (z > q[:, 2])], 1)
    return cnt % 2 == 1


def vol_iou(truth: trimesh.Trimesh, ours: trimesh.Trimesh, shape: dict, seed: int = 0, n_pts: int = N_PTS) -> Dict[str, float]:
    lo = np.minimum(truth.bounds[0], ours.bounds[0])
    hi = np.maximum(truth.bounds[1], ours.bounds[1])
    pts = np.random.default_rng(seed).uniform(lo, hi, (n_pts, 3))
    a = inside(truth, pts)
    b = inside(ours, pts)
    c = P.contains(shape, pts)
    iou = lambda x, y: float((x & y).sum() / max((x | y).sum(), 1))
    return {"mesh": round(iou(a, b), 4), "shape": round(iou(a, c), 4)}


def load_glb(p: Path) -> trimesh.Trimesh:
    return trimesh.load(str(p), force="scene").to_geometry()


def run_plan(dxf: Path, sem_plan: dict, truth_m=None, idx=None, iou_only_if_pass: bool = False,
             n_pts: int = N_PTS) -> dict:
    """iou_only_if_pass: 틀린 계획은 검증을 통과했을 때만 메시·IoU를 잰다(통과 0이면 IoU가 필요 없다)."""
    t0 = time.time()
    if idx is None:
        idx = build_index(parse_dxf(str(dxf)).ir, dxf.stem)
    rec: Dict = {}
    try:
        plan = normalize(resolve_plan(sem_plan, idx))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "resolve", "error": str(e)}
    errs = check_plan(plan, idx)
    if errs:
        return {"ok": False, "stage": "check", "error": "; ".join(errs)}
    try:
        shape, binder = build_part(plan["parts"][0], idx)
        P.shape_bounds(shape)
    except (ShapeError, P.PartError, ValueError) as e:
        return {"ok": False, "stage": "shape", "error": str(e)}
    v = verify(shape, idx)
    rec.update({"ok": True, "pass": v["pass"], "summary": v["summary"], "kind": shape["kind"],
                "unbound": [k for k, x in binder.values.items() if x.get("source") is None]})
    if truth_m is not None and (v["pass"] or not iou_only_if_pass):
        try:
            mesh = shape_mesh(shape)
        except (ShapeError, P.PartError, ValueError) as e:
            return {"ok": False, "stage": "mesh", "error": str(e)}
        rec["iou"] = vol_iou(truth_m, mesh, shape, n_pts=n_pts)
    rec["sec"] = round(time.time() - t0, 2)
    return rec


def eval_set(root: Path, limit: int = 0, n_pts: int = N_PTS) -> dict:
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    dirs = sorted(p for p in Path(root).iterdir() if (p / "truth.json").exists())
    if limit:
        dirs = dirs[:limit]
    rows: List[dict] = []
    for d in dirs:
        rec = json.loads((d / "truth.json").read_text(encoding="utf-8"))
        dxf = next(d.glob("*.dxf"))
        truth_m = load_glb(d / "truth.glb")
        idx = build_index(parse_dxf(str(dxf)).ir, dxf.stem)
        o = run_plan(dxf, rec["oracle"], truth_m, idx, n_pts=n_pts)
        row = {"name": d.name, "kind": rec["truth"]["kind_set"], "oracle": o, "wrong": {}}
        for wn, wp in rec["wrong"].items():
            w = run_plan(dxf, wp, truth_m, idx, iou_only_if_pass=True, n_pts=n_pts)
            w["equivalent"] = wn in rec.get("equivalent", [])
            row["wrong"][wn] = w
        rows.append(row)
    return summarize(rows)


def summarize(rows: List[dict]) -> dict:
    oi = [r["oracle"]["iou"]["mesh"] for r in rows if r["oracle"].get("iou")]
    o_pass = sum(1 for r in rows if r["oracle"].get("pass"))
    o_iou_ok = sum(1 for x in oi if x >= IOU_PASS)
    wrong_n, wrong_pass, wrong_rej, equiv_n = 0, [], 0, 0
    false_reject = [r["name"] for r in rows if r["oracle"].get("ok") and not r["oracle"].get("pass")]
    for r in rows:
        for wn, w in r["wrong"].items():
            if not w.get("ok"):
                wrong_rej += 1
                wrong_n += 1
                continue
            # 같은 부피를 만드는 다른 계획은 생성기가 equivalent로 적는다(IoU만으로는 작은 구멍 누락이 0.98을 넘는다)
            if w.get("equivalent"):
                equiv_n += 1
                continue
            wrong_n += 1
            if w.get("pass"):
                wrong_pass.append(f"{r['name']}:{wn}")
    by_kind: Dict[str, dict] = {}
    for r in rows:
        k = by_kind.setdefault(r["kind"], {"n": 0, "pass": 0, "iou_min": 1.0})
        k["n"] += 1
        k["pass"] += int(bool(r["oracle"].get("pass")))
        k["iou_min"] = min(k["iou_min"], r["oracle"].get("iou", {}).get("mesh", 0))
    g1 = bool(rows) and o_pass == len(rows) and o_iou_ok == len(rows) and not wrong_pass
    return {"n": len(rows), "oracle_pass": o_pass, "oracle_iou_ok": o_iou_ok,
            "oracle_iou_min": round(min(oi), 4) if oi else None,
            "oracle_iou_median": round(float(np.median(oi)), 4) if oi else None,
            "false_reject": false_reject, "wrong_n": wrong_n, "wrong_rejected_early": wrong_rej,
            "wrong_pass": wrong_pass, "equivalent_plans": equiv_n, "by_kind": by_kind, "G1": g1, "rows": rows}
