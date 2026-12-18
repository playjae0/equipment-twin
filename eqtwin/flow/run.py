"""워크플로우 실행기(문서 08 3장): DXF 1장 → 단계별 파일.

S0 번호 체계 → S1 영역(규칙 제안, LLM 라벨, 사람 확인) → S2 해석 계획(파일·함수·LLM) → S3 치수 결합
→ S4 형상 → S5 검증 → S6 조건부 수정(LLM, 최대 2회) → S7 보고.

산출물(out 폴더):
  index.json    S0 번호 목록(영역 R·윤곽 L·원 C·치수 D)
  regions.json  S1 영역(상자·종류·뷰, 규칙·LLM 라벨, 확정 여부)
  plan.json     S2 계획(번호만, 값 없음). S6로 바뀌면 마지막 계획
  bound.json    S3 파라미터 값과 근거(치수 D 또는 측정)
  shape.json    S4 형상 파라미터
  model.glb     S4 메시
  verify.json   S5 V1~V5 항목별 결과
  calls.jsonl   LLM 호출별 단계·토큰·그림·시간(llm/ 에 요청·응답 원문)
  report.json   S7 단계별 결과·시간·호출 합계

status: pass | fail | needs_region_check | pending(exchange 답 대기) | error
confirm: human = S1에서 항상 멈춤(사람이 regions.json을 확정해 다시 실행), auto = 자동 확정 조건을 못 넘으면 멈춤,
         none = 멈추지 않음(bench).
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Union

from ..io.dxf_parser import parse_dxf
from ..llm.base import LLMError
from ..llm.clients import ExchangePending
from . import FLOW_VERSION
from . import regions as RG
from .calls import CallLog, Caller
from .index import Index, build_index
from .llm_plan import evaluate, extract_json, request_fix, request_plan
from .look import REGION_PX, region_image
from .shapes import shape_mesh

PlanFn = Callable[[Index, Path], dict]
CONFIRM = ("human", "auto", "none")


def _dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _load(x) -> Optional[dict]:
    if x is None or isinstance(x, dict):
        return x
    return json.loads(Path(x).read_text(encoding="utf-8"))


def run_flow(dxf: Path, out: Path, plan: Optional[dict] = None, plan_fn: Optional[PlanFn] = None,
             index: Optional[Index] = None, client=None, regions: Union[None, dict, str, Path] = None,
             confirm: str = "none", max_fix: int = 2, instructions: str = "", max_calls: int = 4,
             on_call: Optional[Callable[[str], None]] = None, look: Optional[dict] = None) -> dict:
    """한 장 실행. 계획은 plan > plan_fn > client(LLM S2) 순서로 쓴다. 실패해도 report.json은 항상 쓴다.
    on_call = 호출마다 한 줄(토큰·초). look = 그림 설정 {region_px, zoom_px, max_images}(config flow 절, 빼면 기본값)."""
    dxf, out = Path(dxf), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("calls.jsonl", "model.glb", "verify.json", "bound.json", "shape.json", "plan.json", "plan_s2.json"):
        (out / stale).unlink(missing_ok=True)
    if (out / "llm").exists():
        shutil.rmtree(out / "llm")
    if confirm not in CONFIRM:
        raise ValueError(f"confirm은 {'/'.join(CONFIRM)}")
    stages: List[dict] = []
    notes: List[str] = []
    rep: Dict = {"flow": FLOW_VERSION, "sheet": dxf.stem, "status": "error", "ok": False, "pass": False,
                 "stages": stages, "notes": notes}
    look = {k: int(v) for k, v in (look or {}).items() if k in ("region_px", "zoom_px", "max_images") and v}
    log = CallLog(out, getattr(client, "name", "") if client else "", echo=on_call)
    caller = Caller(client, log) if client is not None else None

    def call(stage, system, user, images, fr):
        return caller.call(stage, system, user, images, fr)

    def left() -> int:
        return max_calls - len(log.rows)

    def stage(name: str, t0: float, ok: bool, **kw) -> None:
        stages.append({"stage": name, "ok": ok, "sec": round(time.time() - t0, 3), **kw})

    def finish(status: str, **kw) -> dict:
        rep.update(kw)
        rep["status"] = status
        rep["sec"] = round(sum(s["sec"] for s in stages), 3)
        rep["llm"] = log.totals()
        _dump(out / "report.json", rep)
        return rep

    try:
        # S0
        t0 = time.time()
        try:
            ir = parse_dxf(str(dxf)).ir
            idx = index if index is not None else build_index(ir, dxf.stem)
        except Exception as e:  # noqa: BLE001 - 입력 오류는 보고서로
            stage("S0", t0, False, error=f"{type(e).__name__}: {e}")
            return finish("error", error="S0 입력 정리 실패")
        stage("S0", t0, len(idx.regions) > 0, regions=len(idx.regions), loops=len(idx.loops),
              circles=len(idx.circles), dims=len(idx.dims), warnings=list(idx.warnings))

        # S1
        t0 = time.time()
        given = _load(regions)
        if given is not None:
            idx = build_index(ir, dxf.stem, regions=RG.given_regions(given))
            doc = RG.propose(idx)
            for r, g in zip(doc["regions"], given["regions"]):
                for k in ("rule_kind", "rule_view", "llm_kind", "llm_view"):
                    if k in g:
                        r[k] = g[k]
                r["source"] = g.get("source", "human")
            doc.update(confirmed=True, confirmed_by=given.get("confirmed_by") or "human",
                       auto=RG.auto_check(doc, idx))
        else:
            doc = RG.propose(idx)
            if caller is not None and idx.regions:
                img = region_image(ir, idx, px=look.get("region_px", REGION_PX))
                text = call("S1", RG.S1_SYSTEM, RG.label_prompt(idx), [img], 0)
                labels, errs = RG.parse_labels(extract_json(text) or {}, doc)
                if errs:
                    notes.append("S1 라벨 형식 오류: " + "; ".join(errs[:5]))
                if errs and left() > 2:
                    text = call("S1", RG.S1_SYSTEM, RG.label_prompt(idx) + "\n\n직전 답 오류:\n- "
                                + "\n- ".join(errs[:8]) + "\n모든 영역을 다시 답하라.", [img], 1)
                    l2, e2 = RG.parse_labels(extract_json(text) or {}, doc)
                    labels.update(l2)
                    if e2:
                        notes.append("S1 재요청 오류: " + "; ".join(e2[:5]) + " (규칙 라벨 유지)")
                RG.apply_labels(doc, labels)
                if RG.changed_from_rule(doc):
                    idx = build_index(ir, dxf.stem, regions=RG.given_regions(doc))
                    for r, rr in zip(doc["regions"], idx.regions):
                        r["box"] = [round(v, 3) for v in rr.box]
            doc["auto"] = RG.auto_check(doc, idx)
            if doc["auto"]["ok"] and confirm != "human":
                doc.update(confirmed=True, confirmed_by="auto")
        _dump(out / "regions.json", doc)
        _dump(out / "index.json", idx.json())
        nviews = len(idx.views())
        stage("S1", t0, nviews > 0, views=nviews, auto=doc["auto"], confirmed=doc["confirmed"],
              changed=[r["id"] for r in doc["regions"] if r.get("source") == "llm"])
        if nviews == 0:
            return finish("error", error="뷰 영역 없음")
        if not doc["confirmed"] and (confirm == "human" or (confirm == "auto" and not doc["auto"]["ok"])):
            return finish("needs_region_check", ok=True,
                          summary="영역 확인 필요: " + ("; ".join(doc["auto"]["reasons"]) or "사람 확인 기본 켜짐"))

        # S2
        t0 = time.time()
        how = "file"
        if plan is None and plan_fn is not None:
            try:
                plan, how = plan_fn(idx, out), "fn"
            except Exception as e:  # noqa: BLE001
                stage("S2", t0, False, error=f"{type(e).__name__}: {e}")
                return finish("error", error="S2 해석 계획 실패")
        if plan is None and caller is not None:
            plan, how = request_plan(call, ir, idx, notes, instructions, left, look=look)
        if plan is None:
            stage("S2", t0, False, error="계획 없음")
            return finish("error", error="계획 없음(plan, plan_fn 또는 LLM 필요)")
        ev = evaluate(plan, idx)
        _dump(out / "plan.json", ev.get("plan") or plan)
        _dump(out / "plan_s2.json", {"how": how, "plan": ev.get("plan") or plan, "errors": ev["errors"]})
        stage("S2", t0, ev["ok"], how=how, errors=ev["errors"],
              parts=len((ev.get("plan") or plan).get("parts", [])))
        if len((ev.get("plan") or plan).get("parts", [])) > 1:
            rep.setdefault("warnings", []).append("부품 여러 개 중 첫 부품만 처리(조립은 단품 G2 뒤)")
        if not ev["ok"] and caller is None:
            return finish("error", error="계획 검사 실패: " + "; ".join(ev["errors"]))

        # S3~S5 (+S6)
        best = ev
        history = [{"attempt": 0, "how": how, "ok": ev["ok"], "pass": bool(ev.get("verify", {}).get("pass")),
                    "score": round(ev["score"], 3), "errors": ev["errors"]}]
        fixes = 0
        while caller is not None and fixes < max_fix and left() > 0 and not (best["ok"] and best["verify"]["pass"]):
            fixes += 1
            t1 = time.time()
            cur_ver = best.get("verify") or {"items": [{"check": "build", "pass": False, "detail": "; ".join(best["errors"])}],
                                             "summary": "; ".join(best["errors"])}
            newp = request_fix(call, ir, idx, best.get("plan") or plan, cur_ver, fixes, notes, look=look)
            if newp is None:
                stage("S6", t1, False, attempt=fixes, error="형식 오류")
                continue
            ev2 = evaluate(newp, idx)
            history.append({"attempt": fixes, "how": "s6", "ok": ev2["ok"], "pass": bool(ev2.get("verify", {}).get("pass")),
                            "score": round(ev2["score"], 3), "errors": ev2["errors"]})
            stage("S6", t1, ev2["ok"], attempt=fixes, passed=history[-1]["pass"], score=history[-1]["score"])
            if (ev2["ok"], ev2["ok"] and ev2["verify"]["pass"], ev2["score"]) >= \
                    (best["ok"], best["ok"] and best["verify"]["pass"], best["score"]):
                best = ev2
        rep["attempts"] = history
        _dump(out / "plan.json", best.get("plan") or plan)
        if not best["ok"]:
            stage("S3", time.time(), False, error="; ".join(best["errors"]))
            return finish("error", error="S3/S4 형상 생성 실패: " + "; ".join(best["errors"]))
        binder, shape, v = best["binder"], best["shape"], best["verify"]
        _dump(out / "bound.json", {"values": binder.values, "notes": binder.notes,
                                   "unbound": [k for k, x in binder.values.items() if x.get("source") is None]})
        stage("S3", time.time(), True, values=len(binder.values), notes=len(binder.notes))
        t0 = time.time()
        try:
            mesh = shape_mesh(shape)
            mesh.export(str(out / "model.glb"))
        except Exception as e:  # noqa: BLE001
            stage("S4", t0, False, error=f"{type(e).__name__}: {e}")
            return finish("error", error="S4 메시 생성 실패")
        _dump(out / "shape.json", shape)
        stage("S4", t0, True, kind=shape["kind"], faces=int(len(mesh.faces)), volume=round(float(mesh.volume), 3),
              watertight=bool(mesh.is_watertight))
        _dump(out / "verify.json", v)
        stage("S5", time.time(), True, passed=v["pass"], summary=v["summary"])
        return finish("pass" if v["pass"] else "fail", ok=True, **{"pass": v["pass"], "summary": v["summary"],
                                                                     "kind": shape["kind"], "fixes": fixes})
    except ExchangePending as e:
        return finish("pending", ok=True, pending=str(e.request_path), summary=f"답 대기: {e.request_path.name}")
    except LLMError as e:
        stages.append({"stage": "LLM", "ok": False, "sec": 0.0, "error": str(e)[:300]})
        return finish("error", error=f"LLM 호출 실패: {e}")
