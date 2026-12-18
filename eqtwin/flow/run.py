"""워크플로우 실행기(문서 08 3장): DXF 1장 + 해석 계획 → 단계별 파일.

R23 범위: S0 번호 체계 → (S2 계획은 파일로 받음) → S3 치수 결합 → S4 형상 → S5 검증 → S7 보고.
S1 영역 LLM 라벨·S2 계획 호출·S6 수정은 R24에서 같은 함수에 붙는다(plan_fn 자리).

산출물(out 폴더):
  index.json   S0 번호 목록(영역 R·윤곽 L·원 C·치수 D)
  plan.json    S2 계획(번호만, 값 없음)
  bound.json   S3 파라미터 값과 근거(치수 D 또는 측정)
  shape.json   S4 형상 파라미터(해석 형상)
  model.glb    S4 메시
  verify.json  S5 V1~V5 항목별 결과
  report.json  S7 단계별 결과·시간·LLM 호출(있으면)
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from ..geom import parts as P
from ..io.dxf_parser import parse_dxf
from . import FLOW_VERSION
from .index import Index, build_index
from .plan import check_plan, normalize
from .shapes import ShapeError, build_part, shape_mesh
from .verify import verify

PlanFn = Callable[[Index, Path], dict]


def _dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def run_flow(dxf: Path, out: Path, plan: Optional[dict] = None, plan_fn: Optional[PlanFn] = None,
             index: Optional[Index] = None) -> dict:
    """한 장 실행. plan(번호로 쓴 계획) 또는 plan_fn(index, out) → plan 중 하나가 필요하다.

    실패해도 report.json은 항상 쓴다. 돌려주는 값 = report.
    """
    dxf, out = Path(dxf), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    stages: List[dict] = []
    rep: Dict = {"flow": FLOW_VERSION, "sheet": dxf.stem, "ok": False, "pass": False, "stages": stages}

    def stage(name: str, t0: float, ok: bool, **kw) -> None:
        stages.append({"stage": name, "ok": ok, "sec": round(time.time() - t0, 3), **kw})

    def finish(**kw) -> dict:
        rep.update(kw)
        rep["sec"] = round(sum(s["sec"] for s in stages), 3)
        _dump(out / "report.json", rep)
        return rep

    # S0
    t0 = time.time()
    try:
        idx = index if index is not None else build_index(parse_dxf(str(dxf)).ir, dxf.stem)
    except Exception as e:  # noqa: BLE001 - 입력 오류는 보고서로
        stage("S0", t0, False, error=f"{type(e).__name__}: {e}")
        return finish(error="S0 입력 정리 실패")
    _dump(out / "index.json", idx.json())
    nviews = len(idx.views())
    stage("S0", t0, nviews > 0, regions=len(idx.regions), views=nviews, loops=len(idx.loops),
          circles=len(idx.circles), dims=len(idx.dims), warnings=idx.warnings)
    if nviews == 0:
        return finish(error="뷰 영역 없음")

    # S2
    t0 = time.time()
    if plan is None and plan_fn is not None:
        try:
            plan = plan_fn(idx, out)
        except Exception as e:  # noqa: BLE001
            stage("S2", t0, False, error=f"{type(e).__name__}: {e}")
            return finish(error="S2 해석 계획 실패")
    if plan is None:
        stage("S2", t0, False, error="계획 없음")
        return finish(error="계획 없음(plan 또는 plan_fn 필요)")
    try:
        plan = normalize(plan)
    except Exception as e:  # noqa: BLE001
        stage("S2", t0, False, error=f"형식: {e}")
        return finish(error="계획 형식 오류")
    _dump(out / "plan.json", plan)
    errs = check_plan(plan, idx)
    stage("S2", t0, not errs, errors=errs, parts=len(plan.get("parts", [])))
    if errs:
        return finish(error="계획 검사 실패: " + "; ".join(errs))
    parts = plan["parts"]
    if len(parts) > 1:
        rep.setdefault("warnings", []).append(f"부품 {len(parts)}개 중 첫 부품만 처리(조립은 단품 G2 뒤)")

    # S3·S4
    t0 = time.time()
    try:
        shape, binder = build_part(parts[0], idx)
    except (ShapeError, P.PartError, ValueError, KeyError) as e:
        stage("S3", t0, False, error=str(e))
        return finish(error=f"S3/S4 형상 생성 실패: {e}")
    bound = {"values": binder.values, "notes": binder.notes,
             "unbound": [k for k, x in binder.values.items() if x.get("source") is None]}
    _dump(out / "bound.json", bound)
    stage("S3", t0, True, values=len(binder.values), notes=len(binder.notes))
    t0 = time.time()
    try:
        mesh = shape_mesh(shape)
        mesh.export(str(out / "model.glb"))
    except Exception as e:  # noqa: BLE001
        stage("S4", t0, False, error=f"{type(e).__name__}: {e}")
        return finish(error="S4 메시 생성 실패")
    _dump(out / "shape.json", shape)
    stage("S4", t0, True, kind=shape["kind"], faces=int(len(mesh.faces)), volume=round(float(mesh.volume), 3),
          watertight=bool(mesh.is_watertight))

    # S5
    t0 = time.time()
    v = verify(shape, idx)
    _dump(out / "verify.json", v)
    stage("S5", t0, True, passed=v["pass"], summary=v["summary"])
    return finish(ok=True, **{"pass": v["pass"], "summary": v["summary"], "kind": shape["kind"]})
