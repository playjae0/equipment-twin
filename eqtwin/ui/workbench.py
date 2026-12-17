"""작업대 상태와 동작. 화면(FastAPI)과 떨어져 있어 시험에서 바로 부를 수 있다.

화면의 모든 버튼은 이 클래스의 메서드 하나에 대응한다(docs/handoff/07_작업대_점검표.md).
결과 계산은 CLI와 같은 eqtwin.pipeline.session 함수를 쓴다.
"""
from __future__ import annotations

import json
import math
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import ROOT
from ..diag.patch import PatchError
from ..geom.build import Assembly, GeomError
from ..io.dwg import explain, scan_input
from ..pipeline import context as C
from ..pipeline.session import (ANSWERS_FILE, EDITS_FILE, RunOptions, Session, load_json_file, run_bundle,
                                full_summary, write_outputs)
from ..sites.base import Proposal
from ..spec.edit import EDIT_FIELDS, edit_fields, unit_edit_ops
from .cards import summarize
from .regions import BOX_SITES

CTX_PREVIEW_CHARS = 4000
PREP_ANSWERS_FILE = "prep_answers.json"
CIRCLE_SEGS = 48


class WorkbenchError(ValueError):
    pass


def _r(v: float, nd: int = 3) -> float:
    return round(float(v), nd)


def skeleton(schema: dict, defs: Optional[dict] = None) -> Any:
    """JSON schema → 빈 값 틀(사람 답 입력 칸 초기값)."""
    defs = defs if defs is not None else schema.get("$defs", {})
    if "$ref" in schema:
        return skeleton(defs[schema["$ref"].split("/")[-1]], defs)
    if "default" in schema:
        return schema["default"]
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    if "anyOf" in schema:
        opts = schema["anyOf"]
        if any(o.get("type") == "null" for o in opts):
            return None
        return skeleton(opts[0], defs)
    t = schema.get("type")
    if t == "object":
        req = schema.get("required", [])
        return {k: skeleton(v, defs) for k, v in schema.get("properties", {}).items() if k in req}
    if t == "array":
        if "prefixItems" in schema:
            return [skeleton(x, defs) for x in schema["prefixItems"]]
        return []
    return {"string": "", "number": 0.0, "integer": 0, "boolean": False}.get(t)


class Workbench:
    """열린 설비 1대. 작업 폴더(work)에 CLI와 같은 출력 파일을 저장한다."""

    def __init__(self, cfg: dict, work_root: Path):
        self.cfg = cfg
        self.work_root = Path(work_root)
        self.lock = threading.RLock()
        self.ses: Optional[Session] = None
        self.work: Optional[Path] = None
        self.q: Dict[str, float] = {}
        self._sheet_cache: Dict[str, dict] = {}
        self._thumb_ir: Dict[str, Any] = {}
        self._convert = None   # 마지막 DWG 변환 결과(ConvertReport)

    # ---- 도면 고르기(흐름 ①②③) ------------------------------------------------------
    def _work_of(self, src: Path) -> Path:
        return self.work_root / Path(src).name

    def _dxf_dir(self, src: Path) -> Path:
        from ..io.dwg import prepare_drawings
        src = Path(src)
        scan = scan_input(src)
        if scan["reason"]:
            raise WorkbenchError(explain(scan))
        dxf_dir, rep = prepare_drawings(src, self._work_of(src), self.cfg.get("dwg") or {})
        self._convert = rep
        if rep is not None and rep.failed:
            log = self._work_of(src) / "dxf" / "convert.json"
            print(f"[작업대] {rep.message()} — 변환 기록 {log}", flush=True)
            if not any(Path(dxf_dir).glob("*.dxf")):
                hint = " — dwg.converter·도구 경로 설정 확인(python run.py selftest)" \
                    if "DWG_TOOL_MISSING" in rep.codes() else f" — 변환 기록 {log}"
                raise WorkbenchError(rep.message() + hint)
        return Path(dxf_dir)

    def _missing(self, file: str) -> str:
        info = self._convert_info()
        bad = [x for x in (info or {}).get("failed", []) if Path(x["file"]).stem == Path(file).stem]
        return f"도면 없음: {file}" + (f" (DXF 변환 실패 {bad[0]['code']})" if bad else "")

    def _convert_info(self) -> Optional[dict]:
        """마지막 변환 결과(화면용): 개수·코드·실패 안내 한 줄. DWG가 없었으면 None."""
        rep = getattr(self, "_convert", None)
        if rep is None:
            return None
        return {"total": len(rep.items), "ok": rep.ok, "codes": rep.codes(), "message": rep.message(),
                "failed": [{"file": i.src, "code": i.code} for i in rep.failed]}

    def survey(self, src: Path, llm: Optional[str] = None) -> dict:
        """폴더 도면 조사(CLI `prep`과 같은 함수). 저장된 prep.json이 있으면 그것을, 없으면 제안을 함께 돌려준다."""
        from ..cli import _llm_resolver
        from ..pipeline.prep import PREP_FILE, PrepError, load_prep
        from ..pipeline.survey import survey, write_survey
        src = Path(src)
        with self.lock:
            dxf_dir = self._dxf_dir(src)
            work = self._work_of(src)
            work.mkdir(parents=True, exist_ok=True)
            try:
                resolver = _llm_resolver(self.cfg, llm, work / "prep", None, None)
            except Exception as e:  # noqa: BLE001
                raise WorkbenchError(f"LLM 설정: {e}") from None
            answers = load_json_file(work / PREP_ANSWERS_FILE, {})
            sv = survey(dxf_dir, self.cfg, llm=resolver, answers=answers)
            sv["src"] = str(src)
            sv["convert"] = self._convert_info()
            write_survey(sv, work)
            saved = None
            if (work / PREP_FILE).exists():
                try:
                    saved = load_prep(work / PREP_FILE)
                except PrepError as e:
                    sv["saved_prep_error"] = str(e)
            sv["saved_prep"] = saved
            sv["answers"] = answers
            return sv

    def survey_answer(self, src: Path, key: str, output: Optional[dict]) -> dict:
        """처리 가능성(S26) 사람 판정 저장(None이면 지움) 후 다시 조사."""
        from ..sites.registry import SiteRegistry
        if not key.startswith("S26|sheet:"):
            raise WorkbenchError(f"처리 가능성 항목이 아님: {key}")
        work = self._work_of(src)
        answers = load_json_file(work / PREP_ANSWERS_FILE, {})
        if output is None:
            answers.pop(key, None)
        else:
            try:
                answers[key] = SiteRegistry.load().output_model("S26").model_validate(output).model_dump(mode="json")
            except Exception as e:  # noqa: BLE001
                raise WorkbenchError(f"판정 형식 오류: {e}") from None
        work.mkdir(parents=True, exist_ok=True)
        (work / PREP_ANSWERS_FILE).write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
        return self.survey(src)

    def save_prep(self, src: Path, prep: dict) -> dict:
        """사람이 확정한 고르기·범위 저장 → <작업 폴더>/prep.json (CLI --prep과 같은 파일)."""
        from ..pipeline.prep import PREP_FILE, PrepError, check_prep, save_prep, sources_from_prep
        src = Path(src)
        try:
            check_prep(prep)
            sources_from_prep(self._dxf_dir(src), prep)
        except PrepError as e:
            raise WorkbenchError(str(e)) from None
        if not prep["sheets"]:
            raise WorkbenchError("고른 도면이 없음 — 3D로 만들 도면을 하나 이상 고르세요")
        p = save_prep(self._work_of(src) / PREP_FILE, prep)
        return {"saved": str(p), "sheets": len(prep["sheets"]),
                "cropped": sum(1 for x in prep["sheets"] if x.get("crop"))}

    def clear_prep(self, src: Path) -> dict:
        from ..pipeline.prep import PREP_FILE
        p = self._work_of(src) / PREP_FILE
        if p.exists():
            p.unlink()
        return {"cleared": True}

    def thumb(self, src: Path, file: str, box: Optional[List[float]] = None, px: Optional[int] = None) -> bytes:
        """도면 고르기 미리보기 PNG(전체 또는 상자 부분)."""
        import tempfile
        from ..io.dxf_parser import parse_dxf
        from ..io.render import render_ir
        if Path(file).name != file:
            raise WorkbenchError(f"파일 이름만: {file}")
        p = self._dxf_dir(src) / file
        if p.suffix.lower() == ".dwg":
            p = p.with_suffix(".dxf")
        if not p.exists():
            raise WorkbenchError(self._missing(file))
        px = int(px or (self.cfg.get("prep") or {}).get("thumb_px", 360))
        key = (str(p), p.stat().st_mtime)
        if self._thumb_ir.get("key") != key:
            self._thumb_ir = {"key": key, "ir": parse_dxf(p).ir}
        with tempfile.TemporaryDirectory() as td:
            out = render_ir(self._thumb_ir["ir"], Path(td) / "t.png", region=tuple(box) if box else None,
                            px=max(120, min(px, 1600)), show_text=False)
            return Path(out).read_bytes()

    # ---- 열기·실행 -----------------------------------------------------------------
    def open(self, src: Path, opts: RunOptions, resume: bool = True, use_prep: bool = True) -> dict:
        """설비 폴더를 연다. resume이면 작업 폴더에 남은 사람 답·수정을 이어서 쓴다.

        use_prep이고 작업 폴더에 prep.json(도면 고르기 저장)이 있으면 그 도면·범위만 쓴다(CLI --prep과 같음).
        """
        from ..pipeline.prep import PREP_FILE
        src = Path(src)
        scan = scan_input(src)
        if scan["reason"]:
            raise WorkbenchError(explain(scan))
        work = self.work_root / src.name
        answers = load_json_file(work / ANSWERS_FILE, {}) if resume else {}
        edits = load_json_file(work / EDITS_FILE, []) if resume else []
        if use_prep and opts.prep is None and (work / PREP_FILE).exists():
            opts.prep = str(work / PREP_FILE)
        elif not use_prep:
            opts.prep = None
        return self._run(src, opts, answers, edits, work)

    def _run(self, src: Path, opts: RunOptions, answers: dict, edits: list, work: Path) -> dict:
        with self.lock:
            try:
                ses = run_bundle(src, self.cfg, opts, answers=answers, edits=edits, out=work)
            except FileNotFoundError as e:
                raise WorkbenchError(str(e)) from None
            self.ses, self.work, self.q = ses, work, {}
            self._sheet_cache = {}
            self._asm = None
            self.save()
            return self.state()

    def rerun(self) -> dict:
        """사람 답을 반영해 자리부터 다시 실행한다(사람 수정도 다시 적용)."""
        s = self._need()
        return self._run(s.src, s.options, dict(s.answers), list(s.edits), self.work)

    def save(self) -> dict:
        s = self._need()
        return write_outputs(s, self.work)

    def _need(self) -> Session:
        if self.ses is None:
            raise WorkbenchError("열린 설비가 없음")
        return self.ses

    @property
    def res(self):
        return self._need().result

    def state(self) -> dict:
        if self.ses is None:
            return {"opened": False}
        s = self.ses
        return {"opened": True, "src": str(s.src), "work": str(self.work), "options": s.options.to_dict(),
                "summary": full_summary(s.result, s.prep), "answers": len(s.answers), "edits": len(s.edits),
                "edit_error": s.result.edit_error,
                "files": sorted(p.name for p in self.work.iterdir() if p.is_file()) if self.work.exists() else []}

    # ---- 도면 ---------------------------------------------------------------------
    def sheets(self) -> List[dict]:
        res = self.res
        out = []
        for sd in res.bundle.sheets:
            out.append({"stem": sd.stem, "type": C.sheet_type(res.bundle, sd, res.board),
                        "extents": list(sd.ir.sheet.extents or (0, 0, 1, 1)),
                        "units": len(C.units_of(sd, res.board))})
        return out

    def sheet(self, stem: str) -> dict:
        """도면 1장의 선(폴리라인)·치수·글자와 유닛↔엔티티 대응. 화면은 이것을 SVG로 그린다."""
        if stem in self._sheet_cache:
            return self._sheet_cache[stem]
        res = self.res
        sd = res.bundle.sheet(stem)
        if sd is None:
            raise WorkbenchError(f"도면 없음: {stem}")
        owner: Dict[str, str] = {}
        units = []
        for u in C.units_of(sd, res.board):
            ids = sorted({e for v in u["view_entities"].values() for e in v})
            for e in ids:
                owner[e] = u["unit_key"]
            units.append({"key": u["unit_key"], "unit": u["unit_key"].split("@")[0], "entities": ids,
                          "bboxes": [[_r(x, 2) for x in bb] for bb in u["view_bbox"].values()]})
        ents = []
        for e in sd.ir.entities:
            polys = self._polylines(e)
            if polys:
                ents.append({"id": e.id, "u": owner.get(e.id), "p": polys})
        dims = []
        for d in sd.ir.dimensions:
            pts = [[_r(p[0], 2), _r(p[1], 2)] for p in d.defpoints]
            if pts:
                dims.append({"id": d.id, "p": pts, "t": None if d.measurement is None else f"{d.measurement:g}"})
        texts = [{"id": t.id, "x": _r(t.insert[0], 2), "y": _r(t.insert[1], 2), "h": _r(t.height or 2.5, 2),
                  "r": _r(t.rotation, 1), "t": t.text} for t in sd.ir.texts]
        views = (res.board.get("S02", sd.scope) or {"views": []})["views"]
        d = {"stem": stem, "type": C.sheet_type(res.bundle, sd, res.board),
             "extents": list(sd.ir.sheet.extents or (0, 0, 1, 1)), "entities": ents, "dims": dims,
             "texts": texts, "units": units,
             "views": [{"id": v.get("view_id"), "bbox": v.get("bbox"), "kind": v.get("kind"), "label": v.get("label")} for v in views]}
        self._sheet_cache[stem] = d
        return d

    @staticmethod
    def _polylines(e) -> List[List[float]]:
        g = e.geom
        pts: List[tuple] = []
        if e.kind == "LINE":
            pts = [g["start"], g["end"]]
        elif e.kind in ("LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE", "SOLID", "HATCH") and g.get("points"):
            pts = [tuple(p) for p in g["points"]]
            if g.get("closed") and len(pts) > 2:
                pts.append(pts[0])
        elif e.kind == "CIRCLE":
            c, r = g["center"], g["radius"]
            pts = [(c[0] + r * math.cos(2 * math.pi * i / CIRCLE_SEGS), c[1] + r * math.sin(2 * math.pi * i / CIRCLE_SEGS))
                   for i in range(CIRCLE_SEGS + 1)]
        elif e.kind == "ARC":
            c, r = g["center"], g["radius"]
            a0, a1 = g["start_angle"], g["end_angle"]
            if a1 < a0:
                a1 += 360.0
            n = max(4, int((a1 - a0) / 360.0 * CIRCLE_SEGS) + 1)
            pts = [(c[0] + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
                    c[1] + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
        if len(pts) < 2:
            return []
        return [[v for p in pts for v in (_r(p[0], 2), _r(p[1], 2))]]

    # ---- 명세 ---------------------------------------------------------------------
    def spec(self) -> dict:
        res = self.res
        if res.spec is None:
            return {"spec": None, "units": [], "issues": [i.model_dump() for i in res.issues]}
        flagged: Dict[str, List[str]] = {}
        for v in res.verify:
            for view, key, status in v.get("flagged") or []:
                flagged.setdefault(str(key).split("@")[0], []).append(f"{v['sheet']}/{view}: {status}")
        queued = {}
        for v in res.runner.queue.items.values():
            if v.scope_id.startswith("unit:"):
                queued.setdefault(v.scope_id[5:], []).append(v.site_id)
        depth: Dict[str, int] = {}
        ids = {u.id: u for u in res.spec.units}

        def dep(uid, n=0):
            p = ids[uid].parent
            return 0 if p is None or p not in ids or n > 32 else 1 + dep(p, n + 1)
        units = []
        for u in res.spec.units:
            depth[u.id] = dep(u.id)
            units.append({"id": u.id, "name": u.name, "class": u.function_class, "parent": u.parent,
                          "depth": depth[u.id], "joint": u.joint.type, "status": u.status,
                          "confidence": u.confidence, "flags": flagged.get(u.id, []),
                          "queued": queued.get(u.id, []),
                          "human": sorted(k for k, v in u.provenance.fields.items() if v == "human:edit")})
        return {"spec": json.loads(res.spec.model_dump_json()), "units": units,
                "issues": [i.model_dump() for i in res.issues], "verify": res.verify,
                "validation": res.validation, "edit_fields": EDIT_FIELDS, "diag": res.diag}

    def unit(self, uid: str) -> dict:
        res = self.res
        try:
            return {"id": uid, "fields": edit_fields(res.spec, uid),
                    "provenance": res.spec.unit(uid).provenance.fields}
        except (KeyError, AttributeError):
            raise WorkbenchError(f"없는 유닛: {uid}") from None

    def edit_unit(self, uid: str, value: dict) -> dict:
        """유닛 필드 수정 → 패치 기록 → 명세 검사·자기 대조 다시(자리는 다시 돌리지 않음)."""
        with self.lock:
            s = self._need()
            if s.result.spec is None:
                raise WorkbenchError("명세가 없음")
            try:
                ops = unit_edit_ops(s.result.spec, uid, value)
            except PatchError as e:
                raise WorkbenchError(str(e)) from None
            if not ops:
                return {"ops": [], **self.state()}
            s.edits.extend(ops)
            s.pipeline.finish(s.result, s.edits)
            if s.result.edit_error:
                err = s.result.edit_error
                del s.edits[-len(ops):]
                s.pipeline.finish(s.result, s.edits)
                raise WorkbenchError(err)
            self._asm, self.q = None, {}
            self.save()
            return {"ops": ops, **self.state()}

    def undo_edit(self) -> dict:
        """마지막 수정 묶음(한 번의 적용)을 되돌린다."""
        with self.lock:
            s = self._need()
            if not s.edits:
                raise WorkbenchError("되돌릴 수정 없음")
            last = s.edits[-1]["path"].split("/")[2]
            while s.edits and s.edits[-1]["path"].split("/")[2] == last:
                s.edits.pop()
            s.pipeline.finish(s.result, s.edits)
            self._asm, self.q = None, {}
            self.save()
            return self.state()

    # ---- 사람 확인 큐 ---------------------------------------------------------------
    def queue(self) -> List[dict]:
        res, s = self.res, self._need()
        reg = res.runner.reg
        out = []
        for key, inp in res.runner.queue.items.items():
            site = reg.get(inp.site_id)
            prov = next((c.output for c in reversed(res.runner.log.calls)
                         if c.site_id == inp.site_id and c.scope_id == inp.scope_id and c.output is not None
                         and not c.errors), None)
            schema = reg.output_model(inp.site_id).model_json_schema()
            ctx = json.dumps(inp.context, ensure_ascii=False, default=str)
            unit = inp.scope_id[5:] if inp.scope_id.startswith("unit:") else None
            sheet = inp.scope_id[6:] if inp.scope_id.startswith("sheet:") else None
            out.append({"key": key, "site": inp.site_id, "site_name": site.name, "scope": inp.scope_id,
                        "unit": unit, "sheet": sheet, "description": site.description,
                        "answered": key in s.answers, "answer": s.answers.get(key), "provisional": prov,
                        "template": s.answers.get(key) or prov or skeleton(schema), "schema": schema,
                        "summary": summarize(inp.site_id, s.answers.get(key) or prov),
                        "can_ok": prov is not None and key not in s.answers,
                        "box": inp.site_id in BOX_SITES,
                        "context_preview": ctx[:CTX_PREVIEW_CHARS] + (" …" if len(ctx) > CTX_PREVIEW_CHARS else "")})
        # 큐에서 빠졌지만 답이 남아 있는 항목(다시 실행 뒤 채택된 것)도 보인다
        for key, ans in s.answers.items():
            if key not in res.runner.queue.items:
                site_id, scope = key.split("|", 1)
                out.append({"key": key, "site": site_id, "site_name": reg.get(site_id).name, "scope": scope,
                            "unit": scope[5:] if scope.startswith("unit:") else None, "sheet": None,
                            "description": "", "answered": True, "answer": ans, "provisional": None,
                            "template": ans, "schema": None, "context_preview": "", "applied": True,
                            "summary": summarize(site_id, ans), "can_ok": False, "box": False})
        return out

    def answer(self, key: str, output: dict) -> dict:
        """사람 답을 형식·자리 검증 함수로 바로 검사하고 저장한다. 반영은 rerun()에서."""
        with self.lock:
            res, s = self.res, self._need()
            inp = res.runner.queue.items.get(key)
            if inp is None:
                raise WorkbenchError(f"큐에 없는 항목: {key}")
            site = res.runner.reg.get(inp.site_id)
            out, errs = res.runner.check(site, inp, Proposal(output=output, confidence=1.0, note="human"))
            if out is None:
                return {"ok": False, "errors": errs}
            s.answers[key] = out.model_dump(mode="json")
            self.save()
            return {"ok": True, "errors": [], "answers": len(s.answers)}

    def unanswer(self, key: str) -> dict:
        with self.lock:
            s = self._need()
            s.answers.pop(key, None)
            self.save()
            return {"ok": True, "answers": len(s.answers)}

    # ---- 제안 카드·상자 지정(R12) ---------------------------------------------------------
    def open_items(self) -> int:
        """아직 답이 없는 사람 확인 항목 수."""
        s = self._need()
        return sum(1 for k in self.res.runner.queue.items if k not in s.answers)

    def answer_ok(self, key: str, auto_rerun: bool = True) -> dict:
        """제안 카드 [제안대로 저장]: 잠정 답(LLM·규칙 제안)을 그대로 사람 답으로 저장.

        남은 항목이 없으면 바로 다시 실행해 명세·3D까지 만든다(auto_rerun)."""
        with self.lock:
            item = next((q for q in self.queue() if q["key"] == key), None)
            if item is None or item.get("applied"):
                raise WorkbenchError(f"큐에 없는 항목: {key}")
            if item["provisional"] is None:
                raise WorkbenchError("제안(잠정 답)이 없는 항목 — [답 직접 쓰기]로 직접 답하거나 상자로 지정하세요")
            r = self.answer(key, item["provisional"])
            return self._after_answer(r, auto_rerun)

    def _after_answer(self, r: dict, auto_rerun: bool) -> dict:
        r["open"] = self.open_items()
        r["rerun"] = False
        if r.get("ok") and auto_rerun and r["open"] == 0:
            r["state"] = self.rerun()
            r["rerun"] = True
            r["open"] = self.open_items()
        return r

    def _cur_answer(self, key: str) -> Optional[dict]:
        item = next((q for q in self.queue() if q["key"] == key and not q.get("applied")), None)
        if item is None:
            raise WorkbenchError(f"큐에 없는 항목: {key}")
        return item["answer"] or item["provisional"]

    def _views_of(self, scope: str) -> List[dict]:
        s, res = self._need(), self.res
        ans = s.answers.get(f"S02|{scope}")
        if ans:
            return ans.get("views") or []
        return list((res.board.get("S02", scope) or {"views": []})["views"])

    def box_answer(self, key: str, box: List[float], kind: Optional[str] = None, label: Optional[str] = None,
                   unit_key: Optional[str] = None, view_id: Optional[str] = None, auto_rerun: bool = False) -> dict:
        """도면에 그린 상자 → 그 항목의 사람 답(S02 뷰 범위, S07 유닛 범위, S26 처리 범위).

        상자만으로 엔티티 주인을 정할 수 없는 경우(같은 모양이 겹침 등) ties로 알려 준다."""
        from .regions import RegionError, apply_s02, apply_s07, apply_s26
        with self.lock:
            site, scope = key.split("|", 1)
            if site not in BOX_SITES:
                raise WorkbenchError(f"상자로 답할 수 없는 자리: {site} (상자: {', '.join(BOX_SITES)})")
            cur = self._cur_answer(key)
            ties: List[str] = []
            try:
                if site == "S02":
                    out = apply_s02(cur, box, kind or "front", label)
                elif site == "S26":
                    out = apply_s26(cur, box)
                else:
                    if not scope.startswith("sheet:"):
                        raise WorkbenchError(f"S07 범위가 도면이 아님: {scope}")
                    sd = self.res.bundle.sheet(scope[6:])
                    if sd is None:
                        raise WorkbenchError(f"도면 없음: {scope[6:]}")
                    out = apply_s07(cur, sd.ir, self._views_of(scope), box, unit_key, view_id)
                    ties = out.pop("_ties")
            except RegionError as e:
                raise WorkbenchError(str(e)) from None
            r = self.answer(key, out)
            r["output"] = out
            r["ties"] = ties
            r["summary"] = summarize(site, out)
            return self._after_answer(r, auto_rerun)

    def survey_sheet(self, src: Path, file: str) -> dict:
        """도면 고르기 단계의 도면 1장(아직 실행 전): 선·글자·도곽. 화면은 이것을 그리고 상자로 범위를 정한다."""
        from ..io.dxf_parser import parse_dxf
        from ..pipeline.prep import find_frames
        if Path(file).name != file:
            raise WorkbenchError(f"파일 이름만: {file}")
        p = self._dxf_dir(src) / file
        if p.suffix.lower() == ".dwg":
            p = p.with_suffix(".dxf")
        if not p.exists():
            raise WorkbenchError(self._missing(file))
        key = (str(p), p.stat().st_mtime)
        if self._thumb_ir.get("key") != key:
            self._thumb_ir = {"key": key, "ir": parse_dxf(p).ir}
        ir = self._thumb_ir["ir"]
        ents = []
        for e in ir.entities:
            polys = self._polylines(e)
            if polys:
                ents.append({"id": e.id, "u": None, "p": polys})
        texts = [{"id": t.id, "x": _r(t.insert[0], 2), "y": _r(t.insert[1], 2), "h": _r(t.height or 2.5, 2),
                  "r": _r(t.rotation, 1), "t": t.text} for t in ir.texts]
        return {"stem": p.stem, "file": file, "type": "survey", "extents": list(ir.sheet.extents or (0, 0, 1, 1)),
                "entities": ents, "dims": [], "texts": texts, "units": [],
                "views": [{"id": f"F{i + 1}", "bbox": list(b), "kind": "frame", "label": "도곽"}
                          for i, b in enumerate(find_frames(ir))]}

    def survey_box(self, src: Path, file: str, box: List[float]) -> dict:
        """도면 고르기에서 그린 상자: 그 도면의 처리 가능성(S26)을 '영역 지정 필요 + 이 범위'로 사람 판정."""
        from .regions import RegionError, apply_s26, norm_box
        try:
            b = list(norm_box(box))
        except RegionError as e:
            raise WorkbenchError(str(e)) from None
        stem = Path(file).stem
        key = f"S26|sheet:{stem}"
        prev = load_json_file(self._work_of(src) / PREP_ANSWERS_FILE, {}).get(key)
        sv = self.survey_answer(src, key, apply_s26(prev, b))
        return {"crop": b, "survey": sv}

    # ---- 3D ----------------------------------------------------------------------
    def _assembly(self) -> Assembly:
        if getattr(self, "_asm", None) is None:
            if self.res.spec is None:
                raise WorkbenchError("명세가 없음")
            try:
                self._asm = Assembly(self.res.spec, None)
            except GeomError as e:
                raise WorkbenchError(f"3D 조립 실패: {e}") from None
            for uid, q in self.q.items():
                self._asm.set_joint(uid, q)
        return self._asm

    def model(self) -> dict:
        """유닛별 mesh(국소 좌표)와 인스턴스별 world 행렬. 화면의 WebGL 뷰어가 그린다."""
        if self.res.spec is not None and not self.res.spec.units:
            # 유닛 0개(NO_UNITS): 빈 3D. 이유는 요약(summary.no_units)에 있다
            return {"meshes": {}, "instances": [], "bounds": [[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]], "joints": []}
        return model_payload(self._assembly(), self.q)

    def pose(self, q: Dict[str, float]) -> dict:
        """관절 값 → 인스턴스 world 행렬(CLI build --joint와 같은 계산)."""
        with self.lock:
            asm = self._assembly()
            for uid, v in q.items():
                j = asm.spec.unit(uid).joint
                if j.type == "fixed":
                    raise WorkbenchError(f"{uid}: 고정 유닛")
                if j.range:
                    v = min(max(float(v), j.range[0]), j.range[1])
                asm.set_joint(uid, float(v))
                self.q[uid] = float(v)
            return {"instances": [{"key": k, "m": [_r(x, 5) for x in asm.nodes[k].world.reshape(-1)]}
                                  for k in asm.order], "q": dict(self.q)}

    # ---- 캡처 ---------------------------------------------------------------------
    def capture(self, out: Path, unit: Optional[str] = None, sheet: Optional[str] = None, title: str = "") -> Path:
        """작업대와 같은 상태(선택 유닛·관절 값)를 3분할 PNG로: 도면 강조 | 명세 | 3D 강조."""
        import tempfile

        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.image as mpimg
        import matplotlib.pyplot as plt

        from ..geom.preview import render_assembly
        from ..io.render import render_ir
        res = self.res
        stem = sheet or res.bundle.sheets[0].stem
        sd = res.bundle.sheet(stem)
        hl = []
        if unit:
            hl = [e for u in self.sheet(stem)["units"] if u["unit"] == unit for e in u["entities"]]
        with tempfile.TemporaryDirectory() as td:
            p2 = render_ir(sd.ir, Path(td) / "d.png", px=1100, highlight=hl)
            p3 = render_assembly(self._assembly(), Path(td) / "m.png", highlight=[unit] if unit else [], px=900)
            txt = json.dumps(edit_fields(res.spec, unit), ensure_ascii=False, indent=1) if unit else \
                json.dumps(res.summary(), ensure_ascii=False, indent=1, default=str)
            fig, axs = plt.subplots(1, 3, figsize=(21, 7), gridspec_kw={"width_ratios": [1.2, 0.8, 1.0]})
            axs[0].imshow(mpimg.imread(p2))
            axs[0].set_title(f"도면 {stem}" + (f" — {unit} 강조" if unit else ""), fontsize=10)
            axs[1].text(0.0, 1.0, "\n".join(txt.splitlines()[:60]), va="top", ha="left", family="monospace",
                        fontsize=7)
            axs[1].set_title(f"명세 {unit or '요약'}", fontsize=10)
            axs[2].imshow(mpimg.imread(p3))
            axs[2].set_title("3D" + (f" — {unit} 강조" if unit else "") +
                             (f" | 관절 {self.q}" if self.q else ""), fontsize=10)
            for a in axs:
                a.axis("off")
            if title:
                fig.suptitle(title, fontsize=11)
            out = Path(out)
            out.parent.mkdir(parents=True, exist_ok=True)
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                fig.savefig(out, dpi=80, bbox_inches="tight", facecolor="white")
            plt.close(fig)
        return out


UPLOAD_EXT = (".dwg", ".dxf")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def model_payload(asm: Assembly, q: Optional[Dict[str, float]] = None) -> dict:
    """유닛별 mesh(국소 좌표)와 인스턴스별 world 행렬 → 화면 WebGL 뷰어 입력(자리 통로·에이전트 공통)."""
    q = q or {}
    meshes = {}
    inst = []
    cidx = {u.id: i for i, u in enumerate(asm.spec.units)}   # 유닛 색 번호(raster.py와 같은 순서)
    for key in asm.order:
        n = asm.nodes[key]
        uid = n.unit.id
        if uid not in meshes:
            m = asm.local_mesh(key)
            meshes[uid] = {"v": [_r(x) for x in m.vertices.reshape(-1)], "f": [int(i) for i in m.faces.reshape(-1)],
                           "class": n.unit.function_class, "color_index": cidx.get(uid, 0)}
        inst.append({"key": key, "unit": uid, "m": [_r(x, 5) for x in n.world.reshape(-1)]})
    lo, hi = asm.bounds()
    joints = []
    for uid, j in asm.joint_table()["joints"].items():
        joints.append({"unit": uid, "type": j["type"], "axis": j["axis"], "range": j["range"], "home": j["home"],
                       "q": q.get(uid, j["home"])})
    return {"meshes": meshes, "instances": inst, "bounds": [[_r(x) for x in lo], [_r(x) for x in hi]],
            "joints": joints}


EMPTY_MODEL = {"meshes": {}, "instances": [], "bounds": [[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]], "joints": []}


def upload_root(cfg: dict) -> Path:
    """작업대에 끌어다 놓은 도면을 두는 폴더(설비 1대 = 하위 폴더 1개). 설정 ui.upload_dir, 비우면 run_dir/uploads."""
    r = (cfg.get("ui") or {}).get("upload_dir") or ""
    return Path(r) if r else ROOT / cfg.get("run_dir", "runs") / "uploads"


def safe_name(name: str, fallback: str = "upload") -> str:
    """경로 구분자·예약 문자를 뺀 이름 1단계. 상위 폴더 이동(..)이나 절대 경로가 되지 않는다."""
    n = Path(str(name).replace("\\", "/")).name
    n = _BAD_NAME.sub("_", n).strip().strip(".")
    return n[:120] or fallback


def new_upload_folder(cfg: dict, name: str) -> Path:
    """업로드용 새 설비 폴더. 같은 이름이 있으면 _2, _3 …을 붙인다(기존 폴더에 섞지 않음)."""
    root = upload_root(cfg)
    root.mkdir(parents=True, exist_ok=True)
    base = safe_name(name, "equipment")
    p, i = root / base, 2
    while p.exists():
        p, i = root / f"{base}_{i}", i + 1
    p.mkdir()
    return p


def upload_target(cfg: dict, folder: str, name: str) -> Path:
    """업로드 파일의 저장 경로. 업로드 폴더 밖, 도면이 아닌 확장자는 거절한다."""
    root = upload_root(cfg).resolve()
    d = (root / safe_name(folder, "")).resolve() if safe_name(folder, "") else None
    if d is None or d.parent != root or not d.is_dir():
        raise WorkbenchError(f"업로드 폴더 없음: {folder}")
    n = safe_name(name, "")
    if not n or Path(n).suffix.lower() not in UPLOAD_EXT:
        raise WorkbenchError(f"도면 파일이 아님(.dwg·.dxf만 받음): {name}")
    return d / n


def default_drawings_root(cfg: dict) -> Path:
    r = (cfg.get("ui") or {}).get("drawings_root") or ""
    if r:
        return Path(r)
    return ROOT / "mock" / "out"


def _folder_row(p: Path, source: str) -> Optional[dict]:
    try:
        files = [f for f in p.iterdir() if f.is_file()]
    except OSError:
        return None
    n = sum(1 for f in files if f.suffix.lower() == ".dxf")
    m = sum(1 for f in files if f.suffix.lower() == ".dwg")
    if not (n or m):
        return None
    return {"name": p.name, "path": str(p), "dxf": n, "dwg": m, "labels": (p / "labels.json").exists(),
            "source": source, "mtime": round(max((f.stat().st_mtime for f in files), default=0.0), 1)}


def list_folders(root: Path, limit: int = 500, source: str = "drawings") -> List[dict]:
    """DXF 또는 DWG가 든 폴더 목록(설비 1대 = 폴더 1개). root 자체에 도면이 있으면 root도 한 줄. DWG는 열 때 변환한다."""
    root = Path(root)
    if not root.is_dir():
        return []
    out = []
    me = _folder_row(root, source)
    if me:
        out.append(me)
    for p in sorted(root.iterdir()):
        if p.is_dir() and not p.name.startswith("."):
            r = _folder_row(p, source)
            if r:
                out.append(r)
        if len(out) >= limit:
            break
    return out


def folders_note(root: Path, rows: List[dict]) -> str:
    """기준 폴더 목록이 비었을 때 이유(화면 안내용). 목록이 있으면 빈 문자열."""
    if rows:
        return ""
    root = Path(root)
    if not root.exists():
        return f"기준 폴더 없음: {root} (config ui.drawings_root 확인)"
    scan = scan_input(root)
    if scan["reason"] == "DRAWINGS_IN_SUBFOLDERS":
        return f"기준 폴더 {root}: 도면이 한 단계 더 아래에 있음 ({', '.join(scan['subfolders'][:3])})"
    return f"기준 폴더 {root}에 도면이 든 폴더가 없음"
