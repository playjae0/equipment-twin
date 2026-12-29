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
from . import scenes as SCN
from .library import Library, add_routes
from .files import (UiError, default_drawings_root, folders_note, list_folders, new_upload_folder, safe_name,
                    upload_root, upload_target, work_root)

STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADABLE = {"model.step", "model.glb", "s0.json", "run.json", "regions.json", "regions_auto.json", "calls.jsonl",
                "drawing.json", "summary.json", "dwg.json"}
ASSEMBLY_FILES = {"assembly.glb": "조립 3D 장면 glb(트윈용)", "U1.step": "조립 3D 모델 STEP", "tags.csv": "태그 표 틀(CSV)",
                  "assembly.json": "조립 기록(JSON)"}
TODO_BY_CODE = {"MODEL_BEST": " → 부품 모델 칸 [겹쳐 보기]로 차이를 보고 [코드 고치기]로 고치세요",
                "MODEL_FAIL": " → 부품 모델 칸 [코드 고치기]로 코드를 넣어 다시 돌리세요"}
FILE_LABELS = {"model.step": "3D 모델 STEP(CAD에서 열기)", "model.glb": "3D 모델 glb(화면·뷰어용)",
               "run.json": "실행 기록(JSON)", "s0.json": "도면 개체 수 요약(JSON)", "regions.json": "뷰·부품 영역(JSON)"}
METHOD_TEXT = {"third": "3각법", "first": "1각법"}
CODE_TEXT = {"MODEL_PASS": "통과", "MODEL_BEST": "기준 미달", "MODEL_FAIL": "실패", "LLM_UNSET": "LLM 없음"}
# 읽기 확인할 점: 무슨 일 → 할 일(겹쳐 보기·도면에서 확인)
WARN_READ_TEXT = {"extent_mismatch": "외곽 크기와 치수가 다름(도면 치수를 따름)", "dim_override": "그림과 다른 값으로 덮어쓴 치수가 있음(치수 값을 따름)",
                  "count_mismatch": "개수 표기(예: 4-구멍)와 그림 수가 다름", "dim_target_missing": "치수가 가리키는 선을 찾지 못함",
                  "depth_unknown": "깊이(두께) 치수가 없어 추정함", "method_default": "투영법 표시가 없어 3각법으로 봄",
                  "dims_as_text": "치수가 글자로만 적혀 있음", "scale_conflict": "축척 표기와 치수가 어긋남",
                  "projection_disagree": "투영법 표시와 뷰 배치가 어긋남", "multi_body": "한 부품에 떨어진 덩어리가 여럿",
                  "no_border": "도곽(테두리)이 없음", "no_title": "표제란이 없음", "no_dims": "치수가 없음"}
REGION_KINDS = ("view", "part", "iso", "section", "detail", "table", "title", "other")


def pct(v) -> str:
    try:
        return f"{float(v) * 100:.0f}%"
    except (TypeError, ValueError):
        return "-"


def ensure_glb(d: Path) -> None:
    """model.step이 있고 model.glb가 없거나 더 오래되었으면 glb를 만든다(화면·내려받기용)."""
    st, gl = d / "model.step", d / "model.glb"
    if not st.exists() or (gl.exists() and gl.stat().st_mtime >= st.stat().st_mtime):
        return
    from ..cad import export as E
    shp = E.load(st)
    E.write_glb([(f"P{i + 1}", s) for i, s in enumerate(shp.Solids() or [shp])], gl)


def is_assembly(res: Optional[dict]) -> bool:
    """조립도: 부품표와 풍선이 함께 있는 도면(assy.run.scan과 같은 판정)."""
    if not res:
        return False
    sh = res["s1"]["sheets"]
    return bool([r for s in sh for r in s.get("bom", [])]) and bool([b for s in sh for b in s.get("balloons", [])])


def part_label(key: str, res: Optional[dict] = None) -> str:
    """S001.P1 → '부품 1'(도곽이 여럿이면 '도곽 2 부품 1'). 화면 표시용."""
    import re
    m = re.match(r"S(\d+)\.P(\d+)", key or "")
    if not m:
        return key
    n_sheets = len(res["s1"]["sheets"]) if res else 1
    return (f"도곽 {int(m.group(1))} 부품 {int(m.group(2))}" if n_sheets > 1 or int(m.group(1)) > 1
            else f"부품 {int(m.group(2))}")


class OpenReq(BaseModel):
    path: str


class UploadReq(BaseModel):
    name: str


class RegionsReq(BaseModel):
    stem: str
    regions: List[Dict[str, Any]]


class RunReq(BaseModel):
    stem: str


class SceneSaveReq(BaseModel):
    name: str
    scene: Dict[str, Any]


class RefReq(BaseModel):
    scene: Dict[str, Any]
    node: str
    path: str


class DraftReq(BaseModel):
    kind: str = "image"          # image | ppt | text
    path: str = ""
    dims: bool = False
    text: str = ""
    name: str = ""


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
        self.assy_sheets: set = set()   # 조립 실행에서 조립도로 확인된 도면
        self.client_factory = None     # 시험에서 LLM 자리를 꽂는다. 없으면 설정의 llm.client
        self.twin = None               # 트윈 장면(R30)
        self.twin_quality: Dict[str, str] = {}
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
        self.twin_quality = self._twin_quality(p if p.is_dir() else p.parent)
        # 도면에서 만든 모델이 있는 장면만 조립 기록(모델 기준 판정)이 의미가 있다. 편집기 장면 등은 None(묻지 않음)
        has_models = any((n.get("extras") or {}).get("source") in ("models", "llm", "solid")
                         for n in self.twin.scene["nodes"] if n["id"] in self.twin.part_ids)
        self.twin_record = ((p if p.is_dir() else p.parent) / "ui_assembly.json").exists() if has_models else None
        return self.twin_summary()

    def _twin_quality(self, folder: Path) -> Dict[str, str]:
        """작업대 조립 기록(ui_assembly.json)이 있으면 부품 노드마다 모델 기준 판정(pass·best·fail)."""
        f = folder / "ui_assembly.json"
        if not f.exists() or self.twin is None:
            return {}
        try:
            items = json.loads(f.read_text(encoding="utf-8")).get("items", [])
        except (OSError, ValueError):
            return {}
        by = {}
        for it in items:
            if it.get("model_state"):
                for k in (it.get("dwg_no"), it.get("name")):
                    if k:
                        by[str(k)] = it["model_state"]
        out = {}
        for n in self.twin.scene["nodes"]:
            ex = n.get("extras") or {}
            ms = by.get(str(ex.get("dwg_no") or "")) or by.get(str(n.get("name") or ""))
            if ms and n["id"] in self.twin.part_ids:
                out[n["id"]] = ms
        return out

    def twin_summary(self) -> dict:
        tw = self._tw()
        return {"nodes": [{k: n[k] for k in ("id", "name", "parent", "has_mesh")} for n in tw.scene["nodes"]],
                "parts": len(tw.part_ids), "tagged": len(tw.table), "mode": tw.mode, "warnings": tw.warnings,
                "model_states": getattr(self, "twin_quality", {}), "assembly_record": getattr(self, "twin_record", False)}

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
                        "model_state": self._model_state(w),
                        "assembly": p.stem in self.assy_sheets or is_assembly(self.reads.get(p.stem)),
                        "answer": (p.parent / f"{p.stem}.answer.json").exists()})
        return out

    @staticmethod
    def _model_state(w: Path) -> Optional[str]:
        """부품 결과를 모아 도면 하나의 상태: pass(모두 통과)·best(기준 미달 있음)·fail(실패만)·None(없음)."""
        codes = []
        for f in w.glob("parts/*/result.json"):
            try:
                codes.append(json.loads(f.read_text(encoding="utf-8")).get("code"))
            except (OSError, ValueError):
                continue
        if not codes:
            return None
        if all(c == "MODEL_PASS" for c in codes):
            return "pass"
        return "best" if any(c in ("MODEL_PASS", "MODEL_BEST") for c in codes) else "fail"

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
            st["status"] = out.get("status", "ok") if isinstance(out, dict) else "ok"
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
            self._stage(j, "도면 열기", s0)
            ans = self.dxf(stem).parent / f"{stem}.answer.json"
            client = self.llm_client()
            self._stage(j, "도면 읽기(부품·뷰 나누기)", lambda: self._read(stem, d, has_model=client is not None or ans.exists()))
            res = self.reads[stem]
            if is_assembly(res):
                j["assembly_sheet"] = True
                self._stage(j, "조립도 확인", lambda: {"note": "조립도입니다(부품표·풍선 있음). 단품 모델은 만들지 않고, "
                                                         "부품 배치는 왼쪽 설비 조립 칸에서 합니다", "status": "info"})
            elif client is not None:
                for p in res["parts"]:
                    key = f"{p['sheet']}.{p['part']}"
                    self._stage(j, f"{part_label(key, res)} 모델 만들기(LLM)", lambda note, p=p, key=key: self._model_part(
                        stem, d, p, key, client, note), live=True)
                self._compose(d)
            elif ans.exists():
                self._stage(j, "시험 세트 정답 모델", lambda: self._answer_model(ans, d))
            else:
                for p in res["parts"]:
                    key = f"{p['sheet']}.{p['part']}"
                    self._stage(j, f"{part_label(key, res)} 모델 만들기(LLM)", lambda key=key: {
                        "note": f"LLM이 설정되지 않아 건너뛰었습니다. 부품 모델 칸 {part_label(key, res)}의 "
                                "[코드 고치기]로 코드를 직접 넣거나, config/inhouse.yaml에 LLM을 적으세요", "status": "warn"})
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
        return {"note": f"{CODE_TEXT.get(r['code'], r['code'])} · 선 일치 {pct(v.get('score'))} · 치수 맞음 "
                        f"{v.get('dims_ok', 0)}/{v.get('dims_checked', 0)} · LLM 호출 {sum(r['calls'].values())}번" + TODO_BY_CODE.get(r["code"], ""),
                "status": "ok" if r["code"] == "MODEL_PASS" else "warn" if r["code"] == "MODEL_BEST" else "fail"}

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
            ensure_glb(d)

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
            row = {"part": k, "label": part_label(k, self.reads.get(stem)), "code": None}
            rd = next((x for x in (self.reads.get(stem) or {}).get("parts", []) if f"{x['sheet']}.{x['part']}" == k), None)
            if rd is not None:
                row["n_views"] = len(rd.get("views") or {})
            usage = self.llm_usage(stem)["parts"].get(k) if (d / "parts" / k / "calls.jsonl").exists() else None
            if usage:
                row["llm"] = usage
            if rp.exists():
                r = json.loads(rp.read_text(encoding="utf-8"))
                a = next((x for x in r.get("attempts", []) if x["n"] == r.get("best")), {}) or {}
                row.update(code=r.get("code"), best=r.get("best"), attempts=len(r.get("attempts", [])),
                           verify=a.get("verify"), reasons=[x["code"] for x in r.get("reasons", [])],
                           views=list(json.loads((d / "parts" / k / "verify.json").read_text(encoding="utf-8"))
                                      .get("views", {})) if (d / "parts" / k / "verify.json").exists() else [])
            out.append(row)
        return out

    def overlay(self, stem: str, key: str, view: str, legend: bool = True) -> str:
        from ..cad import export as E
        from ..model.overlay import overlay_svg
        p = self.part_read(stem, key)
        f = self.stem_dir(stem) / "parts" / key / "model.step"
        if not f.exists():
            raise UiError("모델 없음: 먼저 실행하거나 코드를 돌리세요")
        if view not in p["geom"]:
            raise UiError(f"뷰 없음: {view}")
        return overlay_svg(p, E.to_origin(E.load(f)), view, legend=legend)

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
        v = last.get("verify") or {}
        j = self.jobs.get(stem) or self.job(stem)
        if j and j.get("status") not in (None, "none", "running"):
            j.setdefault("stages", []).append({
                "name": f"{part_label(key, self.reads.get(stem))} 고친 코드로 다시 돌리기", "sec": round(last["run"].get("seconds") or 0, 2),
                "status": "ok" if r["code"] == "MODEL_PASS" else "warn" if r["code"] == "MODEL_BEST" else "fail",
                "note": (f"{CODE_TEXT.get(r['code'])} · 선 일치 {pct(v.get('score'))} · 치수 맞음 {v.get('dims_ok', 0)}/{v.get('dims_checked', 0)}"
                         if r["code"] != "MODEL_FAIL" else "코드 실행 실패") + TODO_BY_CODE.get(r["code"], "")})
            if j.get("sec") is not None:
                j["sec"] = round(j["sec"] + (last["run"].get("seconds") or 0), 2)
            self.jobs[stem] = j
            (d / "run.json").write_text(json.dumps(self.job(stem), ensure_ascii=False, indent=1), encoding="utf-8")
        err = last["run"].get("error") or {}
        return {"part": key, "code": r["code"], "code_text": CODE_TEXT.get(r["code"], r["code"]), "attempt": last["n"],
                "verify": last.get("verify"),
                "error": (f"{err.get('type', '')}: {str(err.get('message', ''))[:200]}".strip(": ")
                          if not last["run"]["ok"] else None),
                "error_line": err.get("line") if not last["run"]["ok"] else None}

    def files(self, stem: str) -> List[dict]:
        """내려받을 수 있는(이미 있는) 파일만. glb는 STEP이 있으면 여기서 만들어 둔다."""
        d = self.stem_dir(stem)
        ensure_glb(d)
        state = self._model_state(d)
        out = []
        for name, label in FILE_LABELS.items():
            p = d / name
            if p.exists():
                if name in ("model.step", "model.glb") and state == "best":
                    label += " · 기준 미달 모델"
                out.append({"name": name, "label": label, "kb": round(p.stat().st_size / 1024, 1)})
        return out

    # ---- 조립(설비 폴더 하나) ---------------------------------------------------------------------
    def assembly_dir(self) -> Path:
        return self.work() / "_assembly"

    def assembly_state(self) -> dict:
        j = getattr(self, "assy_job", None)
        if j is None or j.get("src") != str(self.src):
            p = self.assembly_dir() / "ui_assembly.json" if self.src else None
            if p is not None and p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
            return {"status": "none"}
        return {k: v for k, v in j.items() if k != "t0"}

    def assembly_run(self) -> dict:
        if self.dxf_dir is None:
            raise UiError("먼저 설비 폴더를 여세요")
        j = getattr(self, "assy_job", None)
        if j and j.get("status") == "running":
            return self.assembly_state()
        self.assy_job = {"status": "running", "src": str(self.src), "note": "조립도·부품도 읽는 중", "t0": time.time()}
        threading.Thread(target=self._assembly, args=(self.assy_job,), daemon=True).start()
        return self.assembly_state()

    def _assembly(self, j: dict) -> None:
        from ..assy import run as AR
        from ..twin.scene import load_scene, write_tag_template
        out = self.assembly_dir()
        try:
            client = self.llm_client()
            model_fn = None
            codes: Dict[str, str] = {}
            if client is not None:
                from ..cad import export as E
                from ..llm.calls import CallLog, Caller
                from ..model.pipeline import run_part

                def model_fn(part, d):
                    r = run_part(part, Caller(client, CallLog(d, getattr(client, "name", "llm"))), d)
                    codes[d.name] = r["code"]
                    return E.load(d / "model.step") if (d / "model.step").exists() and r["code"] != "MODEL_FAIL" else None
            rep = AR.assemble(self.dxf_dir, out, models=self.work(), model_fn=model_fn,
                              log=lambda m: j.__setitem__("note", str(m).strip()[:200]))
            n = AR.numbers(rep)
            glb = out / "assembly.glb"
            tags = out / "tags.csv"
            if glb.exists() and not tags.exists():
                write_tag_template(load_scene(glb)["nodes"], tags)
            self.assy_sheets = {u["sheet"] for u in rep.get("units", []) if u.get("sheet")}
            items = []
            for u in rep.get("units", []):
                for it in u.get("items", []):
                    srcs = sorted({i.get("source", "") for i in it.get("instances", [])})
                    stem = it.get("drawing")
                    ms = None
                    if stem and "llm" in srcs:
                        c = codes.get(stem)
                        ms = {"MODEL_PASS": "pass", "MODEL_BEST": "best", "MODEL_FAIL": "fail"}.get(c)
                    elif stem and "models" in srcs:
                        ms = self._model_state(self.work() / safe_name(stem, "sheet"))
                    items.append({"model_state": ms, "drawing": stem, "no": it.get("no"), "name": it.get("name"), "dwg_no": it.get("dwg_no"),
                                  "qty": it.get("qty"), "placed": len(it.get("instances", [])), "sources": srcs,
                                  "reasons": it.get("reasons", []), "warnings": [w.get("code") for w in it.get("warnings", [])]})
            j.update(status="ok" if glb.exists() else "fail", numbers=n, items=items,
                     warnings=[w.get("code") for w in rep.get("warnings", [])] +
                     [w.get("code") for u in rep.get("units", []) for w in u.get("warnings", [])],
                     glb=str(glb) if glb.exists() else None, tags=str(tags) if tags.exists() else None,
                     note="조립 끝" if glb.exists() else "조립도(부품표와 풍선이 있는 도면)를 찾지 못했습니다")
            j["files"] = [{"name": nm, "label": lb, "kb": round((out / nm).stat().st_size / 1024, 1)}
                          for nm, lb in ASSEMBLY_FILES.items() if (out / nm).exists()]
            if glb.exists():
                from urllib.parse import quote
                j["twin_url"] = f"/twin?path={quote(str(glb))}&tags={quote(str(tags))}"
        except Exception as e:   # noqa: BLE001 - 화면에 이유를 보인다
            j.update(status="fail", note=f"조립 중 오류: {type(e).__name__}: {e}"[:300])
        j["sec"] = round(time.time() - j["t0"], 2)
        out.mkdir(parents=True, exist_ok=True)
        (out / "ui_assembly.json").write_text(json.dumps({k: v for k, v in j.items() if k != "t0"}, ensure_ascii=False,
                                                         indent=1), encoding="utf-8")

    def _read(self, stem: str, d: Path, has_model: bool = True) -> dict:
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
        ws = [c.get("code", "") for p in res["parts"] for c in p["summary"]["consistency"]]
        meth = ",".join(sorted({METHOD_TEXT.get(s["method"], s["method"]) for s in res["s1"]["sheets"]}))
        wtxt = ""
        if ws:
            cnt: Dict[str, int] = {}
            for w in ws:
                t = WARN_READ_TEXT.get(w, "도면 읽기에서 확인할 점")
                cnt[t] = cnt.get(t, 0) + 1
            wtxt = " · 확인할 점: " + ", ".join(f"{k}{'' if v == 1 else f' {v}곳'}" for k, v in cnt.items()) + \
                (" → 부품 배치는 왼쪽 [조립 실행]에서 확인하세요" if is_assembly(res)
                 else " → [겹쳐 보기]로 모델이 도면과 맞는지 확인하세요" if has_model
                 else " → [코드 고치기]로 모델을 만든 뒤 [겹쳐 보기]로 도면과 맞는지 확인하세요")
        return {"note": f"도곽 {len(res['s1']['sheets'])} · 부품 {len(res['parts'])} · 뷰 {n_v} · 투영 {meth}{wtxt}",
                "status": "warn" if ws else "ok"}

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
        ensure_glb(d)
        return {"note": f"부품 {len(shapes)}개 → model.step"}

    def job(self, stem: str) -> dict:
        j = self.jobs.get(stem)
        if j is None:
            p = self.stem_dir(stem) / "run.json"
            out = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"stem": stem, "status": "none",
                                                                                "stages": []}
            out["llm"] = self.llm_usage(stem)
            return out
        out = {k: v for k, v in j.items() if k != "stages"}
        out["stages"] = [{k: v for k, v in s.items() if k != "t0"}
                         | {"sec": s["sec"] if s["sec"] is not None else round(time.time() - s["t0"], 2)}
                         for s in list(j["stages"])]
        out["llm"] = self.llm_usage(stem)
        return out

    def llm_usage(self, stem: str) -> dict:
        """부품마다 LLM 호출 수·입력/출력 토큰과 합계(calls.jsonl을 매번 읽음, 실행 중에도 갱신).
        tokens: measured(API usage) | estimated(API가 토큰 수를 주지 않아 글자 수로 추정) | mixed."""
        from ..llm.calls import summarize_calls
        d = self.stem_dir(stem)
        parts, rows_all = {}, []
        for f in sorted((d / "parts").glob("*/calls.jsonl")):
            rows = []
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    rows.append(json.loads(ln))
                except ValueError:   # 쓰는 중인 마지막 줄
                    continue
            if rows:
                t = summarize_calls(rows)["total"]
                parts[f.parent.name] = {k: t[k] for k in ("calls", "in_tokens", "out_tokens", "tokens")}
                rows_all += rows
        tot = summarize_calls(rows_all)["total"] if rows_all else {"calls": 0, "in_tokens": 0, "out_tokens": 0,
                                                                   "tokens": "none"}
        return {"parts": parts, "total": {k: tot[k] for k in ("calls", "in_tokens", "out_tokens", "tokens")}}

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
    def overlay(stem: str, part: str, view: str = "front", legend: int = 1):
        return Response(S.overlay(stem, part, view, legend=bool(legend)), media_type="image/svg+xml")

    @app.get("/api/overlay.json")
    def overlay_counts(stem: str, part: str, view: str = "front"):
        """겹쳐 보기 그림 제목의 빨강(도면에만)·주황(모델에만) 선 수(화면 글자로 보이기 위함)."""
        import re as _re
        m = _re.search(r"빨강\(도면에만\) (\d+) · 주황\(모델에만\) (\d+)", S.overlay(stem, part, view))
        return {"view": view, "missing": int(m.group(1)) if m else None, "extra": int(m.group(2)) if m else None}

    @app.get("/api/code")
    def code(stem: str, part: str):
        return {"part": part, "code": S.code(stem, part)}

    @app.post("/api/code")
    def rerun(req: CodeReq):
        return S.rerun(req.stem, req.part, req.code)

    @app.get("/api/files")
    def files(stem: str):
        return S.files(stem)

    @app.post("/api/assembly")
    def assembly_run():
        return S.assembly_run()

    @app.get("/api/assembly/state")
    def assembly_state():
        return S.assembly_state()

    @app.get("/api/assembly/file")
    def assembly_file(name: str):
        if name not in ASSEMBLY_FILES:
            raise HTTPException(400, "내려받을 수 없는 파일 이름")
        p = S.assembly_dir() / name
        if not p.exists():
            raise HTTPException(404, "아직 조립 결과가 없음")
        return FileResponse(p, filename=name)

    # ---- 장면 편집기(계획서 11 P2) ---------------------------------------------------------------------
    @app.get("/editor")
    def editor_page():
        return FileResponse(STATIC / "editor.html")

    @app.get("/api/scene/list")
    def scene_list():
        has_assy = S.src is not None and (S.assembly_dir() / "assembly.json").exists()
        return {"scenes": SCN.listing(S.root), "assembly": has_assy}

    @app.get("/api/scene/load")
    def scene_load(name: str):
        return SCN.load(S.root, name)

    @app.post("/api/scene/save")
    def scene_save(req: SceneSaveReq):
        return SCN.save(S.root, req.name, req.scene)

    @app.post("/api/scene/underlay")
    async def scene_underlay_up(request: Request, file: str):
        return SCN.upload_underlay(S.root, file, await request.body())

    @app.get("/api/scene/underlay")
    def scene_underlay(path: str, name: str = ""):
        return FileResponse(SCN.underlay_path(S.root, name, path))

    @app.post("/api/scene/draft-input")
    async def scene_draft_input(request: Request, file: str):
        return SCN.upload_draft_input(S.root, file, await request.body())

    @app.post("/api/scene/draft")
    def scene_draft(req: DraftReq):
        if req.kind not in ("image", "ppt", "text"):
            raise UiError(f"초안 입력 종류: {req.kind}")
        return SCN.draft(S.root, S.llm_client(), req.kind, req.path, req.dims, req.text, req.name)

    @app.get("/api/scene/models")
    def scene_models():
        return {"files": SCN.step_files(S.root)}

    @app.post("/api/scene/insert-ref")
    def scene_insert_ref(req: RefReq):
        return SCN.insert_ref(S.root, [default_drawings_root(cfg)], req.scene, req.node, req.path)

    @app.get("/api/scene/file")
    def scene_file(name: str, file: str):
        p = SCN.file_path(S.root, name, file)
        return FileResponse(p, filename=f"{p.parent.name}_{file}")

    @app.post("/api/scene/from-assembly")
    def scene_from_assembly():
        if S.src is None:
            raise UiError("열린 설비 폴더가 없음")
        name = safe_name(S.src.name, "equipment")
        return {"name": name, "scene": SCN.from_assembly(S.assembly_dir(), S.work(), name)}

    @app.get("/twin")
    def twin_page():
        return FileResponse(STATIC / "twin.html")

    @app.post("/api/twin/open")
    def twin_open(req: TwinReq):
        return S.twin_open(req.path, req.tags, req.signals)

    @app.get("/api/twin/summary")
    def twin_summary():
        if S.twin is None:
            return {"opened": False}
        return S.twin_summary() | {"opened": True}

    @app.get("/api/twin/scene")
    def twin_scene():
        return S._tw().scene["payload"]

    @app.get("/api/twin/state")
    def twin_state(t: Optional[float] = None):
        return S._tw().state(t if t is not None else time.time() - S.twin_t0)

    @app.get("/api/twin/info")
    def twin_info(id: str):
        return S._tw().info(id) | {"model_state": getattr(S, "twin_quality", {}).get(id)}

    @app.get("/api/file")
    def file(stem: str, name: str):
        if name not in DOWNLOADABLE:
            raise HTTPException(404, "받을 수 없는 파일")
        d = S.stem_dir(stem)
        p = d / name
        if name == "model.glb":
            ensure_glb(d)
        if not p.exists():
            raise HTTPException(404, f"아직 없음: {name}")
        return FileResponse(p, filename=f"{safe_name(stem)}_{name}")

    app.state.library = Library(cfg)
    add_routes(app, app.state.library, STATIC / "app" / "index.html", max_mb)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def serve(cfg: dict, host: str, port: int, start: Optional[Path] = None, open_browser: bool = True) -> None:
    import webbrowser

    import uvicorn
    app = create_app(cfg, start)
    base = f"http://{host}:{port}"
    url = base if start is not None else base + "/app"      # 도면 폴더를 주면 예전 작업대를 연다
    print(f"설비 3D: {base}/app   예전 작업대: {base}  (끝내려면 Ctrl+C)")
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
