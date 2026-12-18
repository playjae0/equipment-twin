"""작업대 화면 서버(localhost). `python run.py ui` 가 띄운다.

외부 접속을 받지 않도록 기본 host는 127.0.0.1. 화면 파일은 eqtwin/ui/static (외부 CDN 없음, D-058).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..pipeline.session import RunOptions
from .agent_job import AgentJob, ClientFactory
from .flow_job import FlowFactory, FlowJob
from .workbench import (Workbench, WorkbenchError, default_drawings_root, folders_note, list_folders,
                        new_upload_folder, upload_root, upload_target)

STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADABLE = {"spec.json", "model.glb", "model.joints.json", "report.json", "human_queue.json", "calls.jsonl",
                "human_answers.json", "edits.json", "diag.json", "prep.json", "survey.json"}


class OpenReq(BaseModel):
    path: str
    llm: Optional[str] = None
    fixture: Optional[str] = None      # "auto" = 폴더의 labels.json
    diag: Optional[bool] = None
    resume: bool = True
    use_prep: bool = True              # 작업 폴더의 prep.json(도면 고르기)을 쓸지


class SurveyReq(BaseModel):
    path: str
    llm: Optional[str] = None


class PrepReq(BaseModel):
    path: str
    prep: Dict[str, Any]


class PrepAnswerReq(BaseModel):
    path: str
    key: str
    output: Optional[Dict[str, Any]] = None


class UploadReq(BaseModel):
    name: str


class AnswerReq(BaseModel):
    key: str
    output: Dict[str, Any]


class OkReq(BaseModel):
    key: str
    auto_rerun: bool = True            # 남은 항목이 없으면 바로 다시 실행


class BoxReq(BaseModel):
    key: str
    box: List[float]                   # 도면 좌표 x0, y0, x1, y1
    kind: Optional[str] = None         # S02 뷰 종류
    label: Optional[str] = None
    unit_key: Optional[str] = None     # S07: 없으면 새 유닛
    view_id: Optional[str] = None      # S07: 없으면 상자 중심이 든 뷰
    auto_rerun: bool = False


class SurveyBoxReq(BaseModel):
    path: str
    file: str
    box: List[float]


class EditReq(BaseModel):
    unit: str
    value: Dict[str, Any]


class AgentStartReq(BaseModel):
    path: str
    llm: Optional[str] = None
    instr: List[str] = []
    cont: bool = False                 # 이전 실행의 작업 상태에서 이어서(지시 누적)
    max_steps: Optional[int] = None


class AgentInstrReq(BaseModel):
    text: str


class FlowStartReq(BaseModel):
    path: str
    llm: Optional[str] = None          # none = 규칙 기준선, openai·rawhttp·exchange:폴더
    file: Optional[str] = None         # 폴더 안 도면 1장(없으면 첫 장)
    confirm: str = "human"             # human = S1에서 멈춰 영역 확인
    instr: str = ""


class FlowRegionsReq(BaseModel):
    regions: List[Dict[str, Any]]


class PoseReq(BaseModel):
    q: Dict[str, float]


def create_app(cfg: dict, work_root: Path, start: Optional[Path] = None,
               start_opts: Optional[RunOptions] = None, agent_factory: Optional[ClientFactory] = None,
               flow_factory: Optional[FlowFactory] = None) -> FastAPI:
    wb = Workbench(cfg, work_root)
    job = AgentJob(wb, agent_factory)
    fjob = FlowJob(wb, flow_factory)
    mode = str((cfg.get("agent") or {}).get("mode", "agent"))
    ucfg = cfg.get("ui") or {}
    app = FastAPI(title="eqtwin 작업대", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.wb = wb
    app.state.job = job
    app.state.flow = fjob
    if start is not None and mode == "sites":
        wb.open(start, start_opts or RunOptions())

    @app.exception_handler(WorkbenchError)
    async def _wb_err(_req: Request, e: WorkbenchError):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/state")
    def state():
        st = wb.state()
        st["mode"] = mode
        if start is not None:
            st["start"] = str(start)
        st["agent"] = {k: v for k, v in job.state(10 ** 9).items() if k != "steps"}
        st["flow"] = {k: fjob.state()[k] for k in ("status", "file", "llm")}
        return st

    # ---- 워크플로우(R24, 문서 08) ---------------------------------------------------------
    @app.post("/api/flow/start")
    def flow_start(req: FlowStartReq):
        if req.confirm not in ("human", "auto", "none"):
            raise HTTPException(400, "confirm은 human/auto/none")
        return fjob.start(Path(req.path), req.llm or None, req.file or None, req.confirm, req.instr)

    @app.get("/api/flow/state")
    def flow_state():
        return fjob.state()

    @app.post("/api/flow/regions")
    def flow_regions(req: FlowRegionsReq):
        return fjob.set_regions(req.regions)

    @app.get("/api/flow/sheet")
    def flow_sheet():
        return fjob.sheet()

    @app.get("/api/flow/model")
    def flow_model():
        return fjob.model()

    @app.get("/api/flow/file/{name}")
    def flow_file(name: str):
        return FileResponse(fjob.file(name), filename=name)

    # ---- LLM 에이전트(R20) ----------------------------------------------------------------
    @app.post("/api/agent/start")
    def agent_start(req: AgentStartReq):
        return job.start(Path(req.path), req.llm or None, req.instr, req.cont, req.max_steps)

    @app.get("/api/agent/state")
    def agent_state(since: int = 0):
        return job.state(since)

    @app.post("/api/agent/instr")
    def agent_instr(req: AgentInstrReq):
        return job.instruct(req.text)

    @app.post("/api/agent/stop")
    def agent_stop():
        return job.stop()

    @app.get("/api/agent/img/{n}/{k}.png")
    def agent_img(n: int, k: int):
        return Response(job.image(n, k), media_type="image/png")

    @app.get("/api/agent/model")
    def agent_model():
        return job.model()

    @app.get("/api/agent/file/{name}")
    def agent_file(name: str):
        return FileResponse(job.file(name), filename=name)

    @app.get("/api/folders")
    def folders(root: Optional[str] = None):
        r = Path(root) if root else default_drawings_root(cfg)
        rows = list_folders(r)
        up = upload_root(cfg)
        ups = sorted(list_folders(up, source="upload"), key=lambda x: -x["mtime"]) if up != r else []
        return {"root": str(r), "upload_root": str(up), "folders": ups + rows, "note": folders_note(r, rows)}

    @app.post("/api/upload/new")
    def upload_new(req: UploadReq):
        p = new_upload_folder(cfg, req.name)
        return {"folder": p.name, "path": str(p)}

    @app.post("/api/upload/file")
    async def upload_file(request: Request, folder: str, name: str):
        """파일 1개를 요청 본문(바이트) 그대로 받는다. multipart를 쓰지 않아 새 패키지가 필요 없다."""
        dst = upload_target(cfg, folder, name)
        limit = int(float(ucfg.get("upload_max_mb", 300)) * 1024 * 1024)
        n = 0
        tmp = dst.with_name(dst.name + ".part")
        try:
            with open(tmp, "wb") as f:
                async for chunk in request.stream():
                    n += len(chunk)
                    if n > limit:
                        raise WorkbenchError(f"파일이 너무 큼(설정 ui.upload_max_mb = {limit // 1048576} MB): {name}")
                    f.write(chunk)
            if n == 0:
                raise WorkbenchError(f"빈 파일: {name}")
            tmp.replace(dst)
        finally:
            if tmp.exists():
                tmp.unlink()
        return {"name": dst.name, "bytes": n}

    @app.post("/api/open")
    def open_(req: OpenReq):
        fx = req.fixture
        if fx == "auto":
            p = Path(req.path) / "labels.json"
            fx = str(p) if p.exists() else None
        fsites = str((cfg.get("ui") or {}).get("fixture_sites", "S08,S20"))
        return wb.open(Path(req.path), RunOptions(llm=req.llm or None, fixture=fx or None, diag=req.diag,
                                                  fixture_sites=fsites),
                       resume=req.resume, use_prep=req.use_prep)

    @app.post("/api/survey")
    def survey(req: SurveyReq):
        return wb.survey(Path(req.path), req.llm or None)

    @app.post("/api/survey/answer")
    def survey_answer(req: PrepAnswerReq):
        return wb.survey_answer(Path(req.path), req.key, req.output)

    @app.get("/api/survey/sheet")
    def survey_sheet(path: str, file: str):
        return wb.survey_sheet(Path(path), file)

    @app.post("/api/survey/box")
    def survey_box(req: SurveyBoxReq):
        return wb.survey_box(Path(req.path), req.file, req.box)

    @app.post("/api/prep")
    def prep_save(req: PrepReq):
        return wb.save_prep(Path(req.path), req.prep)

    @app.post("/api/prep/clear")
    def prep_clear(req: SurveyReq):
        return wb.clear_prep(Path(req.path))

    @app.get("/api/thumb.png")
    def thumb(path: str, file: str, box: Optional[str] = None, px: Optional[int] = None):
        b = None
        if box:
            try:
                b = [float(v) for v in box.split(",")]
                assert len(b) == 4
            except (ValueError, AssertionError):
                raise HTTPException(400, "box=x0,y0,x1,y1") from None
        return Response(wb.thumb(Path(path), file, b, px), media_type="image/png")

    @app.post("/api/rerun")
    def rerun():
        return wb.rerun()

    @app.get("/api/sheets")
    def sheets():
        return wb.sheets()

    @app.get("/api/sheet/{stem}")
    def sheet(stem: str):
        return wb.sheet(stem)

    @app.get("/api/spec")
    def spec():
        return wb.spec()

    @app.get("/api/unit/{uid}")
    def unit(uid: str):
        return wb.unit(uid)

    @app.post("/api/edit")
    def edit(req: EditReq):
        return wb.edit_unit(req.unit, req.value)

    @app.post("/api/edit/undo")
    def undo():
        return wb.undo_edit()

    @app.get("/api/queue")
    def queue():
        return wb.queue()

    @app.post("/api/answer")
    def answer(req: AnswerReq):
        return wb.answer(req.key, req.output)

    @app.post("/api/answer/ok")
    def answer_ok(req: OkReq):
        return wb.answer_ok(req.key, req.auto_rerun)

    @app.post("/api/answer/box")
    def answer_box(req: BoxReq):
        return wb.box_answer(req.key, req.box, req.kind, req.label, req.unit_key, req.view_id, req.auto_rerun)

    @app.post("/api/unanswer")
    def unanswer(req: AnswerReq):
        return wb.unanswer(req.key)

    @app.get("/api/model")
    def model():
        return wb.model()

    @app.post("/api/pose")
    def pose(req: PoseReq):
        return wb.pose(req.q)

    @app.get("/api/capture.png")
    def capture(unit: Optional[str] = None, sheet: Optional[str] = None):
        if wb.work is None:
            raise HTTPException(400, "열린 설비가 없음")
        p = wb.capture(wb.work / "captures" / f"{sheet or 'all'}_{unit or 'all'}.png", unit=unit, sheet=sheet)
        return Response(p.read_bytes(), media_type="image/png")

    @app.get("/api/file/{name}")
    def file(name: str):
        if wb.work is None or name not in DOWNLOADABLE or not (wb.work / name).exists():
            raise HTTPException(404, "파일 없음")
        return FileResponse(wb.work / name, filename=name)

    return app


def serve(cfg: dict, work_root: Path, host: str, port: int, start: Optional[Path] = None,
          start_opts: Optional[RunOptions] = None, open_browser: bool = True,
          agent_factory: Optional[ClientFactory] = None, flow_factory: Optional[FlowFactory] = None) -> None:
    import threading
    import webbrowser

    import uvicorn
    app = create_app(cfg, work_root, start, start_opts, agent_factory, flow_factory)
    url = f"http://{host}:{port}"
    print(f"작업대: {url}  (끝내려면 Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
