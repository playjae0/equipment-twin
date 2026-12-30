"""설비 3D 화면과 보관함 API."""
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from .files import UiError
from .library import Library, add_routes
from .assembly import add_assembly_routes
from .parts import add_part_routes

STATIC = Path(__file__).resolve().parent / "static"


def create_app(cfg: dict) -> FastAPI:
    app = FastAPI(title="설비 3D", version=__version__)
    max_mb = float((cfg.get("ui") or {}).get("upload_max_mb", 300))

    @app.exception_handler(UiError)
    async def _ui_err(_req, e: UiError):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.get("/")
    def index():
        return RedirectResponse("/app")

    app.state.library = Library(cfg)
    add_routes(app, app.state.library, STATIC / "app" / "index.html", max_mb)
    add_part_routes(app, app.state.library)
    add_assembly_routes(app, app.state.library)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def serve(cfg: dict, host: str, port: int, open_browser: bool = True) -> None:
    import webbrowser

    import uvicorn
    app = create_app(cfg)
    url = f"http://{host}:{port}/app"
    print(f"설비 3D {url}  (끝내려면 Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
