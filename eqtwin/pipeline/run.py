"""전체 통로(pipeline-1.0): 도면 묶음(DXF) → 판단 자리 → 설비 명세 → 3D 조립 → 자기 대조.

흐름(계획서 3.2): 파싱 → A(도면 이해)·B(유닛 구성) 자리 → C(형상)·D(배치·운동) 자리 → 명세 작성·검사
→ 3D → 대조. 채택되지 않은 자리는 사람 확인 큐에 올리고, 형식이 맞는 제안이 있으면 임시값으로 쓰며
open_issues에 남긴다. 어느 자리에서 막혀도 통로는 멈추지 않는다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from ..geom.build import Assembly, GeomError
from ..io.dxf_parser import parse_dxf
from ..sites.base import SiteInput
from ..sites.io_models import S02Out, S04Out, S05Out, S07Out, S17Out
from ..sites.policy import SiteRunner
from ..sites.rules.sheet_rules import unit_id_from_item
from ..spec.schema import (Attach, Equipment, EquipmentSpec, Joint, OpenIssue, Provenance, Repeat, Shape,
                           Unit)
from ..spec.validate import validate_spec
from ..verify.compare import SheetInput, compare_sheet
from . import context as C

PIPELINE_VERSION = "pipeline-1.0"


@dataclass
class SiteOutcome:
    site: str
    scope: str
    accepted: bool
    provisional: bool
    call_id: Optional[str]
    confidence: Optional[float]


@dataclass
class PipelineResult:
    bundle: C.Bundle
    board: C.Board
    runner: SiteRunner
    spec: Optional[EquipmentSpec] = None
    base_spec: Optional[EquipmentSpec] = None      # 자리 결과로 쓴 명세(사람 수정·진단 루프 전)
    site_issues: List[OpenIssue] = field(default_factory=list)
    edit_error: Optional[str] = None
    outcomes: List[SiteOutcome] = field(default_factory=list)
    issues: List[OpenIssue] = field(default_factory=list)
    verify: List[dict] = field(default_factory=list)
    diag: Optional[dict] = None
    validation: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    seconds: float = 0.0
    error: Optional[str] = None

    def summary(self) -> dict:
        acc = [o for o in self.outcomes if o.accepted]
        return {
            "equipment": self.bundle.eq_id, "sheets": [s.stem for s in self.bundle.sheets],
            "units": len(self.spec.units) if self.spec else 0,
            "site_calls": len(self.outcomes), "accepted": len(acc),
            "provisional": sum(o.provisional for o in self.outcomes),
            "human_queue": len(self.runner.queue.items),
            "open_issues": len(self.issues),
            "verify_ok": sum(1 for v in self.verify if v.get("ok")),
            "verify_sheets": len(self.verify),
            "min_view_iou": min((v.get("min_view_iou", 0.0) for v in self.verify if not v.get("error")), default=None),
            "diag": None if self.diag is None else {k: self.diag[k] for k in (
                "status", "reason", "iterations", "initial_defect", "final_defect", "accepted", "rolled_back")},
            "edit_error": self.edit_error,
            "validation_errors": self.validation, "skipped_sheets": self.skipped, "seconds": round(self.seconds, 2), "error": self.error,
        }


class Pipeline:
    def __init__(self, runner: SiteRunner, verify: bool = True, diag: bool = False, max_iter: int = 5):
        self.runner = runner
        self.do_verify = verify
        self.do_diag = diag
        self.max_iter = max_iter

    # ---- 자리 실행 -------------------------------------------------------------------
    def _run(self, res: PipelineResult, site: str, scope: str, ctx: Optional[dict]) -> Optional[dict]:
        if ctx is None:
            return None
        try:
            d = self.runner.run(SiteInput(site_id=site, scope_id=scope, context=ctx))
        except KeyError as e:
            res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site=site, message=f"{scope} 입력 누락 {e}"))
            return None
        out, prov, call = None, False, d.call
        if d.accepted:
            out = d.output.model_dump(mode="json")
        else:
            # 사람 큐에 올라가도, 형식을 통과한 마지막 제안이 있으면 임시값으로 쓴다
            call = next((c for c in reversed(self.runner.log.calls) if c.site_id == site and c.scope_id == scope
                         and c.output is not None and not c.errors), d.call)
            if call is not None and call.output is not None and not call.errors:
                out = self.runner.reg.output_model(site).model_validate(call.output).model_dump(mode="json")
                prov = True
        cid = call.call_id if call is not None else None
        res.outcomes.append(SiteOutcome(site, scope, d.accepted, prov, cid,
                                        call.confidence if call is not None else None))
        if not d.accepted:
            unit = scope.split(":", 1)[1] if scope.startswith("unit:") else None
            msg = ("확인 필요(신뢰도 미달, 임시값 사용)" if prov else "답 없음(사람 확인 큐)") + f": {scope}"
            res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site=site, unit=unit, message=msg))
        res.board.put(site, scope, out, cid)
        return out

    # ---- 유닛 이름 확정 ---------------------------------------------------------------
    @staticmethod
    def _rename(board: C.Board, sd: C.SheetData) -> Dict[str, str]:
        """임시 키(G01…) → 최종 키. 반복 묶음은 대표 id@순번, 그 밖은 풍선 번호에서 U+번호(D-036)."""
        sc = sd.scope
        s07 = board.get("S07", sc)
        if not s07:
            return {}
        s10 = board.get("S10", sc) or {"links": []}
        s12 = board.get("S12", sc) or {"groups": []}
        ren: Dict[str, str] = {}
        for gr in s12["groups"]:
            for i, k in enumerate(gr["instances"]):
                ren[k] = f"{gr['template']}@{i}"
        taken = set(ren.values())
        for l in s10["links"]:
            k = l.get("unit_key")
            item = l.get("bom_item") or l.get("balloon")
            if not k or k in ren or not item:
                continue
            uid = unit_id_from_item(item)
            if uid in taken:
                continue
            ren[k] = uid
            taken.add(uid)
        s07 = dict(s07, units=[dict(u, unit_key=ren.get(u["unit_key"], u["unit_key"])) for u in s07["units"]])
        board.data["S07"][sc] = s07
        board.data.setdefault("S10", {})[sc] = {"links": [dict(l, unit_key=ren.get(l["unit_key"], l["unit_key"]))
                                                          for l in s10["links"]]}
        board.data.setdefault("S12", {})[sc] = {"groups": [dict(gr, instances=[ren.get(k, k) for k in gr["instances"]])
                                                           for gr in s12["groups"]]}
        return ren

    # ---- 본 흐름 ----------------------------------------------------------------------
    def run(self, paths: Sequence, edits: Optional[Sequence[dict]] = None) -> PipelineResult:
        t0 = time.time()
        from .prep import SheetSource, crop_ir
        sheets, skipped = [], []
        srcs = [p if isinstance(p, SheetSource) else SheetSource(Path(p)) for p in paths]
        for s in sorted(srcs, key=lambda s: s.stem):
            try:
                ir = parse_dxf(Path(s.path)).ir
                if s.crop is not None:   # 설비 범위(prep.json crop): 상자 안 도형만 남긴다
                    ir = crop_ir(ir, s.crop)
                sheets.append(C.SheetData(Path(s.path).with_name(s.stem + Path(s.path).suffix), ir))
            except Exception as e:  # 읽지 못한 도면은 건너뛰고 기록한다
                skipped.append(f"{Path(s.path).name}: {type(e).__name__}: {e}")
        b = C.Bundle(sheets)
        res = PipelineResult(bundle=b, board=C.Board(), runner=self.runner, skipped=skipped)
        for i, msg in enumerate(skipped):
            res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", message=f"도면 읽기 실패, 건너뜀: {msg}"))
        if not sheets:
            res.error = "읽을 수 있는 도면 없음"
            res.seconds = time.time() - t0
            return res
        try:
            self._sheet_sites(res)
            self._equipment_sites(res)
            res.base_spec = self._write_spec(res)
            res.site_issues = list(res.issues)
            self.finish(res, edits)
        except Exception as e:  # 통로는 멈추지 않는다: 오류는 결과에 남긴다
            import traceback
            res.error = f"{type(e).__name__}: {e}"
            res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", message="통로 오류: " + res.error
                                        + " | " + traceback.format_exc(limit=3).splitlines()[-1]))
        res.seconds = time.time() - t0
        return res

    def finish(self, res: PipelineResult, edits: Optional[Sequence[dict]] = None) -> PipelineResult:
        """기본 명세 + 사람 수정(edits) → 명세 검사 → 자기 대조 → (설정 시) 진단 루프.

        자리를 다시 돌리지 않으므로 작업대에서 명세를 고칠 때 이 단계만 다시 한다. CLI(--edits)도 같은 함수를 지난다.
        """
        from ..diag.patch import PatchError
        from ..spec.edit import apply_human_edits
        res.issues = list(res.site_issues)
        res.diag, res.verify, res.edit_error = None, [], None
        spec = res.base_spec
        if spec is not None and edits:
            try:
                spec = apply_human_edits(spec, edits)
                paths = ", ".join(o["path"] for o in list(edits)[:6]) + (" …" if len(edits) > 6 else "")
                res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="human",
                                            message=f"사람 명세 수정 {len(edits)}건: {paths}"))
            except PatchError as e:
                res.edit_error = str(e)
                res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="human",
                                            message=f"사람 명세 수정 적용 실패(수정 전 명세 사용): {e}"))
        res.spec = spec.model_copy(update={"open_issues": list(res.issues)}) if spec is not None else None
        res.validation = [f"{i.code} {i.unit}: {i.message}" for i in validate_spec(res.spec).issues] if res.spec else []
        if self.do_verify and res.spec is not None:
            res.verify = self._self_verify(res)
            if self.do_diag and not all(v.get("ok") for v in res.verify):
                self._diagnose(res)
        return res

    def _sheet_sites(self, res: PipelineResult) -> None:
        bd = res.board
        for sd in res.bundle.sheets:
            sc = sd.scope
            self._run(res, "S05", sc, C.ctx_s05(sd, bd))
            self._run(res, "S02", sc, C.ctx_s02(sd, bd))
            self._run(res, "S01", sc, C.ctx_s01(sd, bd))
            self._run(res, "S06", sc, C.ctx_s06(sd, bd))
            self._run(res, "S04", sc, C.ctx_s04(sd, bd))
            self._run(res, "S03", sc, C.ctx_s03(sd, bd))
            self._run(res, "S07", sc, C.ctx_s07(sd, bd))
            self._run(res, "S09", sc, C.ctx_s09(sd, bd))
            self._run(res, "S10", sc, C.ctx_s10(sd, bd))
            self._run(res, "S12", sc, C.ctx_s12(sd, bd))
            ren = self._rename(bd, sd)
            left = [u["unit_key"] for u in (bd.get("S07", sc) or {"units": []})["units"] if u["unit_key"] not in ren.values()]
            for k in left:
                res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="S10",
                                            message=f"{sc} 유닛 {k}: 풍선·반복 근거가 없어 이름을 정하지 못함"))

    def _equipment_sites(self, res: PipelineResult) -> None:
        b, bd = res.bundle, res.board
        self._run(res, "S11", b.eq_scope, C.ctx_s11(b, bd))
        self._run(res, "S17", b.eq_scope, C.ctx_s17(b, bd))
        uids = C.unit_ids(b, bd)
        for uid in uids:
            self._run(res, "S13", f"unit:{uid}", C.ctx_s13(b, bd, uid))
        for uid in uids:
            us = f"unit:{uid}"
            self._run(res, "S14", us, C.ctx_s14(b, bd, uid))
            self._run(res, "S16", us, C.ctx_s16(b, bd, uid))
            self._run(res, "S15", us, C.ctx_s15(b, bd, uid))
            self._run(res, "S08", us, self._ctx_s08(b, bd, uid))
            self._run(res, "S20", us, self._ctx_s20(b, bd, uid))
        for uid in uids:
            self._run(res, "S19", f"unit:{uid}", C.ctx_s19(b, bd, uid))
        for uid in uids:
            self._run(res, "S21", f"unit:{uid}", C.ctx_s21(b, bd, uid))
        for uid in uids:
            self._run(res, "S18", f"unit:{uid}", C.ctx_s18(b, bd, uid))

    @staticmethod
    def _bom_row(b: C.Bundle, bd: C.Board, uid: str) -> Optional[dict]:
        return C.ctx_s15(b, bd, uid)["bom_row"]

    def _ctx_s08(self, b, bd, uid) -> dict:
        return C.ctx_s08(b, bd, uid)

    def _ctx_s20(self, b, bd, uid) -> dict:
        return C.ctx_s20(b, bd, uid)

    # ---- 명세 작성 -----------------------------------------------------------------
    def _write_spec(self, res: PipelineResult) -> EquipmentSpec:
        b, bd = res.bundle, res.board
        ga = C.ga_sheet(b, bd)
        dims = {d.id: d for d in ga.ir.dimensions} if ga else {}
        title = (bd.get("S06", ga.scope) if ga else None) or {}
        eq = Equipment(id=b.eq_id, name=title.get("equipment_name") or title.get("title") or b.eq_id,
                       drawing_refs=[s.stem for s in b.sheets])
        units: List[Unit] = []
        groups = {gr["template"]: gr for gr in (bd.get("S12", ga.scope) or {"groups": []})["groups"]} if ga else {}
        uids = C.unit_ids(b, bd)
        for uid in uids:
            us = f"unit:{uid}"
            prov: Dict[str, str] = {}

            def cid(site):
                c = bd.calls.get((site, us))
                if c:
                    prov[{"S13": "shape", "S18": "attach", "S19": "parent", "S20": "joint.type", "S21": "joint.range",
                          "S08": "name", "S15": "shape.library", "S14": "shape.dims", "S16": "shape.filled"}[site]] = c
            for s in ("S08", "S13", "S14", "S15", "S16", "S18", "S19", "S20", "S21"):
                cid(s)
            s13 = bd.get("S13", us)
            if not s13:
                res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="S13", unit=uid,
                                            message="형상 없음 → 명세에서 뺌"))
                continue
            shape = {"kind": s13["shape"]["kind"], "params": dict(s13["shape"]["params"])}
            if shape["kind"] == "box":
                shape["params"]["size"] = list(shape["params"]["size"])
            for l in (bd.get("S14", us) or {"links": []})["links"]:
                d = dims.get(l["dim_id"])
                if d is None or d.measurement is None:
                    continue
                v = round(float(d.measurement), 3)
                p = l["param"]
                if p.startswith("size[") and shape["kind"] == "box":
                    shape["params"]["size"][int(p[5])] = v
                elif p == "radius":
                    shape["params"]["radius"] = round(v / 2, 3) if d.dimtype == "diameter" else v
                elif p == "height":
                    shape["params"]["height"] = v
            row = self._bom_row(b, bd, uid)
            s08 = bd.get("S08", us) or {}
            s20 = bd.get("S20", us) or {"type": "fixed", "axis": None}
            s21 = bd.get("S21", us)
            joint = Joint(type=s20["type"], axis=s20.get("axis"),
                          range=tuple(s21["range"]) if s21 else None, home=(s21 or {}).get("home", 0.0))
            parent = (bd.get("S19", us) or {}).get("parent")
            rep = None
            gr = groups.get(uid)
            if gr and len(gr["instances"]) > 1:
                pg = groups.get(parent) if parent else None
                inherits = pg is not None and len(pg["instances"]) == len(gr["instances"]) and \
                    all(abs(a - c) <= 0.5 for a, c in zip(pg["pitch"], gr["pitch"]))
                if not inherits:
                    rep = Repeat(count=len(gr["instances"]), pitch=tuple(gr["pitch"]))
            s18 = bd.get("S18", us) or {"pos": [0.0, 0.0, 0.0], "rot": [0.0, 0.0, 0.0]}
            confs = [o.confidence for o in res.outcomes if o.scope == us and o.confidence is not None]
            units.append(Unit(
                id=uid, name=s08.get("name") or (row or {}).get("name") or uid,
                function_class=s08.get("function_class", "other"), parent=parent,
                attach=Attach(pos=tuple(s18["pos"]), rot=tuple(s18.get("rot", (0.0, 0.0, 0.0)))),
                shape=Shape(**shape), joint=joint, repeat=rep,
                bom_items=[str(row["item"])] if row else [], provenance=Provenance(fields=prov),
                confidence=round(min(confs), 3) if confs else None))
        return EquipmentSpec(equipment=eq, units=units, open_issues=list(res.issues))

    # ---- 자기 대조 -----------------------------------------------------------------
    def _sheet_sources(self, res: PipelineResult) -> List[tuple]:
        """도면마다 (이름, SheetSrc) 또는 (이름, 오류 문자열)."""
        from ..diag.report import SheetSrc
        b, bd = res.bundle, res.board
        out = []
        asms = C.assemblies(b, bd)
        fr = bd.get("S17", b.eq_scope)
        for sd in b.sheets:
            sc = sd.scope
            st = C.sheet_type(b, sd, bd)
            root = None
            if st == "assembly":
                root = next((r for r, m in asms.items() if set(m) == {u["unit_key"].split("@")[0]
                                                                     for u in C.units_of(sd, bd)}), None)
                if root is None:
                    out.append((sd.stem, "조립도 기준 유닛 없음"))
                    continue
            try:
                si = SheetInput(sheet_no=sd.stem, root_unit=root,
                                views=S02Out.model_validate(bd.get("S02", sc)).views,
                                view_scales=S04Out.model_validate(bd.get("S04", sc)).view_scales,
                                units=S07Out.model_validate(bd.get("S07", sc)),
                                layer_roles=S05Out.model_validate(bd.get("S05", sc)),
                                origin=S17Out.model_validate(fr) if (fr and st == "ga") else None)
                out.append((sd.stem, SheetSrc(sd.ir, si)))
            except (KeyError, ValueError, TypeError) as e:
                out.append((sd.stem, f"{type(e).__name__}: {e}"))
        return out

    def _self_verify(self, res: PipelineResult) -> List[dict]:
        out = []
        for stem, src in self._sheet_sources(res):
            if isinstance(src, str):
                out.append({"sheet": stem, "error": src, "ok": False})
                continue
            try:
                asm = Assembly(res.spec, src.si.root_unit)
                r = compare_sheet(asm, src.ir, src.si)
                d = {"sheet": stem, "ok": r.ok, "min_view_iou": round(r.min_view_iou, 6),
                     "flagged": [(u.view, u.key, u.status) for u in r.flagged], "error": r.error}
            except (GeomError, KeyError, ValueError, TypeError) as e:
                d = {"sheet": stem, "ok": False, "error": f"{type(e).__name__}: {e}"}
            out.append(d)
        return out

    # ---- 진단 루프(R7) ---------------------------------------------------------------
    def _diagnose(self, res: PipelineResult) -> None:
        from ..diag.loop import run_loop
        srcs = [s for _, s in self._sheet_sources(res) if not isinstance(s, str)]
        if not srcs:
            return
        lr = run_loop(res.spec, srcs, self.runner, max_iter=self.max_iter, scope=f"run:{res.bundle.eq_id}")
        res.diag = lr.summary()
        for a in lr.attempts:
            if a.action == "accepted":
                paths = ", ".join(o["path"] for o in a.patch[:6]) + (" …" if len(a.patch) > 6 else "")
                res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="S23",
                                            message=f"진단 루프 {a.iteration}회차 수정({a.s23_by}): {paths}"))
        if lr.status != "pass":
            res.issues.append(OpenIssue(id=f"I{len(res.issues) + 1:03d}", site="S24",
                                        message=f"진단 루프 사람 이관: {lr.reason}"))
        res.spec = lr.spec.model_copy(update={"open_issues": list(res.issues)})
        res.verify = self._self_verify(res)


def default_runner(fixture_labels: Optional[Dict] = None, log_path: Optional[Path] = None,
                   llm=None, rule_fallback: bool = False) -> SiteRunner:
    """규칙 resolver + (있으면) fixture + (있으면) llm resolver.

    LLM 자리(S08 이름·기능, S20 관절 종류): fixture > llm > 사람 확인 큐 순서.
    규칙 자리: 규칙 → (rule_fallback이면) llm → 사람 확인 큐. llm은 프롬프트 파일이 있는 자리만 답한다.
    """
    from ..sites.policy import CallLog
    from ..sites.registry import SiteRegistry
    from ..sites.resolvers import FixtureResolver, RuleResolver
    from ..sites.rules import default_rules
    reg = SiteRegistry.load()
    resolvers = {"rule": RuleResolver(default_rules())}
    overrides = {}
    if llm is not None:
        resolvers["llm"] = llm
    for s in ("S08", "S20"):
        overrides[s] = (["fixture"] if fixture_labels is not None else []) + (["llm"] if llm is not None else []) + ["human"]
    if fixture_labels is not None:
        resolvers["fixture"] = FixtureResolver(fixture_labels)
    for s in default_rules():
        overrides.setdefault(s, ["rule"] + (["llm"] if llm is not None and rule_fallback else []) + ["human"])
    if llm is not None:
        overrides["S26"] = ["rule", "llm", "human"]   # 처리 가능성: 규칙이 확신 못 하면 LLM이 그림을 보고 판정
    return SiteRunner(reg, resolvers, log=CallLog(log_path), overrides=overrides)


def unit_trace(res: PipelineResult) -> dict:
    """유닛이 어느 단계에서 0이 됐는지 보는 숫자: 도면별 엔티티 수, 도면 종류(S01), 뷰 수(S02),
    유닛 영역 수(S07, 미정이면 None), 사람 확인 대기 자리. 도면 글자·좌표는 넣지 않는다."""
    bd = res.board
    sheets = []
    for sd in res.bundle.sheets:
        sc = sd.scope
        s01, s02, s07 = bd.get("S01", sc), bd.get("S02", sc), bd.get("S07", sc)
        sheets.append({
            "entities": len(sd.ir.entities),
            "sheet_type": (s01 or {}).get("sheet_type"),
            "views": len(s02["views"]) if s02 else None,
            "units": len(s07["units"]) if s07 else None,
            "queued": sorted({v.site_id for v in res.runner.queue.items.values() if v.scope_id == sc}),
        })
    unnamed = sum(1 for i in res.site_issues if i.site == "S10" and "이름을 정하지 못함" in i.message)
    if not sheets or sum(s["entities"] for s in sheets) == 0:
        stage = "파싱: 읽은 도형 0개(모델 공간이 비었거나 외부 참조·도면 영역(배치)에만 그려짐)"
    elif all(s["sheet_type"] == "excluded" for s in sheets):
        stage = "도면 종류(S01): 모든 도면이 제외(excluded)로 판정"
    elif all(not s["views"] for s in sheets):
        stage = "뷰 나누기(S02): 뷰를 찾지 못함"
    elif all(s["units"] is None for s in sheets):
        stage = "유닛 영역(S07): 결과 미정(사람 확인 대기)"
    elif all(not s["units"] for s in sheets):
        stage = "유닛 영역(S07): 유닛 0개로 판정(풍선·부품표·반복 근거 없음)"
    elif unnamed:
        stage = (f"유닛 이름(S10): 유닛 영역 {sum(s['units'] or 0 for s in sheets)}개를 찾았으나 {unnamed}개가 "
                 f"풍선·부품표·반복 근거가 없어 이름을 못 정해 명세에서 빠짐")
    else:
        stage = "명세 작성: 유닛 영역은 있으나 명세로 넘어오지 못함(report.json issues 확인)"
    return {"sheets": sheets, "human_queue": len(res.runner.queue.items), "unnamed": unnamed, "stage": stage}


def no_units_message(trace: dict) -> str:
    ss = trace["sheets"]
    def j(key):
        return "/".join("미정" if s[key] is None else str(s[key]) for s in ss)
    return (f"유닛 0개 — 3D(glb) 생략 [NO_UNITS]. 막힌 단계: {trace['stage']}. "
            f"도면 {len(ss)}장: 도형 {j('entities')}, 종류 {j('sheet_type')}, 뷰 {j('views')}, "
            f"S07 유닛 {j('units')}, 사람 확인 {trace['human_queue']}건")
