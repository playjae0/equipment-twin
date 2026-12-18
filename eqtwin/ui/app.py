"""작업대 화면 서버(localhost). `python run.py ui` 가 띄운다.

외부 접속을 받지 않도록 기본 host는 127.0.0.1. 화면 파일은 eqtwin/ui/static (외부 CDN 없음).
흐름: 폴더 고르기 또는 끌어다 놓기 → DWG면 DXF로 변환 → 도면 그림·영역 표시 → 실행(단계가 끝날 때마다 화면에 표시)
→ 3D 보기(model.step → 화면 삼각형).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..io.dwg import prepare_drawings
from .files import (UiError, default_drawings_root, folders_note, list_folders, new_upload_folder, safe_name,
                    upload_root, upload_target, work_root)

STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADABLE = {"model.step", "model.glb", "s0.json", "run.json", "regions.json", "regions_auto.json", "calls.jsonl",
                "drawing.json", "summary.json", "dwg.json"}
REGION_KINDS = ("view", "part", "iso", "section", "detail", "table", "title", "other")


class OpenReq(BaseModel):
    path: str


class UploadReq(BaseModel):
    name: str


class RegionsReq(BaseModel):
    stem: str
    regions: List[Dict[str, Any]]


class RunReq(BaseModel):
    stem: str


class Session:
    """열린 설비 폴더 하나와 그 실행 상태."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.root = work_root(cfg)
        self.src: Optional[Path] = None
        self.dxf_dir: Optional[Path] = None
        self.convert: Optional[dict] = None
        self.jobs: Dict[str, dict] = {}
        self.lock = threading.Lock()

    # ---- 폴더 ----------------------------------------------------------------------------------
    def work(self) -> Path:
        if self.src is None:
            raise UiError("열린 폴더가 없음")
        return self.root / safe_name(self.src.name, "equipment")

    def open(self, path: str) -> dict:
        src = Path(path)
        if not src.is_dir():
            raise UiError(f"폴더 없음: {path}")
        self.src = src
        dxf_dir, rep = prepare_drawings(src, self.work(), self.cfg.get("dwg") or {})
        self.dxf_dir = dxf_dir
        self.convert = None
        if rep is not None:
            self.convert = {"total": len(rep.items), "ok": rep.ok, "codes": rep.codes(), "message": rep.message(),
                            "failed": [{"file": i.src, "code": i.code} for i in rep.failed]}
        return self.state()

    def drawings(self) -> List[dict]:
        if self.dxf_dir is None:
            return []
        out = []
        files = {p.name: p for p in list(self.dxf_dir.glob("*.dxf")) + list(self.dxf_dir.glob("*.DXF"))}
        for name in sorted(files):
            p = files[name]
            w = self.work() / safe_name(p.stem, "sheet")
            out.append({"stem": p.stem, "file": p.name, "kb": round(p.stat().st_size / 1024, 1),
                        "regions": (w / "regions.json").exists(), "model": (w / "model.step").exists(),
                        "answer": (p.parent / f"{p.stem}.answer.json").exists()})
        return out

    def dxf(self, stem: str) -> Path:
        if self.dxf_dir is None:
            raise UiError("열린 폴더가 없음")
        s = safe_name(stem, "")
        for ext in (".dxf", ".DXF"):
            p = self.dxf_dir / (s + ext)
            if s and p.exists():
                return p
        raise UiError(f"도면 없음: {stem}")

    def stem_dir(self, stem: str) -> Path:
        d = self.work() / safe_name(stem, "sheet")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def state(self) -> dict:
        return {"version": __version__, "opened": self.src is not None, "src": str(self.src) if self.src else None,
                "dxf_dir": str(self.dxf_dir) if self.dxf_dir else None, "convert": self.convert,
                "drawings": self.drawings()}

    # ---- 그림·영역 -------------------------------------------------------------------------------
    def sheet(self, stem: str, px: int) -> tuple:
        from ..io import sheet as SH
        src = self.dxf(stem)
        d = self.stem_dir(stem)
        key = d / f"sheet_{px}.png"
        meta = d / f"sheet_{px}.json"
        if key.exists() and meta.exists() and key.stat().st_mtime >= src.stat().st_mtime:
            return key.read_bytes(), json.loads(meta.read_text(encoding="utf-8"))
        png, ext = SH.render_png(SH.load(src), px)
        info = {"extent": [round(x, 4) for x in ext], "px": px}
        key.write_bytes(png)
        meta.write_text(json.dumps(info), encoding="utf-8")
        return png, info

    def regions(self, stem: str) -> List[dict]:
        self.dxf(stem)
        p = self.stem_dir(stem) / "regions.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def save_regions(self, stem: str, regions: List[dict]) -> List[dict]:
        self.dxf(stem)
        out = []
        for r in regions:
            box = r.get("box")
            if not (isinstance(box, list) and len(box) == 4 and all(isinstance(x, (int, float)) for x in box)):
                raise UiError("영역 box는 숫자 4개(x0, y0, x1, y1)")
            kind = r.get("kind", "view")
            if kind not in REGION_KINDS:
                raise UiError(f"영역 종류 {kind}: {', '.join(REGION_KINDS)} 중 하나")
            x0, y0, x1, y1 = box
            out.append({"box": [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], "kind": kind,
                        "label": str(r.get("label", ""))[:40], "part": str(r.get("part", ""))[:40]})
        (self.stem_dir(stem) / "regions.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
        return out

    # ---- 실행 ----------------------------------------------------------------------------------
    def run(self, stem: str) -> dict:
        self.dxf(stem)
        with self.lock:
            j = self.jobs.get(stem)
            if j and j["status"] == "running":
                return self.job(stem)
            j = {"stem": stem, "status": "running", "stages": [], "started": time.time(), "error": None}
            self.jobs[stem] = j
        threading.Thread(target=self._run, args=(stem, j), daemon=True).start()
        return self.job(stem)

    def _stage(self, j: dict, name: str, fn) -> Any:
        st = {"name": name, "status": "running", "t0": time.time(), "sec": None, "note": ""}
        j["stages"].append(st)
        try:
            out = fn()
            st["status"] = "ok"
            st["note"] = out.get("note", "") if isinstance(out, dict) else ""
            return out
        except Exception as e:
            st["status"] = "fail"
            st["note"] = f"{type(e).__name__}: {e}"[:300]
            raise
        finally:
            st["sec"] = round(time.time() - st["t0"], 2)

    def _run(self, stem: str, j: dict) -> None:
        from ..io import sheet as SH
        d = self.stem_dir(stem)
        try:
            def s0():
                st = SH.stats(SH.load(self.dxf(stem)))
                (d / "s0.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
                return {"note": f"엔티티 {st['total']['entities']} · 레이어 {len(st['layers'])} · "
                                f"치수 {st['types'].get('DIMENSION', 0)}"}
            self._stage(j, "S0 도면 읽기", s0)
            self._stage(j, "S1 시트 나누기·선계산", lambda: self._read(stem, d))
            ans = self.dxf(stem).parent / f"{stem}.answer.json"
            if ans.exists():
                self._stage(j, "시험 세트 정답 모델", lambda: self._answer_model(ans, d))
            j["status"] = "ok"
        except Exception as e:     # 단계 기록에 이미 남김
            j["status"] = "fail"
            j["error"] = f"{type(e).__name__}: {e}"[:300]
        j["sec"] = round(time.time() - j["started"], 2)
        (d / "run.json").write_text(json.dumps(self.job(stem), ensure_ascii=False, indent=1), encoding="utf-8")

    def _read(self, stem: str, d: Path) -> dict:
        """도면 읽기: drawing·summary·dwg.json, 자동 영역(regions_auto.json), 뷰별 형상선 크롭.
        사용자가 잡은 영역(regions.json)이 없을 때만 자동 영역을 regions.json으로 쓴다."""
        from ..read import crop as RC
        from ..read import run as RR
        res = RR.read_file(self.dxf(stem))
        RR.write(res, d)
        auto = RR.regions(res)
        (d / "regions_auto.json").write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding="utf-8")
        if not (d / "regions.json").exists():
            (d / "regions.json").write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding="utf-8")
        RC.write_crops(res, d / "crops")
        n_v = sum(len(p["views"]) for p in res["parts"])
        n_w = sum(len(p["summary"]["consistency"]) for p in res["parts"])
        meth = ",".join(sorted({s["method"] for s in res["s1"]["sheets"]}))
        return {"note": f"도곽 {len(res['s1']['sheets'])} · 부품 {len(res['parts'])} · 뷰 {n_v} · "
                        f"투영 {meth} · 경고 {n_w}"}

    def _answer_model(self, ans: Path, d: Path) -> dict:
        """시험 세트 도면이면 정답 CadQuery 모델을 실행해 model.step으로(화면·내보내기 경로 점검용)."""
        import cadquery as cq

        from ..cad import export as E
        from ..testset.gen import run_model
        a = json.loads(ans.read_text(encoding="utf-8"))
        shapes, x = [], 0.0
        for p in a.get("parts", []):
            s, _ = run_model(p["name"], d / "_answer")
            shapes.append(s.moved(cq.Location(cq.Vector(x, 0, 0))))
            x += s.BoundingBox().xlen + 30.0
        if not shapes:
            return {"note": "부품 없음"}
        E.write_step(cq.Compound.makeCompound(shapes), d / "model.step")
        gl = d / "model.glb"
        if gl.exists():
            gl.unlink()
        return {"note": f"부품 {len(shapes)}개 → model.step"}

    def job(self, stem: str) -> dict:
        j = self.jobs.get(stem)
        if j is None:
            p = self.stem_dir(stem) / "run.json"
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"stem": stem, "status": "none",
                                                                                 "stages": []}
        out = {k: v for k, v in j.items() if k != "stages"}
        out["stages"] = [{k: v for k, v in s.items() if k != "t0"}
                         | {"sec": s["sec"] if s["sec"] is not None else round(time.time() - s["t0"], 2)}
                         for s in list(j["stages"])]
        return out

    def model(self, stem: str) -> dict:
        from ..cad import export as E
        p = self.stem_dir(stem) / "model.step"
        if not p.exists():
            return dict(E.EMPTY_MODEL)
        tol = float((self.cfg.get("cad") or {}).get("mesh_tol", 0.1))
        shp = E.load(p)
        return E.viewer_payload([(f"P{i + 1}", s) for i, s in enumerate(shp.Solids() or [shp])], tol=tol)


def create_app(cfg: dict, start: Optional[Path] = None) -> FastAPI:
    app = FastAPI(title="eqtwin 작업대", version=__version__)
    S = Session(cfg)
    app.state.session = S
    px_default = int((cfg.get("ui") or {}).get("sheet_px", 1600))
    max_mb = float((cfg.get("ui") or {}).get("upload_max_mb", 300))
    if start is not None:
        S.open(str(start))

    @app.exception_handler(UiError)
    async def _ui_err(_req, e: UiError):
        return JSONResponse({"error": str(e)}, status_code=400)

    def px_of(px: int) -> int:
        return max(256, min(4096, px or px_default))

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    def state():
        return S.state()

    @app.get("/api/folders")
    def folders():
        root = default_drawings_root(cfg)
        rows = list_folders(root) + list_folders(upload_root(cfg), source="upload")
        return {"root": str(root), "folders": rows, "note": folders_note(root, rows)}

    @app.post("/api/open")
    def open_(req: OpenReq):
        return S.open(req.path)

    @app.post("/api/upload/new")
    def upload_new(req: UploadReq):
        p = new_upload_folder(cfg, req.name)
        return {"folder": p.name, "path": str(p)}

    @app.post("/api/upload/file")
    async def upload_file(request: Request, folder: str, name: str):
        dst = upload_target(cfg, folder, name)
        body = await request.body()
        if len(body) > max_mb * 1024 * 1024:
            raise UiError(f"파일이 너무 큼: {name} ({len(body) / 1048576:.0f}MB > {max_mb:.0f}MB)")
        dst.write_bytes(body)
        return {"file": dst.name, "bytes": len(body)}

    @app.get("/api/sheet.png")
    def sheet_png(stem: str, px: int = 0):
        png, _ = S.sheet(stem, px_of(px))
        return Response(png, media_type="image/png")

    @app.get("/api/sheet/info")
    def sheet_info(stem: str, px: int = 0):
        return S.sheet(stem, px_of(px))[1]

    @app.get("/api/regions")
    def regions(stem: str):
        return {"stem": stem, "regions": S.regions(stem), "kinds": list(REGION_KINDS)}

    @app.post("/api/regions")
    def save_regions(req: RegionsReq):
        return {"stem": req.stem, "regions": S.save_regions(req.stem, req.regions)}

    @app.post("/api/run")
    def run(req: RunReq):
        return S.run(req.stem)

    @app.get("/api/run/state")
    def run_state(stem: str):
        return S.job(stem)

    @app.get("/api/model")
    def model(stem: str):
        return S.model(stem)

    @app.get("/api/file")
    def file(stem: str, name: str):
        if name not in DOWNLOADABLE:
            raise HTTPException(404, "받을 수 없는 파일")
        d = S.stem_dir(stem)
        p = d / name
        if name == "model.glb" and not p.exists() and (d / "model.step").exists():
            from ..cad import export as E
            shp = E.load(d / "model.step")
            E.write_glb([(f"P{i + 1}", s) for i, s in enumerate(shp.Solids() or [shp])], p)
        if not p.exists():
            raise HTTPException(404, f"아직 없음: {name}")
        return FileResponse(p, filename=f"{safe_name(stem)}_{name}")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def serve(cfg: dict, host: str, port: int, start: Optional[Path] = None, open_browser: bool = True) -> None:
    import webbrowser

    import uvicorn
    app = create_app(cfg, start)
    url = f"http://{host}:{port}"
    print(f"작업대: {url}  (끝내려면 Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
