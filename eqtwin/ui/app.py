"""작업대 화면 서버(localhost). `python run.py ui` 가 띄운다.

외부 접속을 받지 않도록 기본 host는 127.0.0.1. 화면 파일은 eqtwin/ui/static (외부 CDN 없음, D-058).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..pipeline.session import RunOptions
from .workbench import Workbench, WorkbenchError, default_drawings_root, list_folders

STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADABLE = {"spec.json", "model.glb", "model.joints.json", "report.json", "human_queue.json", "calls.jsonl",
                "human_answers.json", "edits.json", "diag.json"}


class OpenReq(BaseModel):
    path: str
    llm: Optional[str] = None
    fixture: Optional[str] = None      # "auto" = 폴더의 labels.json
    diag: Optional[bool] = None
    resume: bool = True


class AnswerReq(BaseModel):
    key: str
    output: Dict[str, Any]


class EditReq(BaseModel):
    unit: str
    value: Dict[str, Any]


class PoseReq(BaseModel):
    q: Dict[str, float]


def create_app(cfg: dict, work_root: Path, start: Optional[Path] = None,
               start_opts: Optional[RunOptions] = None) -> FastAPI:
    wb = Workbench(cfg, work_root)
    app = FastAPI(title="eqtwin 작업대", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.wb = wb
    if start is not None:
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
        return wb.state()

    @app.get("/api/folders")
    def folders(root: Optional[str] = None):
        r = Path(root) if root else default_drawings_root(cfg)
        return {"root": str(r), "folders": list_folders(r)}

    @app.post("/api/open")
    def open_(req: OpenReq):
        fx = req.fixture
        if fx == "auto":
            p = Path(req.path) / "labels.json"
            fx = str(p) if p.exists() else None
        return wb.open(Path(req.path), RunOptions(llm=req.llm or None, fixture=fx or None, diag=req.diag),
                       resume=req.resume)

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
          start_opts: Optional[RunOptions] = None, open_browser: bool = True) -> None:
    import threading
    import webbrowser

    import uvicorn
    app = create_app(cfg, work_root, start, start_opts)
    url = f"http://{host}:{port}"
    print(f"작업대: {url}  (끝내려면 Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
