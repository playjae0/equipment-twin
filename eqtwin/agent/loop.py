"""에이전트 루프(agent-1.0, R19): LLM = 작업자, 코드 = 도구.

한 단계 = LLM 요청 1번(형식 오류면 같은 단계 안에서 다시 묻기) → 도구 1번 → 기록.
요청은 매번 새로 만든다(system + 작업 상태 + 지난 단계 접기 + 마지막 결과 + 그림). 같은 상태면 같은 요청 → replay 가능.
끝: done(대조 통과) · done_low(통과 못 했는데 두 번 끝내겠다 함) · give_up · cap_steps · cap_time · format_fail ·
    llm_error · no_llm · stopped. 어떤 끝이든 마지막 명세로 3D·대조를 만들고 평문 보고를 남긴다.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..config import ROOT
from ..llm.base import LLMError, LLMRequest, Message
from .state import AGENT_VERSION, AgentError, Work, r3
from .tools import TOOLS, ToolCtx, ToolResult, build_spec, catalog, t_verify

PROMPT_FILE = ROOT / "prompts" / "agent_v1.md"
END_CODES = ("done", "done_low", "give_up", "cap_steps", "cap_time", "format_fail", "llm_error", "no_llm", "stopped")
RESULT_CHARS = 6000          # 마지막 도구 결과 JSON 상한(글자)
LINE_CHARS = 160             # 접힌 지난 단계 한 줄 상한
REPORT_MARK = "[작업 보고 요청]"
STAGES = {0: "시작", 1: "도면 종류", 2: "뷰 지정", 3: "유닛 지정", 4: "3D 생성", 5: "대조 통과"}


@dataclass
class AgentCfg:
    image_px: int = 1600
    max_images: int = 2
    context_chars: int = 60000
    format_retries: int = 2
    max_steps: int = 80
    max_minutes: float = 30.0
    verify_pass: float = 0.9

    @classmethod
    def from_cfg(cls, cfg: dict) -> "AgentCfg":
        a = (cfg or {}).get("agent") or {}
        d = cls()
        return cls(image_px=int(a.get("image_px", d.image_px)), max_images=int(a.get("max_images", d.max_images)),
                   context_chars=int(a.get("context_chars", d.context_chars)),
                   format_retries=int(a.get("format_retries", d.format_retries)),
                   max_steps=int(a.get("max_steps", d.max_steps)),
                   max_minutes=float(a.get("max_minutes", d.max_minutes)),
                   verify_pass=float(a.get("verify_pass", d.verify_pass)))


@dataclass
class Step:
    n: int
    tool: str
    args: dict
    why: str
    ok: bool
    result: dict
    n_images: int = 0
    stage: Optional[int] = None
    attempts: int = 1
    seconds: float = 0.0
    instruction: Optional[str] = None

    def line(self) -> str:
        a = json.dumps(self.args, ensure_ascii=False, separators=(",", ":"))
        r = json.dumps(_brief(self.result), ensure_ascii=False, separators=(",", ":"))
        s = f"#{self.n} {self.tool} {a} → {'' if self.ok else '오류 '}{r}"
        return s if len(s) <= LINE_CHARS else s[:LINE_CHARS - 1] + "…"


@dataclass
class AgentResult:
    end: str
    stage: int
    steps: List[Step]
    work: Work
    spec: Any = None
    verify: Optional[dict] = None
    build: Optional[dict] = None
    report: str = ""
    llm_calls: int = 0
    llm_chars: int = 0
    llm_seconds: float = 0.0
    format_errors: int = 0
    tool_errors: int = 0
    instructions: int = 0
    seconds: float = 0.0

    def summary(self) -> dict:
        return {"version": AGENT_VERSION, "end": self.end, "stage": self.stage, "stage_name": STAGES[self.stage],
                "steps": len(self.steps), "units": len(self.work.units),
                "score": None if not self.verify else self.verify.get("score"),
                "pass": bool(self.verify and self.verify.get("pass")),
                "llm_calls": self.llm_calls, "llm_chars": self.llm_chars, "llm_seconds": round(self.llm_seconds, 2),
                "format_errors": self.format_errors, "tool_errors": self.tool_errors,
                "instructions": self.instructions, "seconds": round(self.seconds, 2),
                "sheet_types": {s.sid: s.stype for s in self.work.sheets.values()}}


def _brief(d: Any, depth: int = 0) -> Any:
    """한 줄 요약용: 긴 목록·깊은 객체를 줄인다."""
    if isinstance(d, dict):
        if depth >= 2:
            return f"{{{len(d)}}}"
        return {k: _brief(v, depth + 1) for k, v in list(d.items())[:8]}
    if isinstance(d, list):
        return [_brief(v, depth + 1) for v in d[:3]] + ([f"…{len(d)}"] if len(d) > 3 else [])
    if isinstance(d, str) and len(d) > 60:
        return d[:59] + "…"
    return d


def parse_call(text: str) -> Tuple[Optional[dict], Optional[str]]:
    """응답에서 도구 호출 JSON 하나. 마지막 줄부터 {"tool":..}인 줄을 찾고, 없으면 마지막 JSON 덩어리."""
    from ..llm.protocol import extract_json
    obj = None
    for ln in reversed((text or "").strip().splitlines()):
        ln = ln.strip().strip("`")
        if ln.startswith("{") and '"tool"' in ln:
            try:
                obj = json.loads(ln)
                break
            except json.JSONDecodeError:
                continue
    if obj is None:
        obj, err = extract_json(text or "")
        if obj is None:
            return None, err or "JSON 없음"
    if not isinstance(obj, dict) or not isinstance(obj.get("tool"), str):
        return None, '최상위가 {"tool": 이름, "args": {...}, "why": 글} 형식이 아님'
    name = obj["tool"]
    if name not in TOOLS and name not in ("done", "give_up"):
        return None, f"없는 도구 {name!r} (있는 도구: {', '.join(list(TOOLS) + ['done', 'give_up'])})"
    args = obj.get("args", {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return None, '"args"는 객체({...})'
    return {"tool": name, "args": args, "why": str(obj.get("why") or "")[:300]}, None


def system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8").replace("{tools}", catalog())


def user_prompt(w: Work, steps: List[Step], last: Optional[Step], notes: List[str], instr: List[str],
                budget: int) -> str:
    parts = []
    if instr:
        parts.append("## 사람 지시(따를 것)\n" + "\n".join(f"- {x}" for x in instr))
    parts.append("## 작업 상태\n" + json.dumps(w.snapshot(), ensure_ascii=False, separators=(",", ":")))
    if last is not None:
        res = json.dumps({"tool": last.tool, "ok": last.ok, "result": last.result}, ensure_ascii=False,
                         separators=(",", ":"))
        if len(res) > RESULT_CHARS:
            res = json.dumps({"tool": last.tool, "ok": last.ok, "result": _brief(last.result)}, ensure_ascii=False,
                             separators=(",", ":"))[:RESULT_CHARS]
        tail = "## 마지막 도구 결과\n```json\n" + res + "\n```"
    else:
        tail = "## 마지막 도구 결과\n(아직 없음. sheets부터 보세요.)"
    if notes:
        tail += "\n## 알림\n" + "\n".join(f"- {x}" for x in notes)
    tail += f"\n\n단계 {len(steps) + 1}. 다음 도구를 마지막 줄 JSON 한 줄로."
    head = "\n\n".join(parts)
    room = budget - len(head) - len(tail) - 40
    hist = [s.line() for s in steps[:-1]] if last is not None else [s.line() for s in steps]
    keep: List[str] = []
    for ln in reversed(hist):
        if room - len(ln) - 1 < 0:
            keep.append(f"…(앞의 {len(hist) - len(keep)}단계 생략)")
            break
        keep.append(ln)
        room -= len(ln) + 1
    body = "## 지난 단계\n" + ("\n".join(reversed(keep)) if keep else "(없음)")
    return "\n\n".join([head, body, tail])


def final_stage(w: Work) -> int:
    if w.last_verify and w.last_verify.get("pass"):
        return 5
    if w.last_build and w.last_build.get("ok"):
        return 4
    if w.units:
        return 3
    if any(s.views for s in w.sheets.values()):
        return 2
    if any(s.stype for s in w.sheets.values()):
        return 1
    return 0


def code_report(r: AgentResult) -> str:
    """LLM 보고가 없을 때 도구 기록으로 쓰는 평문 보고."""
    w = r.work
    why = {"done": "대조 기준을 넘겨 끝냈습니다.", "done_low": "대조 기준을 넘지 못한 채 끝냈습니다.",
           "give_up": "더 할 수 없다고 판단해 멈췄습니다.", "cap_steps": "단계 상한에 닿아 멈췄습니다.",
           "cap_time": "시간 상한에 닿아 멈췄습니다.", "format_fail": "LLM 응답 형식 오류가 계속되어 멈췄습니다.",
           "llm_error": "LLM 연결 오류로 멈췄습니다.", "no_llm": "LLM이 설정되지 않아 시작하지 못했습니다.",
           "stopped": "사람이 멈췄습니다."}[r.end]
    lines = [f"결과: {why} 도달 단계 {r.stage}({STAGES[r.stage]}), {len(r.steps)}단계."]
    types = [f"{s.sid}={s.stype}" for s in w.sheets.values() if s.stype]
    if types:
        lines.append("도면 종류: " + ", ".join(types))
    if w.units:
        lines.append(f"유닛 {len(w.units)}개: " + ", ".join(f"{u.uid} {u.name}({(u.shape or {}).get('kind', '상자')})"
                                                          for u in list(w.units.values())[:12]))
    if r.verify:
        lines.append(f"대조 점수 {r.verify.get('score')} (기준 {r.verify.get('verify_pass')}), "
                     f"어긋난 유닛 {len(r.verify.get('units_flagged') or [])}개")
    errs = [s for s in r.steps if not s.ok]
    if errs:
        lines.append(f"도구 오류 {len(errs)}번, 마지막: {errs[-1].tool} — {str(errs[-1].result.get('error'))[:160]}")
    last_give = [s for s in r.steps if s.tool == "give_up"]
    if last_give:
        lines.append("LLM이 남긴 이유: " + str(last_give[-1].args.get("reason") or last_give[-1].why)[:300])
    return "\n".join(lines)


class Agent:
    def __init__(self, files: List[Path], cfg: dict, client, out: Optional[Path] = None,
                 instructions: Optional[List[str]] = None, inbox: Optional[Callable[[], List[str]]] = None,
                 stop: Optional[Callable[[], bool]] = None, on_step: Optional[Callable[[Step, Work], None]] = None,
                 eq_id: str = "EQ", rules: Optional[Callable[[], Any]] = None, run_id: str = "agent",
                 work: Optional[Work] = None):
        self.cfg = AgentCfg.from_cfg(cfg)
        self.client = client
        self.out = Path(out) if out else None
        self.work = work or Work(files, eq_id)
        self.instr = list(instructions or [])
        self.inbox, self.stop, self.on_step = inbox, stop, on_step
        self.run_id = run_id
        glb = (self.out / "model.glb") if self.out else None
        self.ctx = ToolCtx(self.cfg.image_px, self.cfg.verify_pass, self.out, rules, glb)
        self.steps: List[Step] = []
        self.res = AgentResult("no_llm", 0, self.steps, self.work)
        self._trace = None
        if self.out:
            (self.out / "agent").mkdir(parents=True, exist_ok=True)
            self._trace = self.out / "agent" / "trace.jsonl"
            self._trace.write_text("", encoding="utf-8")

    # LLM ----------------------------------------------------------------------------------------
    def _ask(self, messages: List[Message], attempt: int) -> str:
        req = LLMRequest(messages, {"site_id": "agent", "scope_id": f"{self.run_id}#{len(self.steps) + 1}",
                                    "attempt": attempt})
        t = time.time()
        res = self.client.complete(req)
        self.res.llm_calls += 1
        self.res.llm_chars += req.text_chars()
        self.res.llm_seconds += res.seconds or (time.time() - t)
        return res.text or ""

    def _images(self, last: Optional[Step], extra: List[bytes]) -> List[bytes]:
        imgs = list(extra)
        if last is not None and getattr(last, "_images", None):
            imgs = list(last._images) + imgs
        return imgs[: self.cfg.max_images]

    def _record(self, st: Step) -> None:
        self.steps.append(st)
        if self._trace is not None:
            rec = {"step": st.n, "tool": st.tool, "args": st.args, "why": st.why, "ok": st.ok,
                   "result": _brief(st.result), "images": st.n_images, "stage": st.stage, "attempts": st.attempts,
                   "seconds": round(st.seconds, 3), "instruction": st.instruction}
            with self._trace.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if self.on_step:
            self.on_step(st, self.work)

    # 실행 ----------------------------------------------------------------------------------------
    def run(self) -> AgentResult:
        t0 = time.time()
        r = self.res
        if self.client is None:
            return self._finish("no_llm", t0)
        sysmsg = Message("system", system_prompt())
        notes: List[str] = []
        done_refused = 0
        fmt_fail_run = 0
        last: Optional[Step] = None
        extra_imgs: List[bytes] = []
        while True:
            if self.stop and self.stop():
                return self._finish("stopped", t0)
            if len(self.steps) >= self.cfg.max_steps:
                return self._finish("cap_steps", t0)
            if time.time() - t0 > self.cfg.max_minutes * 60:
                return self._finish("cap_time", t0)
            new_instr = list(self.inbox() or []) if self.inbox else []
            if new_instr:
                self.instr += new_instr
                r.instructions += len(new_instr)
                notes.append("새 사람 지시가 들어왔습니다. 위 '사람 지시'를 먼저 반영하세요.")
            text = user_prompt(self.work, self.steps, last, notes, self.instr, self.cfg.context_chars)
            imgs = self._images(last, extra_imgs)
            msgs = [sysmsg, Message("user", text, imgs)]
            call, err, attempt = None, None, 0
            t_step = time.time()
            while True:
                try:
                    reply = self._ask(msgs, attempt)
                except LLMError as e:
                    self._record(Step(len(self.steps) + 1, "llm_error", {}, "", False, {"error": str(e)[:300]}))
                    return self._finish("llm_error", t0)
                call, err = parse_call(reply)
                if call is not None:
                    break
                r.format_errors += 1
                attempt += 1
                if attempt > self.cfg.format_retries:
                    break
                msgs = [sysmsg, Message("user", text, imgs), Message("assistant", reply[-2000:]),
                        Message("user", f"형식 오류: {err}. 설명 없이 마지막 줄에 "
                                        '{"tool": 이름, "args": {...}, "why": 한 문장} JSON 한 줄만 다시 주세요.')]
            notes, extra_imgs = [], []
            if call is None:
                fmt_fail_run += 1
                st = Step(len(self.steps) + 1, "format_error", {}, "", False, {"error": err}, attempts=attempt)
                self._record(st)
                last = st
                if fmt_fail_run >= 2:
                    return self._finish("format_fail", t0)
                continue
            fmt_fail_run = 0
            name, args, why = call["tool"], call["args"], call["why"]
            if name in ("done", "give_up"):
                v = self._final_verify()
                if name == "give_up":
                    st = Step(len(self.steps) + 1, name, args, why, True, {"reason": args.get("reason")},
                              attempts=attempt + 1)
                    self._record(st)
                    return self._finish("give_up", t0)
                if v and v.get("pass"):
                    self._record(Step(len(self.steps) + 1, name, args, why, True, {"score": v.get("score")},
                                      attempts=attempt + 1))
                    return self._finish("done", t0)
                if done_refused >= 1:
                    self._record(Step(len(self.steps) + 1, name, args, why, True,
                                      {"score": None if not v else v.get("score")}, attempts=attempt + 1))
                    return self._finish("done_low", t0)
                done_refused += 1
                st = Step(len(self.steps) + 1, name, args, why, False,
                          {"error": "아직 대조 기준 미달", "score": None if not v else v.get("score"),
                           "verify_pass": self.cfg.verify_pass,
                           "units_flagged": [] if not v else (v.get("units_flagged") or [])[:10]},
                          attempts=attempt + 1)
                self._record(st)
                last = st
                notes.append("대조 점수가 기준 미만입니다. 어긋난 유닛을 고치거나, 더 할 수 없으면 give_up에 이유를 쓰세요.")
                continue
            st = self._run_tool(name, args, why, attempt + 1, t_step)
            last = st
            if name == "verify" and st.ok and not st.result.get("pass"):
                notes.append(f"대조 점수 {st.result.get('score')} < 기준 {self.cfg.verify_pass}. "
                             "units_flagged의 유닛을 고치세요(상자 다시 add_unit, set_shape, remove_unit). 그림은 지금 3D.")
                extra_imgs = self._render_quiet()

    def _run_tool(self, name: str, args: dict, why: str, attempts: int, t_step: float) -> Step:
        t = TOOLS[name]
        try:
            tr: ToolResult = t.fn(self.work, args, self.ctx)
            st = Step(len(self.steps) + 1, name, args, why, True, tr.data, len(tr.images), tr.stage, attempts)
            st._images = tr.images
        except AgentError as e:
            self.res.tool_errors += 1
            st = Step(len(self.steps) + 1, name, args, why, False, {"error": str(e)}, attempts=attempts)
            st._images = []
        except Exception as e:      # 도구 버그도 LLM에 돌려주고 계속(끝은 상한이 정함)
            self.res.tool_errors += 1
            st = Step(len(self.steps) + 1, name, args, why, False, {"error": f"{type(e).__name__}: {str(e)[:200]}"},
                      attempts=attempts)
            st._images = []
        st.seconds = time.time() - t_step
        if self.instr:
            st.instruction = self.instr[-1]
        self._record(st)
        return st

    def _render_quiet(self) -> List[bytes]:
        try:
            return TOOLS["render"].fn(self.work, {"view": "iso", "px": 800}, self.ctx).images
        except Exception:
            return []

    def _final_verify(self) -> Optional[dict]:
        if not self.work.units:
            return None
        try:
            return t_verify(self.work, {}, self.ctx).data
        except Exception:
            return None

    def _finish(self, end: str, t0: float) -> AgentResult:
        r = self.res
        r.end = end
        w = self.work
        if w.units:
            try:
                r.build = build_spec(w, self.ctx)
            except Exception as e:
                r.build = {"ok": False, "issues": [f"{type(e).__name__}: {str(e)[:200]}"]}
            r.verify = self._final_verify()
            w.last_verify = r.verify
            try:
                r.spec = w.to_spec()
            except Exception:
                r.spec = None
        r.stage = final_stage(w)
        r.report = self._llm_report() or code_report(r)
        r.seconds = time.time() - t0
        if self.out:
            self.write(self.out)
        return r

    def _llm_report(self) -> Optional[str]:
        if self.client is None or self.res.end in ("llm_error", "no_llm"):
            return None
        hist = "\n".join(s.line() for s in self.steps[-30:])
        body = (f"{REPORT_MARK}\n끝난 이유 코드: {self.res.end}\n도달 단계: {final_stage(self.work)}\n"
                f"최종 대조: {json.dumps(self.res.verify, ensure_ascii=False)[:1500]}\n지난 단계:\n{hist}\n\n"
                "사람이 읽을 평문으로 5줄 이내: 한 일, 결과, 막힌 이유(있으면), 사람이 해 줄 일. JSON 쓰지 말 것.")
        try:
            txt = self._ask([Message("system", "도면 3D화 작업을 마친 작업자입니다."), Message("user", body)], 0)
        except LLMError:
            return None
        txt = (txt or "").strip()
        if not txt or txt.startswith("{"):
            return None
        return txt[:2000]

    def write(self, out: Path) -> None:
        r = self.res
        a = out / "agent"
        a.mkdir(parents=True, exist_ok=True)
        (a / "result.json").write_text(json.dumps(r.summary(), ensure_ascii=False, indent=1), encoding="utf-8")
        (a / "report.txt").write_text(r.report + "\n", encoding="utf-8")
        state = self.work.snapshot()
        state["units_detail"] = [{"unit": u.uid, "name": u.name, "sheet": u.sheet, "boxes": u.boxes,
                                  "shape": u.shape, "shape_from": u.shape_from, "root": u.root}
                                 for u in self.work.units.values()]
        state["verify"] = r.verify
        (a / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        if r.spec is not None:
            (out / "spec.json").write_text(r.spec.model_dump_json(indent=1), encoding="utf-8")


def run_agent(files: List[Path], cfg: dict, client, out: Optional[Path] = None, **kw) -> AgentResult:
    return Agent(files, cfg, client, out, **kw).run()


def rules_runner(files: List[Path]) -> Callable[[], Any]:
    """rule_opinion용: 규칙 통로를 처음 부를 때 한 번 돌리고 결과를 다시 쓴다(LLM 없이)."""
    cache: Dict[str, Any] = {}

    def get():
        if "r" not in cache:
            from ..pipeline.run import Pipeline, default_runner
            cache["r"] = Pipeline(default_runner(None, llm=None), diag=False).run(list(files))
        return cache["r"]
    return get
