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


class TwinReq(BaseModel):
    path: str
    tags: Optional[str] = None
    signals: Optional[str] = None


class CodeReq(BaseModel):
    stem: str
    part: str
    code: str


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
        self.reads: Dict[str, dict] = {}
        self.client_factory = None     # 시험에서 LLM 자리를 꽂는다. 없으면 설정의 llm.client
        self.twin = None               # 트윈 장면(R30)
        self.twin_t0 = time.time()

    def twin_open(self, path: str, tags: Optional[str] = None, signals: Optional[str] = None) -> dict:
        from ..twin.scene import Twin
        p = Path(path).expanduser()
        if not p.exists():
            raise UiError(f"경로 없음: {p}")
        try:
            self.twin = Twin(p, Path(tags) if tags else None, Path(signals) if signals else None)
        except (OSError, ValueError, KeyError) as e:
            raise UiError(f"장면을 열지 못함: {type(e).__name__}: {e}")
        self.twin_t0 = time.time()
        return self.twin_summary()

    def twin_summary(self) -> dict:
        tw = self._tw()
        return {"nodes": [{k: n[k] for k in ("id", "name", "parent", "has_mesh")} for n in tw.scene["nodes"]],
                "parts": len(tw.part_ids), "tagged": len(tw.table), "mode": tw.mode, "warnings": tw.warnings}

    def _tw(self):
        if self.twin is None:
            raise UiError("열린 트윈 장면이 없음")
        return self.twin

    def llm_client(self):
        if self.client_factory is not None:
            return self.client_factory()
        kind = (self.cfg.get("llm") or {}).get("client", "none")
        if kind in ("none", "", "script"):
            return None
        from ..inhouse import _client
        return _client(self.cfg, kind)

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

    def _stage(self, j: dict, name: str, fn, live: bool = False) -> Any:
        st = {"name": name, "status": "running", "t0": time.time(), "sec": None, "note": ""}
        j["stages"].append(st)
        try:
            out = fn(lambda msg: st.__setitem__("note", str(msg).strip()[:200])) if live else fn()
            st["status"] = "ok"
            st["note"] = out.get("note", st["note"]) if isinstance(out, dict) else st["note"]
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
            client = self.llm_client()
            if client is not None:
                for p in self.reads[stem]["parts"]:
                    key = f"{p['sheet']}.{p['part']}"
                    self._stage(j, f"S2~S6 {key} LLM 모델링", lambda note, p=p, key=key: self._model_part(
                        stem, d, p, key, client, note), live=True)
                self._compose(d)
            elif ans.exists():
                self._stage(j, "시험 세트 정답 모델", lambda: self._answer_model(ans, d))
            j["status"] = "ok"
        except Exception as e:     # 단계 기록에 이미 남김
            j["status"] = "fail"
            j["error"] = f"{type(e).__name__}: {e}"[:300]
        j["sec"] = round(time.time() - j["started"], 2)
        (d / "run.json").write_text(json.dumps(self.job(stem), ensure_ascii=False, indent=1), encoding="utf-8")

    def _model_part(self, stem: str, d: Path, p: dict, key: str, client, note) -> dict:
        """부품 하나 S2~S6. 시도마다 단계 설명을 바로 바꿔 화면에 보인다."""
        from ..llm.calls import CallLog, Caller
        from ..model.pipeline import run_part
        res = self.reads[stem]
        sh = next((x for x in res["s1"]["sheets"] if x["id"] == p["sheet"]), None)
        pd = d / "parts" / key
        r = run_part(p, Caller(client, CallLog(pd, getattr(client, "name", "llm"))), pd, log=note, sheet=sh)
        v = (next((a for a in r["attempts"] if a["n"] == r["best"]), {}) or {}).get("verify") or {}
        return {"note": f"{r['code']} · 점수 {v.get('score')} · 치수 {v.get('dims_ok')}/{v.get('dims_checked')} · "
                        f"호출 {sum(r['calls'].values())}"}

    def _compose(self, d: Path) -> None:
        """부품 모델들을 옆으로 늘어놓아 화면 3D용 model.step 하나로(조립 배치는 assembly 명령)."""
        import cadquery as cq

        from ..cad import export as E
        shapes, x = [], 0.0
        for f in sorted((d / "parts").glob("*/model.step")):
            s = E.to_origin(E.load(f))
            shapes.append(s.translate(cq.Vector(x, 0, 0)))
            x += s.BoundingBox().xlen + 30.0
        gl = d / "model.glb"
        if gl.exists():
            gl.unlink()
        if shapes:
            E.write_step(cq.Compound.makeCompound(shapes), d / "model.step")

    def part_read(self, stem: str, key: str) -> dict:
        if stem not in self.reads:
            from ..read import run as RR
            self.reads[stem] = RR.read_file(self.dxf(stem))
        p = next((pp for pp in self.reads[stem]["parts"] if f"{pp['sheet']}.{pp['part']}" == key), None)
        if p is None:
            raise UiError(f"부품 없음: {key}")
        return p

    def parts(self, stem: str) -> List[dict]:
        """부품마다 모델 결과(코드·점수·치수·사유 코드). 실행 전이면 읽기 결과의 부품만."""
        d = self.stem_dir(stem)
        out = []
        keys = []
        if stem in self.reads:
            keys = [f"{p['sheet']}.{p['part']}" for p in self.reads[stem]["parts"]]
        keys += sorted(x.name for x in (d / "parts").glob("*") if x.is_dir() and x.name not in keys)
        for k in keys:
            rp = d / "parts" / k / "result.json"
            row = {"part": k, "code": None}
            if rp.exists():
                r = json.loads(rp.read_text(encoding="utf-8"))
                a = next((x for x in r.get("attempts", []) if x["n"] == r.get("best")), {}) or {}
                row.update(code=r.get("code"), best=r.get("best"), attempts=len(r.get("attempts", [])),
                           verify=a.get("verify"), reasons=[x["code"] for x in r.get("reasons", [])],
                           views=list(json.loads((d / "parts" / k / "verify.json").read_text(encoding="utf-8"))
                                      .get("views", {})) if (d / "parts" / k / "verify.json").exists() else [])
            out.append(row)
        return out

    def overlay(self, stem: str, key: str, view: str) -> str:
        from ..cad import export as E
        from ..model.overlay import overlay_svg
        p = self.part_read(stem, key)
        f = self.stem_dir(stem) / "parts" / key / "model.step"
        if not f.exists():
            raise UiError("모델 없음: 먼저 실행하거나 코드를 돌리세요")
        if view not in p["geom"]:
            raise UiError(f"뷰 없음: {view}")
        return overlay_svg(p, E.to_origin(E.load(f)), view)

    def code(self, stem: str, key: str) -> str:
        f = self.stem_dir(stem) / "parts" / key / "model.py"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def rerun(self, stem: str, key: str, code: str) -> dict:
        """사람이 고친 코드로 S4 실행 → S5 대조(LLM 없이). 부품 결과와 화면 3D를 바꾼다."""
        from ..model.pipeline import run_code_part
        p = self.part_read(stem, key)
        d = self.stem_dir(stem)
        sh = next((x for x in self.reads[stem]["s1"]["sheets"] if x["id"] == p["sheet"]), None)
        r = run_code_part(p, code, d / "parts" / key, timeout_s=float((self.cfg.get("cad") or {}).get("timeout_s", 60)),
                          sheet=sh)
        if r["code"] != "MODEL_FAIL":
            self._compose(d)
        last = r["attempts"][-1]
        return {"part": key, "code": r["code"], "attempt": last["n"], "verify": last.get("verify"),
                "error": (last["run"].get("error") or {}).get("type") if not last["run"]["ok"] else None}

    def _read(self, stem: str, d: Path) -> dict:
        """도면 읽기: drawing·summary·dwg.json, 자동 영역(regions_auto.json), 뷰별 형상선 크롭.
        사용자가 잡은 영역(regions.json)이 없을 때만 자동 영역을 regions.json으로 쓴다."""
        from ..read import crop as RC
        from ..read import run as RR
        res = RR.read_file(self.dxf(stem))
        self.reads[stem] = res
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

    @app.get("/api/parts")
    def parts(stem: str):
        return S.parts(stem)

    @app.get("/api/overlay.svg")
    def overlay(stem: str, part: str, view: str = "front"):
        return Response(S.overlay(stem, part, view), media_type="image/svg+xml")

    @app.get("/api/code")
    def code(stem: str, part: str):
        return {"part": part, "code": S.code(stem, part)}

    @app.post("/api/code")
    def rerun(req: CodeReq):
        return S.rerun(req.stem, req.part, req.code)

    @app.get("/twin")
    def twin_page():
        return FileResponse(STATIC / "twin.html")

    @app.post("/api/twin/open")
    def twin_open(req: TwinReq):
        return S.twin_open(req.path, req.tags, req.signals)

    @app.get("/api/twin/summary")
    def twin_summary():
        return S.twin_summary()

    @app.get("/api/twin/scene")
    def twin_scene():
        return S._tw().scene["payload"]

    @app.get("/api/twin/state")
    def twin_state(t: Optional[float] = None):
        return S._tw().state(t if t is not None else time.time() - S.twin_t0)

    @app.get("/api/twin/info")
    def twin_info(id: str):
        return S._tw().info(id)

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
