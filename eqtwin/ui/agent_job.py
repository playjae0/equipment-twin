"""작업대의 LLM 에이전트 실행(R20). 화면은 단계마다 상태를 가져가 과정(도구·이유·결과·그림·점수)을 그린다.

- 한 번에 한 실행(스레드 1개). 실행 중 사람 지시는 inbox로 다음 단계 요청 맨 위에 들어간다.
- 끝난 뒤 지시를 주고 [이어서 하기]: 같은 작업 상태(Work)에서 새 실행(run2, run3 …)을 시작한다. 지시는 누적.
- 결과 파일: <작업 폴더>/<설비>/agent_runs/runN/ (CLI `agent`와 같은 구성) + llm/calls.jsonl(재생용).
- LLM 클라이언트는 factory(src, kind, record_path)가 만든다. 기본은 설정 llm 절. 시험용 대본 작업자는 cli.py가 넣는다
  (eqtwin 안에서 mock을 import하지 않기 위해).
"""
from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..agent import Agent, Work, rules_runner
from ..agent.loop import STAGES, _brief, final_stage
from ..geom.build import Assembly
from ..pipeline.session import dxf_files
from .workbench import EMPTY_MODEL, WorkbenchError, model_payload

ClientFactory = Callable[[Path, Optional[str], Path], Any]
FILES = {"spec.json": "spec.json", "model.glb": "model.glb", "report.txt": "agent/report.txt",
         "trace.jsonl": "agent/trace.jsonl", "result.json": "agent/result.json", "calls.jsonl": "llm/calls.jsonl"}
IMG_TOOLS = ("look", "render", "verify")


def default_factory(cfg: dict) -> ClientFactory:
    def make(src: Path, kind: Optional[str], rec: Path):
        from ..llm import LLMError, make_client
        k = kind or (cfg.get("llm") or {}).get("client", "none")
        if k == "mock":
            raise WorkbenchError("LLM 에이전트는 mock LLM으로 돌 수 없음(정답 자료 없음): openai·rawhttp, 밖 시험은 script")
        if k == "script":
            raise WorkbenchError("script(대본 작업자)는 `python run.py ui --llm script`로 띄운 작업대에서만")
        try:
            return make_client(cfg, None, k, rec)
        except LLMError as e:
            raise WorkbenchError(f"LLM 설정: {e}") from e
    return make


class AgentJob:
    def __init__(self, wb, factory: Optional[ClientFactory] = None):
        self.wb = wb
        self.cfg = wb.cfg
        self.factory = factory or default_factory(wb.cfg)
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.status = "idle"            # idle | running | finished
        self.src: Optional[Path] = None
        self.out: Optional[Path] = None
        self.run_no = 0
        self.instr: List[str] = []
        self.inbox: List[str] = []
        self.pending: List[str] = []    # 끝난 뒤 받은 지시(다음 [이어서 하기]에 씀)
        self._stop = False
        self.steps: List[dict] = []
        self.work: Optional[Work] = None
        self.agent: Optional[Agent] = None
        self.result: Optional[dict] = None
        self.report = ""
        self.error: Optional[str] = None
        self.llm: Optional[str] = None
        self._model: Optional[dict] = None

    # 시작·이어서·멈춤 ------------------------------------------------------------------------
    def start(self, src: Path, llm: Optional[str] = None, instructions: Optional[List[str]] = None,
              cont: bool = False, max_steps: Optional[int] = None) -> dict:
        src = Path(src)
        with self.lock:
            if self.status == "running":
                raise WorkbenchError("LLM이 아직 일하는 중 — [멈추기] 후 다시")
            same = self.src is not None and Path(self.src).resolve() == src.resolve()
            if cont and not (same and self.work is not None):
                raise WorkbenchError("이어서 할 이전 실행이 없음 — [LLM에게 3D 맡기기]로 먼저 시작")
        dxf_dir = self.wb._dxf_dir(src)      # DWG면 변환(실패 이유는 WorkbenchError)
        files = dxf_files(dxf_dir)
        if not files:
            raise WorkbenchError(f"DXF 없음: {src}")
        new = [x.strip() for x in (instructions or []) if x and x.strip()]
        with self.lock:
            if cont:
                self.run_no += 1
                self.instr = self.instr + self.pending + new
                work = self.work
            else:
                self.run_no = 1
                self.instr = (self.instr + self.pending + new) if same else new   # 같은 폴더 다시 맡기기 = 지시 유지
                work = None
            self.pending = []
            self.src, self.llm = src, llm
            self.out = self.wb._work_of(src) / "agent_runs" / f"run{self.run_no}"
            self.out.mkdir(parents=True, exist_ok=True)
            rec = self.out / "llm" / "calls.jsonl"
            rec.parent.mkdir(parents=True, exist_ok=True)
            if rec.exists():
                rec.unlink()
            client = self.factory(src, llm, rec)
            cfg = self.cfg
            if max_steps:
                cfg = {**cfg, "agent": {**(cfg.get("agent") or {}), "max_steps": int(max_steps)}}
            self.steps, self.inbox, self._stop = [], [], False
            self.result, self.report, self.error, self._model = None, "", None, None
            self.agent = Agent(files, cfg, client, self.out, instructions=list(self.instr), inbox=self._take,
                               stop=lambda: self._stop, on_step=self._on_step, eq_id=src.name,
                               rules=rules_runner(files), run_id=f"agent{self.run_no}", work=work)
            self.work = self.agent.work
            self.status = "running"
            self.thread = threading.Thread(target=self._run, name="eqtwin-agent", daemon=True)
            self.thread.start()
        print(f"[작업대] LLM 에이전트 시작 run{self.run_no}: {src} (지시 {len(self.instr)}개)", flush=True)
        return self.state()

    def _run(self) -> None:
        try:
            r = self.agent.run()
            with self.lock:
                self.result = r.summary()
                self.report = r.report
        except Exception as e:   # 도구 밖 오류도 화면에 이유를 보인다
            with self.lock:
                self.error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
        finally:
            with self.lock:
                self.status = "finished"
            end = (self.result or {}).get("end", "error")
            print(f"[작업대] LLM 에이전트 끝 run{self.run_no}: {end}", flush=True)

    def wait(self, timeout: float = 600) -> dict:
        t = self.thread
        if t is not None:
            t.join(timeout)
        return self.state()

    def _take(self) -> List[str]:
        with self.lock:
            x, self.inbox = self.inbox, []
            self.instr += x
            return x

    def instruct(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise WorkbenchError("지시가 비었음")
        with self.lock:
            if self.status == "running":
                self.inbox.append(text)
                return {"queued": "running", "text": text}
            self.pending.append(text)
            return {"queued": "next", "text": text, "pending": list(self.pending)}

    def stop(self) -> dict:
        with self.lock:
            if self.status == "running":
                self._stop = True
        return self.state()

    # 단계 기록 ------------------------------------------------------------------------------
    def _on_step(self, st, work: Work) -> None:
        imgs = list(getattr(st, "_images", None) or [])
        names = []
        if imgs and self.out is not None:
            d = self.out / "agent" / "img"
            d.mkdir(parents=True, exist_ok=True)
            for k, b in enumerate(imgs):
                p = d / f"s{st.n}_{k}.png"
                p.write_bytes(b)
                names.append(f"{st.n}/{k}")
        res = st.result or {}
        row = {"n": st.n, "tool": st.tool, "args": _brief(st.args), "why": st.why, "ok": st.ok, "stage": st.stage,
               "result": _brief(res), "error": res.get("error") if not st.ok else None,
               "score": res.get("score") if st.tool in ("verify", "done") else None,
               "pass": res.get("pass") if st.tool == "verify" else None,
               "images": names, "attempts": st.attempts, "seconds": round(st.seconds, 2),
               "instruction": st.instruction}
        with self.lock:
            self.steps.append(row)
            if st.tool in ("build", "verify") and st.ok:
                self._model = None

    # 상태·그림·3D·파일 ------------------------------------------------------------------------
    def state(self, since: int = 0) -> dict:
        with self.lock:
            w = self.work
            units = [{"unit": u.uid, "name": u.name, "sheet": u.sheet, "class": u.function_class,
                      "shape": (u.shape or {}).get("kind"), "root": u.root} for u in w.units.values()] if w else []
            stage = final_stage(w) if w else 0
            lv = (w.last_verify or {}) if w else {}
            return {"mode": "agent", "status": self.status, "run": self.run_no, "src": str(self.src or ""),
                    "llm": self.llm, "n_steps": len(self.steps), "steps": self.steps[since:], "stage": stage,
                    "stage_name": STAGES.get(stage, ""), "score": lv.get("score"), "pass": lv.get("pass"),
                    "units": units, "sheets": ({s.sid: s.stype for s in w.sheets.values()} if w else {}),
                    "instructions": list(self.instr), "inbox": list(self.inbox), "pending": list(self.pending),
                    "result": self.result, "report": self.report, "error": self.error,
                    "files": self.files()}

    def files(self) -> List[str]:
        if self.out is None:
            return []
        return [k for k, v in FILES.items() if (self.out / v).exists()]

    def image(self, n: int, k: int) -> bytes:
        if self.out is None:
            raise WorkbenchError("실행 없음")
        p = self.out / "agent" / "img" / f"s{int(n)}_{int(k)}.png"
        if not p.exists():
            raise WorkbenchError(f"그림 없음: 단계 {n}")
        return p.read_bytes()

    def model(self) -> dict:
        with self.lock:
            if self._model is not None:
                return self._model
            w = self.work
            if w is None or not w.units:
                return EMPTY_MODEL
            try:
                spec = w.to_spec()
                self._model = model_payload(Assembly(spec))
            except Exception:       # 실행 중 반쯤 된 명세는 다음 build 뒤에 다시
                return EMPTY_MODEL
            return self._model

    def file(self, name: str) -> Path:
        if self.out is None or name not in FILES or not (self.out / FILES[name]).exists():
            raise WorkbenchError(f"파일 없음: {name}")
        return self.out / FILES[name]
