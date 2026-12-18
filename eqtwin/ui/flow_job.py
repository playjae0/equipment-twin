"""작업대의 워크플로우 모드(R24, 문서 08). 도면 1장을 S0~S7로 돌리고, S1에서 멈춰 사람이 영역을 확인·수정한다.

- 한 번에 한 실행(스레드 1개). 결과 파일: <작업 폴더>/<설비>/flow/<도면 이름>/ (CLI `flow`와 같은 구성).
- 상자 그리기·종류 바꾸기로 고친 영역은 regions.json(확정)으로 저장한 뒤 run_flow(regions=...)로 이어서 돈다.
- LLM none이면 S2는 규칙 후보 1위(기준선). 호출이 있으면 호출별 단계·토큰(실측/추정)·시간을 보인다.
- LLM 클라이언트는 factory(src, kind, record_path)가 만든다(AgentJob과 같은 꼴). 대본·mock은 cli.py가 넣는다.
"""
from __future__ import annotations

import json
import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..flow.calls import summarize_calls
from ..flow.llm_plan import rule_plan_fn
from ..flow.regions import VIEW_NAMES
from ..flow.run import run_flow
from ..io.dxf_parser import parse_dxf
from ..pipeline.session import dxf_files
from .workbench import EMPTY_MODEL, Workbench, WorkbenchError, _r

FlowFactory = Callable[[Path, Optional[str], Path], Any]
FILES = ("model.glb", "report.json", "plan.json", "regions.json", "calls.jsonl", "verify.json", "bound.json",
         "index.json")
KINDS = ("view", "frame", "other")      # regions.json 종류(코드 영역과 같은 거친 분류)
VIEWS = VIEW_NAMES


def default_flow_factory(cfg: dict) -> FlowFactory:
    def make(src: Path, kind: Optional[str], rec: Path):
        from ..llm import LLMError, make_client
        k = kind or (cfg.get("llm") or {}).get("client", "none")
        if k in ("none", "", None):
            return None
        if k in ("mock", "script"):
            raise WorkbenchError(f"워크플로우 모드는 {k} LLM을 쓰지 않음: none(규칙 기준선)·openai·rawhttp·exchange:폴더")
        if k.startswith("exchange:"):
            cfg2 = {**cfg, "llm": {**(cfg.get("llm") or {}),
                                   "exchange": {**((cfg.get("llm") or {}).get("exchange") or {}), "dir": k.split(":", 1)[1]}}}
            k = "exchange"
        else:
            cfg2 = cfg
        try:
            return make_client(cfg2, None, k)
        except LLMError as e:
            raise WorkbenchError(f"LLM 설정: {e}") from e
    return make


def _read(p: Path) -> Optional[Any]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _calls(p: Path) -> List[dict]:
    rows = []
    try:
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                rows.append(json.loads(ln))
    except (OSError, ValueError):
        pass
    return rows


class FlowJob:
    def __init__(self, wb: Workbench, factory: Optional[FlowFactory] = None):
        self.wb = wb
        self.cfg = wb.cfg
        self.factory = factory or default_flow_factory(wb.cfg)
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.status = "idle"   # idle | running | needs_region_check | pass | fail | pending | error
        self.src: Optional[Path] = None
        self.dxf: Optional[Path] = None
        self.files_all: List[Path] = []
        self.out: Optional[Path] = None
        self.llm: Optional[str] = None
        self.instr = ""
        self.report: Optional[dict] = None
        self.error: Optional[str] = None
        self.runs = 0
        self._model: Optional[dict] = None
        self._sheet: Optional[dict] = None

    # 시작·영역 확정 --------------------------------------------------------------------------
    def start(self, src: Path, llm: Optional[str] = None, file: Optional[str] = None, confirm: str = "human",
              instructions: str = "") -> dict:
        src = Path(src)
        with self.lock:
            if self.status == "running":
                raise WorkbenchError("워크플로우가 아직 도는 중 — 끝난 뒤 다시")
        files = dxf_files(self.wb._dxf_dir(src))
        if not files:
            raise WorkbenchError(f"DXF 없음: {src}")
        pick = files[0]
        if file:
            hit = [f for f in files if f.name == file or f.stem == file]
            if not hit:
                raise WorkbenchError(f"도면 없음: {file} (고를 수 있는 것: {', '.join(f.name for f in files[:20])})")
            pick = hit[0]
        with self.lock:
            self.src, self.files_all, self.dxf, self.llm, self.instr = src, files, pick, llm, instructions or ""
            self.out = self.wb._work_of(src) / "flow" / pick.stem
            self._model = self._sheet = None
        return self._launch(None, confirm)

    def set_regions(self, regions: List[dict]) -> dict:
        """화면에서 고친 영역(상자·종류·뷰)을 확정하고 S2부터 이어서 돈다."""
        with self.lock:
            if self.status == "running":
                raise WorkbenchError("워크플로우가 도는 중")
            if self.out is None or self.dxf is None:
                raise WorkbenchError("먼저 [워크플로우 시작]")
        doc = self._regions_doc(regions)
        (self.out / "regions.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        with self.lock:
            self._sheet = None
        return self._launch(doc, "none")

    def _regions_doc(self, regions: List[dict]) -> dict:
        if not regions:
            raise WorkbenchError("영역이 하나도 없음")
        old = {r["id"]: r for r in ((_read(self.out / "regions.json") or {}).get("regions") or [])}
        rows = []
        for k, r in enumerate(regions):
            box = [float(x) for x in (r.get("box") or [])]
            if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                raise WorkbenchError(f"영역 {k + 1}: 상자는 [x0, y0, x1, y1] (x0<x1, y0<y1)")
            kind = r.get("kind") or "view"
            if kind not in KINDS:
                raise WorkbenchError(f"영역 {k + 1}: 종류는 {'/'.join(KINDS)}")
            view = r.get("view") or None
            if kind == "view" and view not in VIEWS:
                raise WorkbenchError(f"영역 {k + 1}: 뷰 영역은 뷰 이름({'/'.join(VIEWS)})이 필요")
            prev = old.get(r.get("id") or "") or {}
            same = prev and [round(v, 3) for v in prev.get("box", [])] == [round(v, 3) for v in box] \
                and prev.get("kind") == kind and prev.get("view") == (view if kind == "view" else None)
            row = {"id": f"R{k + 1}", "box": box, "kind": kind, "view": view if kind == "view" else None,
                   "source": prev.get("source", "rule") if same else "human"}
            for key in ("rule_kind", "rule_view", "llm_kind", "llm_view"):
                if key in prev:
                    row[key] = prev[key]
            rows.append(row)
        if not any(r["kind"] == "view" for r in rows):
            raise WorkbenchError("뷰 영역이 하나는 있어야 함")
        return {"regions": rows, "confirmed": True, "confirmed_by": "human"}

    def _launch(self, regions: Optional[dict], confirm: str) -> dict:
        with self.lock:
            self.out.mkdir(parents=True, exist_ok=True)
            client = self.factory(self.src, self.llm, self.out / "llm" / "calls.jsonl")
            self.report, self.error, self.status = None, None, "running"
            self.runs += 1
            dxf, out, instr = self.dxf, self.out, self.instr
            self.thread = threading.Thread(target=self._run, args=(dxf, out, client, regions, confirm, instr),
                                           name="eqtwin-flow", daemon=True)
            self.thread.start()
        print(f"[작업대] 워크플로우 시작: {dxf.name} (LLM {self.llm or 'none'}, 영역 확인 {confirm})", flush=True)
        return self.state()

    def _run(self, dxf, out, client, regions, confirm, instr) -> None:
        try:
            rep = run_flow(dxf, out, client=client, plan_fn=None if client is not None else rule_plan_fn,
                           regions=regions, confirm=confirm, instructions=instr,
                           max_calls=int((self.cfg.get("flow") or {}).get("max_calls") or 4),
                           look=self.cfg.get("flow") or {},
                           on_call=(lambda ln: print("[작업대]" + ln, flush=True)) if client is not None else None)
            with self.lock:
                self.report, self.status = rep, rep.get("status") or "error"
                self.error = rep.get("error")
                self._model = None
        except Exception as e:   # noqa: BLE001 - 화면에 이유를 보인다
            traceback.print_exc()
            with self.lock:
                self.error, self.status = f"{type(e).__name__}: {e}", "error"
        print(f"[작업대] 워크플로우 끝: {dxf.name} {self.status}", flush=True)

    def wait(self, timeout: float = 600) -> dict:
        t = self.thread
        if t is not None:
            t.join(timeout)
        return self.state()

    # 상태·도면·3D·파일 ------------------------------------------------------------------------
    def state(self) -> dict:
        with self.lock:
            out, rep = self.out, self.report
            st = {"mode": "flow", "status": self.status, "src": str(self.src or ""), "llm": self.llm or "none",
                  "file": self.dxf.name if self.dxf else None, "choices": [f.name for f in self.files_all],
                  "error": self.error, "runs": self.runs}
        if out is None:
            return {**st, "stages": [], "calls": [], "totals": None, "regions": None, "plan": None,
                    "verify": None, "files": []}
        rep = rep or (_read(out / "report.json") if st["status"] != "running" else None) or {}
        rows = _calls(out / "calls.jsonl")
        calls = [{"n": r.get("n"), "stage": r.get("stage"), "ok": r.get("ok"),
                  "in_tokens": r["prompt_tokens"] if r.get("prompt_tokens") is not None else r.get("est_in_tokens"),
                  "out_tokens": r["completion_tokens"] if r.get("completion_tokens") is not None else r.get("est_out_tokens"),
                  "measured": r.get("prompt_tokens") is not None, "seconds": r.get("seconds"),
                  "images": r.get("n_images"), "error": r.get("error")} for r in rows]
        sm = summarize_calls(rows) if rows else None
        plan = _read(out / "plan.json") if (out / "plan.json").exists() else None
        ver = _read(out / "verify.json") if (out / "verify.json").exists() else None
        return {**st, "stages": rep.get("stages") or [], "notes": rep.get("notes") or [],
                "pending": rep.get("pending"), "calls": calls, "totals": (sm or {}).get("total"),
                "by_stage": (sm or {}).get("by_stage"), "regions": _read(out / "regions.json"),
                "plan": _plan_rows(plan), "verify": _verify_rows(ver), "files": self.files()}

    def files(self) -> List[str]:
        if self.out is None:
            return []
        return [k for k in FILES if (self.out / k).exists()]

    def file(self, name: str) -> Path:
        if self.out is None or name not in FILES or not (self.out / name).exists():
            raise WorkbenchError(f"파일 없음: {name}")
        return self.out / name

    def sheet(self) -> dict:
        """고른 도면의 선·치수·글자(작업대 SVG 형식)와 현재 영역."""
        with self.lock:
            if self.dxf is None:
                raise WorkbenchError("먼저 [워크플로우 시작]")
            if self._sheet is None:
                ir = parse_dxf(str(self.dxf)).ir
                ents = [{"id": e.id, "u": None, "p": p} for e in ir.entities for p in [Workbench._polylines(e)] if p]
                dims = [{"id": d.id, "p": [[_r(q[0], 2), _r(q[1], 2)] for q in d.defpoints],
                         "t": None if d.measurement is None else f"{d.measurement:g}"} for d in ir.dimensions if d.defpoints]
                texts = [{"id": t.id, "x": _r(t.insert[0], 2), "y": _r(t.insert[1], 2), "h": _r(t.height or 2.5, 2),
                          "r": _r(t.rotation, 1), "t": t.text} for t in ir.texts]
                self._sheet = {"stem": self.dxf.stem, "type": "flow",
                               "extents": list(ir.sheet.extents or (0, 0, 1, 1)), "entities": ents, "dims": dims,
                               "texts": texts, "units": [], "views": []}
            d = dict(self._sheet)
        reg = _read(self.out / "regions.json") if self.out is not None else None
        d["regions"] = (reg or {}).get("regions") or []
        return d

    def model(self) -> dict:
        with self.lock:
            if self._model is not None:
                return self._model
            p = self.out / "model.glb" if self.out is not None else None
            if p is None or not p.exists() or self.status == "running":
                return EMPTY_MODEL
            try:
                import trimesh
                m = trimesh.load(str(p), force="mesh")
                lo, hi = m.bounds
                self._model = {"meshes": {"part": {"v": [_r(x) for x in m.vertices.reshape(-1)],
                                                   "f": [int(i) for i in m.faces.reshape(-1)],
                                                   "class": "part", "color_index": 0}},
                               "instances": [{"key": "part", "unit": "part",
                                              "m": [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]}],
                               "bounds": [[_r(x) for x in lo], [_r(x) for x in hi]], "joints": []}
            except Exception:   # noqa: BLE001 - 깨진 파일은 빈 화면
                return EMPTY_MODEL
            return self._model


def _plan_rows(plan: Optional[dict]) -> Optional[List[dict]]:
    if not plan:
        return None
    rows = []
    for k, p in enumerate(plan.get("parts") or []):
        b = p.get("base") or {}
        rows.append({"part": k + 1, "kind": b.get("kind"), "axis": b.get("axis"), "regions": p.get("regions") or [],
                     "ref": b.get("ref") or {}, "outline": b.get("outline"),
                     "features": [{"kind": f.get("kind"), "circles": f.get("circles") or [], "through": f.get("through"),
                                   "ref": f.get("ref") or {}} for f in (p.get("features") or [])]})
    return rows


def _verify_rows(ver: Optional[dict]) -> Optional[dict]:
    if not ver:
        return None
    rows = []
    for i in ver.get("items") or []:
        detail = ", ".join(f"{k} {v}" for k, v in i.items() if k not in ("check", "view", "pass")
                           and isinstance(v, (int, float, str)) and not isinstance(v, bool))
        rows.append({"check": i.get("check"), "view": i.get("view"), "pass": i.get("pass"), "detail": detail})
    return {"pass": ver.get("pass"), "items": rows}
