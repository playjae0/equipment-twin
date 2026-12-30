"""새 화면(/app)의 보관함과 만들기 작업. 폴더 구조는 명세 v2 9.2, API는 9.3.

library/files/<자료 ID>/  file.json, orig.*, view.png
library/units/<설비 ID>/  unit.json, plan.json, parts.json, unit.step, unit.glb, thumb.png, code/unit.py, calls.jsonl,
                          versions/<번호>/, runs/<시각>/(지시문과 답)
library/trash/, library/records/

부품 보관함과 레이아웃은 아직 저장하지 않는다(화면의 예시만).
"""
from __future__ import annotations

import copy as _copy
import hashlib
import io
import json
import math
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..config import ROOT
from ..llm import LLMError, make_client
from ..llm.calls import est_image_tokens, est_text_tokens, image_size, summarize_calls, usage_tokens
from ..make import dims, facts, fix, loop, knowledge
from ..make.plan import problems
from ..make.prompt import materials
from .files import UiError, safe_name
from .shelf import Shelf, folder

IMAGE = (".png", ".jpg", ".jpeg")
DRAWING = (".dxf", ".dwg")
LATER = {".pdf": "PDF", ".pptx": "PPTX", ".step": "STEP", ".stp": "STEP"}
SIZES = ("real", "real_y", "real_z")                 # 사람이 정한 전체 가로, 폭, 높이(mm). 0이면 모름
EDITABLE = ("references", "name", "dir", "step", "files", *SIZES, "st", "k", "mo", "msgs")
DURING_JOB = ("references", "st", "k", "files", *SIZES)          # 만드는 중에는 화면이 바꾸지 못한다
OUTPUTS = ("unit.step", "unit.glb", "parts.json", "checks.txt", "plan_match.json", "unit.py")
KEPT = ("unit.step", "unit.glb", "parts.json", "plan_match.json", "plan.json", "code/unit.py", "thumb.png")


class Stopped(Exception):
    """사용자가 멈춤을 눌렀다. 모델을 부르기 직전에만 멈춘다."""


class Watched:
    """모델을 부르기 전에 멈춤과 호출 상한을 확인한다."""

    def __init__(self, client, job: dict, most: int):
        self.client, self.job, self.most, self.name = client, job, most, getattr(client, "name", "")

    def complete(self, req):
        if self.job["stop"]:
            raise Stopped
        if self.job["calls"] >= self.most:
            raise LLMError(f"한 번에 부를 수 있는 모델 호출 {self.most}번을 다 씀")
        self.job["calls"] += 1
        r = self.client.complete(req)
        got = usage_tokens(r.usage)
        est = (est_text_tokens(req.text_chars()) + sum(est_image_tokens(*image_size(i)) for m in req.messages for i in m.images),
               est_text_tokens(len(r.text)))
        for k in (0, 1):                        # 지금 하는 일에 쓴 입력, 출력 토큰
            self.job["log"][-1][2 + k] += est[k] if got[k] is None else got[k]
        return r


def _say(job: dict, text: str) -> None:
    """지금 하는 일을 적는다. 지나온 일은 걸린 시간과 함께 화면에 보인다."""
    if not job["stop"]:
        job["text"] = text
        job["log"].append([text, time.time(), 0, 0])


def _now() -> str:
    return time.strftime("%m-%d %H:%M")


def _read(p: Path, default=None):
    for k in range(20):
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
        except PermissionError:         # Windows: 다른 요청이 _write로 이름을 바꾸는 중
            if k == 19:
                raise
            time.sleep(0.02)


def _write(p: Path, obj) -> None:
    """임시 파일에 쓴 뒤 이름을 바꾼다. 도중에 꺼져도 앞의 내용이 남는다."""
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(f"{p.name}.{secrets.token_hex(3)}.tmp")
    t.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    for k in range(20):
        try:
            t.replace(p)
            return
        except PermissionError:         # Windows: 다른 요청이 읽는 중
            if k == 19:
                raise
            time.sleep(0.02)


def _hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


class Library:
    def __init__(self, cfg: dict, client_factory: Optional[Callable] = None):
        r = (cfg.get("ui") or {}).get("library_dir") or ""
        self.cfg, self.root = cfg, Path(r) if r else ROOT / "library"
        self.client_factory = client_factory
        self.lock = threading.RLock()
        self.shelf = Shelf(self.root, _write)
        self.jobs: Dict[str, dict] = {}

    # ---- 공통 ------------------------------------------------------------------------------------------
    def _dir(self, kind: str, i: str, where: str = "") -> Path:
        if not re.fullmatch(kind[0] + r"-[0-9a-f]{8}", i or ""):
            raise HTTPException(404, "없는 항목")
        p = self.root / (where or kind) / i
        if not p.is_dir():
            raise HTTPException(404, "없는 항목")
        return p

    def _new(self, kind: str) -> Path:
        p = self.root / kind / f"{kind[0]}-{secrets.token_hex(4)}"
        p.mkdir(parents=True)
        return p

    def everything(self) -> dict:
        def ids(kind):
            d = self.root / kind
            return [p for p in d.iterdir() if p.is_dir()] if d.is_dir() else []
        files = [f for p in ids("files") if (f := _read(p / "file.json"))]
        units = [self.unit(p.name) for p in ids("units") if (p / "unit.json").exists()]
        return {"files": sorted(files, key=lambda f: f["at"], reverse=True),
                "units": sorted(units, key=lambda u: u["at"], reverse=True)}

    # ---- 자료 ------------------------------------------------------------------------------------------
    def add_file(self, name: str, body: bytes) -> dict:
        n = safe_name(name, "file")
        ext = Path(n).suffix.lower()
        if ext in LATER:
            raise UiError(f"{n}: {LATER[ext]} 읽기는 아직 준비 중입니다. 그림(PNG, JPG)이나 DXF로 넣어 주세요")
        if ext not in IMAGE + DRAWING:
            raise UiError(f"{n}: PNG, JPG, DXF, DWG만 받습니다")
        if not body:
            raise UiError(f"{n}: 빈 파일입니다")
        d = self._new("files")
        try:
            src = d / f"orig{ext}"
            src.write_bytes(body)
            info = self._image(src, d) if ext in IMAGE else self._drawing(src, d)
        except Exception as e:  # noqa: BLE001 - 어떤 이유로든 못 읽는 파일은 받지 않는다
            shutil.rmtree(d, ignore_errors=True)
            if isinstance(e, UiError):
                raise
            raise UiError(f"{n}: 읽지 못했습니다. 파일이 깨졌거나 다른 형식일 수 있습니다") from e
        row = {"id": d.name, "n": n, "kb": max(1, round(len(body) / 1024)), "d": time.strftime("%m-%d"), "at": time.time(),
               "note": "", "mk": None} | info
        _write(d / "file.json", row)
        return row

    @staticmethod
    def _view(im, d: Path) -> dict:
        w, h = im.size
        im = im.convert("RGB")
        im.thumbnail((1600, 1600))
        im.save(d / "view.png")
        return {"w": w, "h": h}

    def _image(self, src: Path, d: Path) -> dict:
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            size = self._view(ImageOps.exif_transpose(im), d)
        return size | {"kind": "photo", "use": src.name, "read": f"그림으로 읽음 ({size['w']} × {size['h']})"}

    def _drawing(self, src: Path, d: Path) -> dict:
        from PIL import Image

        from ..io import sheet as SH
        from ..io.dwg import prepare_drawings
        use = src
        if src.suffix.lower() == ".dwg":
            got, _ = prepare_drawings(d, d / "dxf", self.cfg.get("dwg") or {})
            use = next(iter(Path(got).glob("*.dxf")), None)
            if use is None:
                raise UiError("DWG를 DXF로 바꾸지 못했습니다. CAD에서 DXF로 저장해 넣어 주세요")
        png, _ = SH.render_png(SH.load(use), 1600)
        with Image.open(io.BytesIO(png)) as im:
            size = self._view(im, d)
        import ezdxf
        msp = ezdxf.readfile(use).modelspace()
        return size | {"kind": "sheet", "use": str(use.relative_to(d)).replace("\\", "/"),
                       "read": f"선 {len(msp.query('LINE ARC CIRCLE LWPOLYLINE'))}개, 치수 {len(msp.query('DIMENSION'))}개"}

    def edit_file(self, i: str, new: dict) -> dict:
        with self.lock:
            p = self._dir("files", i) / "file.json"
            row = _read(p)
            if str(new.get("n") or "").strip():
                ext = Path(row["n"]).suffix
                n = safe_name(new["n"], row["n"])
                row["n"] = n if Path(n).suffix.lower() == ext.lower() else n + ext
            if "dir" in new:
                row["dir"] = folder(new["dir"])
            row |= {k: new[k] for k in ("note", "mk") if k in new}
            _write(p, row)
            return row

    def _units_with(self, fid: str) -> List[Path]:
        d = self.root / "units"
        return [p for p in d.glob("*/unit.json") if fid in _read(p)["files"]] if d.is_dir() else []

    def drop(self, kind: str, i: str) -> dict:
        """휴지통으로 옮긴다."""
        with self.lock:
            src = self._dir(kind, i)
            if self.shelf.linked(i):
                raise UiError("지식 저장소에서 참고 연결을 먼저 해제해 주세요.")
            if kind == "units" and self._busy(i):
                raise UiError("만드는 중인 설비입니다. 멈춘 뒤에 지워 주세요")
            if kind == "files":
                if any(self._busy(p.parent.name) for p in self._units_with(i)):
                    raise UiError("만드는 데 쓰고 있는 자료입니다. 끝난 뒤에 지워 주세요")
                for p in self._units_with(i):
                    u = _read(p)
                    u["files"].remove(i)
                    _write(p, u)
            (self.root / "trash").mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(self.root / "trash" / i))
            return {"id": i}

    def undrop(self, i: str) -> dict:
        with self.lock:
            kind = {"u": "units", "f": "files"}.get((i or " ")[0], "units")
            src = self._dir(kind, i, "trash")
            (self.root / kind).mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(self.root / kind / i))
            return self.unit(i) if kind == "units" else _read(self.root / kind / i / "file.json")

    # ---- 설비 ------------------------------------------------------------------------------------------
    def new_unit(self, name: str, folder: str, files: List[str], real: float = 0) -> dict:
        for f in files:
            self._dir("files", f)
        d = self._new("units")
        _write(d / "unit.json", {"id": d.name, "name": str(name).strip()[:80] or "새 설비", "dir": str(folder)[:160],
                                 "files": files, "step": 1, "d": _now(), "at": time.time(), "real": real, "rev": 0,
                                 "vers": [], "st": None, "k": 1, "mo": {}, "msgs": []})
        return self.unit(d.name)

    def _source(self, u: dict) -> list:
        """만드는 데 쓰는 자료의 상태. 바뀌면 목록과 3D가 옛것이 된다."""
        rows = [_read(self.root / "files" / i / "file.json") for i in u["files"]]
        return [[f["id"], f.get("note") or "", f.get("mk")] for f in rows if f] + [u.get("real") or 0] + (
            [[u.get("real_y") or 0, u.get("real_z") or 0]] if u.get("real_y") or u.get("real_z") else [])

    def _want(self, d: Path, u: dict) -> list:
        """만들 때 맞출 [가로, 폭, 높이]. 사람이 정하지 않은 값은 지금 3D의 비율로 채운다. 3D가 없거나 도면이 있으면 채우지 않는다."""
        have = [v if type(v) in (int, float) and 10 <= v <= 1e6 else 0 for v in (u.get(k) for k in SIZES)]
        made = _read(d / "parts.json")
        if not made or any((_read(self.root / "files" / i / "file.json") or {}).get("kind") == "sheet" for i in u["files"]):
            return have
        now = [b - a for a, b in zip(*made["bbox"])]
        known = [h / n for h, n in zip(have, now) if h and n > 0]
        k = math.prod(known) ** (1 / len(known)) if known else 1
        return [h or round(n * k) for h, n in zip(have, now)]

    def unit(self, i: str) -> dict:
        """화면에 주는 한 건: unit.json + 부품 목록 + 만든 부품."""
        with self.lock:
            d = self._dir("units", i)
            u, plan, made = _read(d / "unit.json"), _read(d / "plan.json"), _read(d / "parts.json")
            sig = _hash(self._source(u))
            mats = materials()
            out = {k: v for k, v in u.items() if k not in ("plan_sig", "made_sig", "made_plan")}
            pending = _read(d / "question.json", {})
            out["question"] = pending if pending.get("rev") == u["rev"] else None
            calls = [json.loads(r) for r in (d / "calls.jsonl").read_text(encoding="utf-8").splitlines()] if (d / "calls.jsonl").exists() else []
            t = summarize_calls(calls)["total"]
            out |= {"tok": [t["in_tokens"], t["out_tokens"], t["calls"]], "plan": plan, "old_plan": bool(plan) and u.get("plan_sig") != sig, "busy": self._busy(i),
                    "stale": bool(made) and (u.get("made_sig") != sig or u.get("made_plan") != _hash(plan)), "parts": None, "want": self._want(d, u)}
            if made:
                keep = ("id", "no", "name", "basis", "why", "nodes", "boxes", "cyl")
                out["parts"] = [{k: p.get(k) for k in keep} | {"color": mats[p["mat"]]["color"],
                                                               "op": mats[p["mat"]].get("alpha", 1)} for p in made["parts"]]
                out["bbox"] = made["bbox"]
                out["dims"] = dims.find((d / "code" / "unit.py").read_text(encoding="utf-8"))
                fn = {p["id"]: p.get("fn") for p in made["parts"]}
                for r in out["dims"]:               # 숫자마다 바뀌는 부품
                    r["parts"] = [i for i, f in fn.items() if f in r["fns"]]
                found = _read(d / "plan_match.json", {"rows": []})
                out["miss"] = [r["name"] or r["id"] for r in found["rows"] if r["state"] == "missing"]
                mine = {p["id"] for p in (plan or {}).get("parts") or [] if p.get("me")}
                out["lost"] = [r["name"] or r["id"] for r in found["rows"] if r["state"] == "missing" and r["id"] in mine]     # 사용자가 정한 항목
                more = set(found.get("extra") or [])
                out["added"] = list(dict.fromkeys(p["name"] for p in made["parts"] if p["id"] in more))
                out["off"] = [{"name": r["name"], "want": r["want"], "got": r["got"]} for r in found["rows"]
                              if r["state"] == "qty"]
            return out

    def edit_unit(self, i: str, new: dict) -> dict:
        with self.lock:
            p = self._dir("units", i) / "unit.json"
            u, busy = _read(p), self._busy(i)
            if "references" in new:
                from .context import validate
                if busy:
                    raise UiError("생성 중에는 참고 설정을 변경할 수 없습니다")
                new["references"] = validate(new["references"])
            before, was = _hash(self._source(u)), [u.get(k) or 0 for k in SIZES]
            for k in EDITABLE:
                if k in new and not (busy and k in DURING_JOB):
                    if k in ("name", "files", "dir") and new[k] != u.get(k):
                        u["d"], u["at"] = _now(), time.time()
                    u[k] = new[k]
            u["files"] = [f for f in u["files"] if re.fullmatch(r"f-[0-9a-f]{8}", str(f)) and (self.root / "files" / f).is_dir()]
            if u.get("plan_sig") == before and [u.get(k) or 0 for k in SIZES] != was:    # 크기는 부품 목록을 바꾸지 않는다. 다시 받지 않는다
                same = u | {k: v for k, v in zip(SIZES, was)}
                if _hash(self._source(same)) == before:
                    u["plan_sig"] = _hash(self._source(u))
            if new.get("ver") and not busy:
                self._version(u, str(new["ver"])[:200])
            _write(p, u)
            return self.unit(i)

    @staticmethod
    def _version(u: dict, text: str, made: Optional[int] = None) -> int:
        """made: 이 판의 형상이 든 versions 폴더 번호."""
        n = (u["vers"][0]["n"] if u["vers"] else 0) + 1
        if made is None:
            made = u["vers"][0]["b"] if u["vers"] else n
        u["d"], u["at"] = _now(), time.time()
        u["vers"].insert(0, {"n": n, "d": u["d"], "t": text, "b": made, "st": u.get("st"), "k": u.get("k") or 1})
        return n

    def set_plan(self, i: str, plan: dict) -> dict:
        with self.lock:
            d = self._dir("units", i)
            if self._busy(i):
                raise UiError("만드는 중에는 부품 목록을 고칠 수 없습니다")
            if not _read(d / "plan.json") or not isinstance(plan.get("parts"), list) or not plan["parts"]:
                raise UiError("부품 목록이 비어 있습니다")
            _write(d / "plan.json", plan)
            return self.unit(i)

    def copy_unit(self, i: str, name: str) -> dict:
        with self.lock:
            src = self._dir("units", i)
            if self._busy(i):
                raise UiError("만드는 중인 설비입니다. 끝난 뒤에 사본을 만들어 주세요")
            d = self._new("units")
            shutil.copytree(src, d, dirs_exist_ok=True, ignore=shutil.ignore_patterns("runs"))
            u = _read(d / "unit.json") | {"id": d.name, "name": str(name)[:80] or "사본", "d": _now(), "at": time.time()}
            _write(d / "unit.json", u)
            return self.unit(d.name)

    def back(self, i: str, n: int) -> dict:
        """n판으로 되돌린다. 되돌린 것도 새 판이다."""
        with self.lock:
            d = self._dir("units", i)
            if self._busy(i):
                raise UiError("만드는 중입니다. 끝난 뒤에 되돌려 주세요")
            u = _read(d / "unit.json")
            v = next((x for x in u["vers"] if x["n"] == n), None)
            if v is None or not (d / "versions" / str(v["b"])).is_dir():
                raise UiError("되돌릴 판이 없습니다")
            if v["b"] != u["vers"][0]["b"]:
                self._put(d / "versions" / str(v["b"]), d)
                u["rev"] += 1
                u["made_plan"] = _hash(_read(d / "plan.json"))
            u["st"], u["k"] = v["st"], v["k"]
            self._version(u, f"{n}판으로 되돌림", v["b"])
            _write(d / "unit.json", u)
            return self.unit(i)

    @staticmethod
    def _put(src: Path, dst: Path) -> None:
        for n in KEPT:
            if (src / n).exists():
                (dst / n).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src / n, dst / n)

    def record(self, i: str) -> dict:
        """코드와 토큰 기록."""
        d = self._dir("units", i)
        p, c = d / "calls.jsonl", d / "code" / "unit.py"
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        return {"code": c.read_text(encoding="utf-8") if c.exists() else "", "total": summarize_calls(rows)["total"],
                "calls": [{"stage": r["stage"], "in": r["prompt_tokens"] or r["est_in_tokens"],
                           "out": r["completion_tokens"] or r["est_out_tokens"] or 0, "ok": r["ok"]} for r in rows]}

    # ---- 만들기 ----------------------------------------------------------------------------------------
    def _busy(self, i: str) -> bool:
        return bool(self.jobs.get(i, {}).get("busy"))

    def state(self, i: str) -> dict:
        d = self._dir("units", i)
        j = self.jobs.get(i)
        if not j:
            return {"busy": False, "text": "", "error": "", "seconds": 0, "calls": 0, "rev": _read(d / "unit.json")["rev"]}
        log, end = list(j["log"]), time.time() if j["busy"] else j["end"]
        ends = [x[1] for x in log[1:]] + [end]
        return {k: j[k] for k in ("busy", "text", "error", "note", "calls", "kind")} | {
            "log": [[x[0], round(e - x[1]), x[2], x[3]] for x, e in zip(log, ends)],
            "tok": [sum(x[2] for x in log), sum(x[3] for x in log)], "ids": j["ids"], "did": j["did"], "hold": j["hold"], "references": j.get("references", []), "know": j["know"], "learn": j["learn"], "candidate": j.get("candidate"),
            "seconds": round((time.time() if j["busy"] else j["end"]) - j["start"]), "rev": _read(d / "unit.json")["rev"]}

    def working(self) -> dict:
        """지금 만드는 설비와 그 진행. 목록 화면이 되풀이해서 묻는다."""
        return {i: self.state(i) for i in list(self.jobs) if self._busy(i)}

    def stop(self, i: str) -> dict:
        j = self.jobs.get(i)
        if j and j["busy"]:
            j["stop"], j["text"] = True, "멈추는 중입니다. 지금 하던 일까지만 합니다"
        return self.state(i)

    def _client(self):
        if self.client_factory is not None:
            return self.client_factory()
        cfg = _copy.deepcopy(self.cfg)
        for k in ("openai", "rawhttp"):         # 설비 코드는 길어서 답이 오래 걸린다
            c = cfg.setdefault("llm", {}).setdefault(k, {})
            c["timeout_s"] = max(900, c.get("timeout_s") or 0)
        try:
            return make_client(cfg)
        except LLMError as e:
            raise UiError(f"사내 모델에 연결할 수 없습니다: {e}") from e

    def start(self, i: str, kind: str, text: str = "", ids: Optional[List[str]] = None, pts: Optional[list] = None,
              marks: Optional[list] = None, values: Optional[dict] = None, photos=None, max_calls: Optional[int] = None) -> dict:
        """kind: plan(부품 목록만) | build(목록이 있으면 3D까지, 없으면 목록에서 멈춤) | look(지금 3D를 사진과 한 번 비교해 고침) | fix(말 한마디. 물음이면 답하고, 고치라는 말이면 그 부품만 고침)."""
        if max_calls is not None and (type(max_calls) is not int or max_calls < 1):
            raise UiError("호출 상한은 1 이상의 정수로 지정하세요")
        with self.lock:
            d = self._dir("units", i)
            if self._busy(i):
                return self.state(i)
            if any(j["busy"] for j in self.jobs.values()):
                raise UiError("다른 설비를 만드는 중입니다. 끝난 뒤에 다시 눌러 주세요")
            if kind not in ("dims", "name", "fix") and not _read(d / "unit.json")["files"]:
                raise UiError("먼저 자료를 넣어 주세요")
            pending = {}
            if kind == "fix":
                pending = self.unit(i).get("question") or {}
                if photos is None:
                    photos = pending.get("photos", [])
                if not isinstance(photos, list) or len(photos) > 3 or not all(isinstance(f, str) for f in photos):
                    raise UiError("대화 사진은 3장까지 넣을 수 있습니다")
                for f in photos:
                    if _read(self._dir("files", f) / "file.json")["kind"] != "photo":
                        raise UiError("대화에는 사진만 넣어 주세요")
                if pending:
                    ids = ids or pending["ids"]
                    pts = pts or pending.get("pts")
                    marks = marks or pending.get("marks")
                have = {p["id"] for p in _read(d / "parts.json", {"parts": []})["parts"]}
                if not have:
                    raise UiError("먼저 3D를 만들어 주세요")
                if not text.strip() or not set(ids or []) <= have:
                    raise UiError("고칠 내용을 써 주세요")
            if kind == "look" and not any((_read(self.root / "files" / f / "file.json") or {}).get("kind") == "photo" for f in _read(d / "unit.json")["files"]):
                raise UiError("비교할 사진이 없습니다")
            if kind in ("dims", "name", "look") and not (d / "code" / "unit.py").exists():
                raise UiError("먼저 3D를 만들어 주세요")
            client = None if kind == "dims" else self._client()     # 숫자만 바꾸는 일은 모델을 부르지 않는다
            if client is None and kind != "dims":
                raise UiError("사내 모델 설정이 없습니다. eqtwin.cmd로 켰는지 확인해 주세요")
            job = {"kind": kind, "busy": True, "stop": False, "text": "", "error": "", "note": "", "calls": 0,
                   "start": time.time(), "end": 0.0, "log": [], "ids": list(ids or []), "ask": text.strip()[:1000], "did": "", "hold": False, "pts": list(pts or [])[:9], "marks": list(marks or [])[:9], "values": dict(values or {}), "know": [], "learn": ""}
            job.update(photos=photos or [], pending=pending)
            _say(job, "자료를 읽는 중")
            self.jobs[i] = job
        most = int((self.cfg.get("make") or {}).get("max_calls", 10))
        if max_calls is not None:
            most = min(most, max_calls)
        job["thread"] = threading.Thread(target=self._work, args=(i, d, job, Watched(client, job, most)), daemon=True)
        job["thread"].start()
        return self.state(i)

    def _work(self, i: str, d: Path, job: dict, client) -> None:
        name = time.strftime("%m%d_%H%M%S")
        run = next(p for k in range(1, 100) if not (p := d / "runs" / (name if k == 1 else f"{name}_{k}")).exists())
        res: dict = {}
        try:
            self._make(i, d, job, client, run, res)
        except Stopped:
            job["note"] = "멈췄습니다"
        except LLMError as e:
            job["error"] = f"사내 모델이 답하지 않았습니다: {str(e)[:200]}"
        except UiError as e:
            job["error"] = str(e)
        except Exception as e:  # noqa: BLE001 - 화면에 이유를 보이고 서버는 계속 돈다
            job["error"] = f"만드는 중에 오류가 났습니다: {type(e).__name__} {str(e)[:200]}"
        finally:
            try:
                self._finish(i, d, job, run, res)
            except Exception as e:  # noqa: BLE001
                job["error"] = job["error"] or f"결과를 저장하지 못했습니다: {type(e).__name__}"
            job["end"], job["busy"] = time.time(), False

    def _make(self, i: str, d: Path, job: dict, client, run: Path, res: dict) -> None:
        u = _read(d / "unit.json")
        source = self._source(u)
        if job["kind"] in ("dims", "name"):
            return self._dims(d, job, client, run, res, _read(d / "plan.json", {"parts": []}), source)
        rows = [_read(self.root / "files" / f / "file.json") for f in u["files"]]
        want = self._want(d, u) if any(u.get(k) for k in SIZES) else [0, 0, 0]
        src = facts.load([self.root / "files" / f["id"] / f["use"] for f in rows], width_mm=want[0] or None, depth_mm=want[1] or None, height_mm=want[2] or None,
                         info=[{"name": f["n"], "note": f.get("note") or "", "marks": f.get("mk")} for f in rows])
        src.text += self._axes(u)
        if job["marks"]:
            src.text += "\n사용자가 3D에 표시한 것(번호 n, 부품, 좌표 mm): " + json.dumps(job["marks"], ensure_ascii=False)
        plan = _read(d / "plan.json")
        planning = plan is None or u.get("plan_sig") != _hash(source) or job["kind"] == "plan"
        src.text += self._know(d, job, u, rows, planning)
        if job["kind"] == "fix":
            return self._fix(d, job, client, run, res, src, plan, source)
        if job["kind"] == "look":
            return self._look(d, job, client, run, res, src, plan or {"parts": []}, source, u)
        if planning:
            _say(job, "부품 목록을 만드는 중")
            got = loop.plan_only(client, src, run, echo=None)
            plan = got["plan"]
            if not plan:
                raise UiError("부품 목록을 만들지 못했습니다. 다시 눌러 주세요")
            with self.lock:
                _write(d / "plan.json", plan)
                u = _read(d / "unit.json") | {"plan_sig": _hash(source)}
                if re.match("새 설비", u["name"]) and plan.get("machine"):
                    u["name"] = "새 설비 " + _now()
                _write(d / "unit.json", u)
            job["hold"] = job["kind"] == "build"        # 목록을 사람이 보고 나서 3D를 만든다
        res["plan"] = plan
        if job["kind"] == "plan" or job["hold"]:
            return
        if problems(plan)[:1] == ["parts 목록이 없음"]:
            raise UiError("부품 목록이 비어 있습니다")
        got = loop.run(client, src, run / "make", rounds=int((self.cfg.get("make") or {}).get("rounds", 0)), echo=None, plan=plan,
                       tell=lambda t: _say(job, t),
                       on_best=lambda best: self._publish(d, best, plan, source, res))
        res["runs"] = got["runs"]
        if not got["best"]:
            last = got["runs"][-1]["error"] if got["runs"] else "모델의 답에 코드가 없음"
            raise UiError(f"3D를 만들지 못했습니다. 코드를 {len(got['runs'])}번 실행했지만 모두 오류가 났습니다. 마지막 오류: {str(last)[:160]}")

    def _look(self, d: Path, job: dict, client, run: Path, res: dict, src, plan: dict, source: list, u: dict) -> None:
        """사진과 지금 3D를 한 번 비교해 고친다. 사람이 말로 고친 것은 되돌리지 않게 알려 준다."""
        said = [v["t"] for v in u["vers"] if v["t"].startswith(("말로 고침: ", "치수: "))][:20]
        if said:
            src.text += "\n사용자가 이미 고친 것(되돌리지 않는다): " + json.dumps(said[::-1], ensure_ascii=False)
        before = len(_read(d / "parts.json")["parts"])
        got = loop.look(client, src, d, run / "make", plan, tell=lambda t: _say(job, t))
        res["runs"] = got["runs"]
        if not got["best"]:
            raise UiError(f"고치지 못해 앞의 3D를 그대로 두었습니다. 마지막 문제: {str(got['error'])[:160]}")
        job["ids"] = got["changed"]
        job["did"] = (f"사진과 비교해 한 번 고쳤습니다. 바뀌거나 더한 부품 {len(got['changed'])}개, 전체 부품 {before}개 → {got['best']['stats']['items']}개. "
                      f"쓴 토큰은 입력 {sum(x[2] for x in job['log']):,}, 출력 {sum(x[3] for x in job['log']):,}입니다. 마음에 들지 않으면 되돌리기라고 말해 주세요.")
        self._publish(d, got["best"], plan, source, res, keep=True)

    def _dims(self, d: Path, job: dict, client, run: Path, res: dict, plan: dict, source: list) -> None:
        """숫자만 바꾸기(dims) 또는 숫자에 이름 붙이기(name)."""
        have = {r["name"]: r for r in dims.find((d / "code" / "unit.py").read_text(encoding="utf-8"))}
        if job["kind"] == "name":
            got = fix.name_dims(client, d, run / "make", plan, tell=lambda t: _say(job, t))
            job["ask"], job["did"] = "치수에 이름을 붙임", got["reply"]
        else:
            got = fix.resize(d, run / "make", plan, job["values"], tell=lambda t: _say(job, t))
            job["ask"] = ", ".join(f"{have[k]['label']} {have[k]['value']:g} → {v:g}" for k, v in job["values"].items() if k in have)
            job["did"] = f"{job['ask']}\n부품 {len(got['changed'])}개가 함께 바뀌었습니다. 모델은 부르지 않았습니다."
        res["runs"], res["ask"] = got["runs"], {"kind": job["kind"], "values": job["values"]}
        if not got["best"]:
            job["did"] = ""
            raise UiError(f"{got['error'][:260]} 앞의 3D를 그대로 두었습니다.")
        job["ids"] = got["changed"]
        self._publish(d, got["best"], plan, source, res, keep=True)

    def _know(self, d: Path, job: dict, u: dict, rows: list, planning=False) -> str:
        """지금 일과 관련된 설비 지식만 고른다. 말로 고칠 때는 말과 고른 부품만 본다."""
        plan = {} if planning else _read(d / "plan.json") or {}
        about = [u["name"]]
        if job["kind"] == "fix":
            about = [job["ask"]] + [p["name"] for p in _read(d / "parts.json", {"parts": []})["parts"] if p["id"] in job["ids"]]
        else:
            about += [f"{Path(f['n']).stem} {f.get('note') or ''}" for f in rows]
            if plan:
                about += [str(plan.get("machine") or "")] + [str(p.get("name")) for p in plan.get("parts") or []]
        with self.lock:
            if job["kind"] in ("plan", "build", "look"):
                from .context import select
                return select(self.shelf, self.root, _read, u.get("references"), plan, " ".join(about), job)
            chosen = self.shelf.select(" ".join(about), fill=False)
        job["know"] = [r["t"] for r in chosen]
        return knowledge.text([r["t"] + (" (적용 조건: " + r["condition"] + ")" if r["condition"] else "")
                               for r in chosen])

    @staticmethod
    def _axes(u: dict) -> str:
        """사람이 화면에서 정한 움직임과 축. 모델은 이것을 그대로 따른다."""
        rows = []
        for i, m in (u.get("mo") or {}).items():
            if isinstance(m, dict) and m.get("me"):
                row = {"part": i.split(":", 1)[-1], "type": {"rot": "회전", "lin": "직선"}.get(m.get("k"), "고정")}
                if m.get("k"):
                    row |= {"axis": str(m.get("ax") or "x").upper()} | {k: m[k] for k in ("dir", "at") if m.get(k)}
                rows.append(json.dumps(row, ensure_ascii=False))
        return "\n사용자가 정한 움직임(at은 축이 지나는 점의 좌표 mm. 그대로 따른다):\n" + "\n".join(rows) if rows else ""

    def _fix(self, d: Path, job: dict, client, run: Path, res: dict, src, plan: dict, source: list) -> None:
        rows = [_read(self.root / "files" / f / "file.json") for f in _read(d / "unit.json")["files"]]
        for f in rows:                          # 말하면서 그림에 짚은 곳
            at = [{"k": "pt", "a": [float(x), float(y)]} for i, x, y in job["pts"] if i == f["id"]]
            pic = self.root / "files" / f["id"] / "view.png"
            if at and pic.exists():
                marks = facts.mark_list(f["n"], {"s": at})
                src.images.append(facts.draw_marks(facts._png(pic, 2000), marks))
                src.text += f"\n사용자가 말하면서 {f['n']}에 짚은 곳(첨부 {len(src.images)}번의 번호): {json.dumps(marks['marks'], ensure_ascii=False)}"
        said = [m for m in _read(d / "unit.json").get("msgs") or [] if m.get("t")][-9:]
        said = said[:-1] if said and said[-1].get("t") == job["ask"] else said[-8:]
        for f in job["photos"]:
            src.images.append(facts._png(self._dir("files", f) / "view.png", 1600))
            src.text += f"\n첨부 {len(src.images)}번은 이번 대화에서 추가한 참고 사진이다."
        pending = job["pending"]
        if pending:
            src.text += "\n답변을 기다리던 요청과 질문 " + pending["context"]
        got = fix.run(client, src, d, run / "make", plan or {"parts": []}, job["ids"], job["ask"], tell=lambda t: _say(job, t),
                      said=said, on_target=lambda ids: job.update(ids=ids))
        if got.get("question"):
            context = (pending.get("context", "") + "\n사용자 " + job["ask"] + "\n질문 " + got["reply"]).strip()
            _write(d / "question.json", got["question"] | {
                "rev": _read(d / "unit.json")["rev"], "context": context[:1200] + context[1200:][-2000:],
                "reply": got["reply"], "ids": got["targets"] or job["ids"], "photos": job["photos"],
                "pts": job["pts"], "marks": job["marks"]})
        elif got.get("best") or (got.get("reply") and not got["runs"]):
            _write(d / "question.json", {})
        if got["reply"] and not got["runs"]:
            job["did"] = got["reply"]
            self._suggest(d, job, got)
            return
        res["runs"], res["ask"] = got["runs"], {"text": job["ask"], "ids": job["ids"], "fns": got["fns"]}
        if not got["best"]:
            raise UiError(f"고치지 못해 앞의 3D를 그대로 두었습니다. {len(got['runs'])}번 해 보았습니다. 마지막 문제: {str(got['error'])[:160]}")
        made = json.loads((Path(got["best"]["folder"]) / "parts.json").read_text(encoding="utf-8"))["parts"]
        same = len(made) - len(got["changed"])
        names = {p["id"]: p["name"] for p in made}
        who = list(dict.fromkeys(names[i] for i in (job["ids"] or got["changed"]) if i in names))
        job["did"] = (f"{got['reply']}\n바꾼 부품: {', '.join(who)}. "
                      f"다른 부품 {same}개는 그대로입니다. 마음에 들지 않으면 되돌리기라고 말해 주세요.")
        job["ids"] = got["changed"]
        self._publish(d, got["best"], plan, source, res, keep=True)
        self._suggest(d, job, got)

    def _suggest(self, d: Path, job: dict, got: dict) -> None:
        """완료된 답변 또는 게시된 수정의 근거만 검토 대기에 남긴다."""
        note = got.get("note")
        if not note or got.get("question") or got.get("error") or job.get("stop"):
            return
        proposal = note if isinstance(note, dict) else {"text": note}
        prior = (job.get("pending") or {}).get("context")
        original = (prior + "\n사용자 " if prior else "") + job["ask"]
        try:
            with self.lock:
                parts = _read(d / "parts.json", {"parts": []})["parts"]
                ids = set(job["ids"])
                refs = [{"id": d.name, "part": p["id"]} for p in parts if p["id"] in ids]
                saved = self.shelf.change(dict(proposal, original=original, refs=refs or [{"id": d.name}]),
                                          chat=True, suggestion=True)
                if saved:
                    job["learn"] = saved["t"]
                    job["candidate"] = saved["id"]
        except (OSError, UiError, ValueError):
            job["note"] = "지식 후보를 저장하지 못했습니다. 고치기 결과와 별도로 저장소를 확인해 주세요."

    def _publish(self, d: Path, best: dict, plan: dict, source: list, res: dict, keep: bool = False) -> None:
        """실행에 성공한 판을 바로 화면에 보인다."""
        out = Path(best["folder"])
        with self.lock:
            for n in OUTPUTS:
                if (out / n).exists():
                    dst = d / ("code/unit.py" if n == "unit.py" else n)
                    dst.parent.mkdir(exist_ok=True)
                    shutil.copy2(out / n, dst)
            if (out / "render" / "iso.png").exists():
                self._thumb(out / "render" / "iso.png", d)
            u = _read(d / "unit.json")
            u["rev"] += 1
            if not keep:                        # 일부만 고칠 때는 색, 위치, 배율을 그대로 둔다
                u |= {"st": None, "k": 1, "made_sig": _hash(source), "made_plan": _hash(plan)}
            _write(d / "unit.json", u)
            res["best"] = best

    @staticmethod
    def _thumb(src, d: Path) -> None:
        from PIL import Image
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            cw = min(w, int(h * 4 / 3))
            im = im.crop(((w - cw) // 2, 0, (w + cw) // 2, h))
            im.thumbnail((480, 360))
            im.save(d / "thumb.png")

    def set_thumb(self, i: str, body: bytes) -> dict:
        d = self._dir("units", i)
        if not body.startswith(b"\x89PNG") or len(body) > 3_000_000:
            raise UiError("그림이 아닙니다")
        self._thumb(io.BytesIO(body), d)
        return {"ok": True}

    def _finish(self, i: str, d: Path, job: dict, run: Path, res: dict) -> None:
        rows = []
        for p in (run / "calls.jsonl", run / "make" / "calls.jsonl"):
            rows += p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        if rows:
            with (d / "calls.jsonl").open("a", encoding="utf-8") as f:
                f.write("\n".join(rows) + "\n")
        best = res.get("best")
        if best:
            with self.lock:
                u = _read(d / "unit.json")
                n = (u["vers"][0]["n"] if u["vers"] else 0) + 1
                self._put(d, d / "versions" / str(n))
                self._version(u, ("말로 고침: " if job["kind"] == "fix" else "치수: ") + job["ask"][:60] if job["kind"] in ("fix", "dims", "name") else "사진과 비교해 고침" if job["kind"] == "look" else "다시 만듦" if u["vers"] else "처음 만듦", n)
                _write(d / "unit.json", u)
            if job["error"]:                    # 앞의 성공한 판은 남아 있다
                job["note"], job["error"] = f"3D는 만들었지만 그림을 보고 고치는 일은 끝내지 못했습니다. {job['error']}", ""
        calls = [json.loads(r) for r in rows]
        _write(self.root / "records" / f"{time.strftime('%Y%m%d_%H%M%S')}_{i}.json", {   # 명세 9.4. 사내에만 둔다
            "unit": i, "kind": job["kind"], "files": _read(d / "unit.json")["files"], "plan": res.get("plan"),
            "runs": res.get("runs"), "ask": res.get("ask"), "references": job.get("references", []), "know": job["know"], "match": (best or {}).get("match", {}).get("counts"), "stats": (best or {}).get("stats"),
            "error": job["error"], "note": job["note"], "tokens": summarize_calls(calls)["total"]})


def validate_motion(data, ids):
    """판별 미리보기 경로. 부모는 앞서 정의한 축만 참조할 수 있다."""
    import math

    def number(x):
        return type(x) in (int, float) and abs(x) <= 1e7 and math.isfinite(x)

    axes, points = data.get("axes"), data.get("points")
    if not isinstance(axes, list) or not isinstance(points, list) or len(axes) > 100 or len(points) > 1000:
        raise UiError("축 또는 경로 목록을 확인해 주세요")
    assigned = set()
    for index, a in enumerate(axes):
        if not isinstance(a, dict) or a.get("kind") not in ("lin", "rot"):
            raise UiError("축 종류를 확인해 주세요")
        parent, members = a.get("parent"), a.get("members")
        if type(parent) is not int or not -1 <= parent < index:
            raise UiError("상위 축은 앞에 있는 축만 고를 수 있습니다")
        if (not isinstance(members, list) or not members or
                not all(isinstance(i, str) and i in ids and i not in assigned for i in members)
                or len(set(members)) != len(members)):
            raise UiError("움직일 부품이 없거나 다른 축과 겹칩니다")
        assigned.update(members)
        for key in ("pivot", "dir"):
            v = a.get(key)
            if not isinstance(v, list) or len(v) != 3 or not all(number(x) for x in v):
                raise UiError("축 위치와 방향을 확인해 주세요")
        if not any(a["dir"]) or not all(number(a.get(k)) for k in ("min", "max")) or not a["min"] <= 0 <= a["max"] or a["min"] >= a["max"]:
            raise UiError("축 방향과 원점 0을 포함한 범위를 확인해 주세요")
        if not isinstance(a.get("name"), str) or not 1 <= len(a["name"]) <= 80:
            raise UiError("축 이름을 확인해 주세요")
    products = data.get("products", [])
    if not isinstance(products, list) or len(products) > 100 or data.get("gripper", "vac") not in ("vac", "jaw"):
        raise UiError("제품 목록 또는 그리퍼를 확인해 주세요")
    def triple(v):
        return isinstance(v, list) and len(v) == 3 and all(number(x) for x in v)
    for p in products:
        if (not isinstance(p, dict) or p.get("kind") not in ("pouch", "cell", "tray", "box", "pallet")
                or not triple(p.get("at")) or not number(p.get("angle"))
                or not triple(p.get("size")) or min(p["size"]) <= 0):
            raise UiError("제품 종류와 위치, 치수를 확인해 주세요")
    carrying = False
    for row in points:
        if not isinstance(row, dict) or not number(row.get("seconds")) or not .1 <= row["seconds"] <= 3600:
            raise UiError("구간 시간은 0.1~3600초입니다")
        if "grip" in row:
            g = row["grip"]
            if type(g) is not int or not -1 <= g < len(products) or carrying != (g == -1):
                raise UiError("제품 집기와 놓기 순서를 확인해 주세요")
            carrying = g >= 0
        values = row.get("values")
        if (not axes or not isinstance(values, list) or len(values) != len(axes)
                or not all(number(x) and a["min"] <= x <= a["max"] for x, a in zip(values, axes))):
            raise UiError("경로에 축 범위를 벗어난 값이 있습니다")
    if data.get("mode") not in ("linear", "smooth"):
        raise UiError("구간 보간 방식을 확인해 주세요")


def add_routes(app: FastAPI, lib: Library, page: Path, max_mb: float) -> None:
    async def body(req: Request) -> dict:
        try:
            b = await req.json()
        except ValueError:
            b = None
        if not isinstance(b, dict):
            raise UiError("잘못된 요청입니다")
        return b

    @app.get("/app")
    def app_page():
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    @app.get("/api/jobs")
    def jobs():
        return lib.working()

    @app.get("/api/knowledge")
    def known(full: bool = False):
        with lib.lock:
            return lib.shelf.view(lib.shelf.load(), full)

    @app.post("/api/knowledge")
    async def know(req: Request, full: bool = False):
        b = await body(req)
        with lib.lock:
            return lib.shelf.change(b, chat="op" not in b or (b.get("op") == "confirm" and not full))

    @app.get("/api/library")
    def everything():
        return lib.everything()

    @app.post("/api/files")
    async def add_file(req: Request, name: str):
        b = await req.body()
        if len(b) > max_mb * 1048576:
            raise UiError(f"파일이 너무 큽니다: {name} (최대 {max_mb:.0f} MB)")
        return await run_in_threadpool(lib.add_file, name, b)

    @app.patch("/api/files/{i}")
    async def edit_file(i: str, req: Request):
        return lib.edit_file(i, await body(req))

    @app.delete("/api/files/{i}")
    def del_file(i: str):
        return lib.drop("files", i)

    @app.get("/api/files/{i}/view")
    def view(i: str):
        return FileResponse(lib._dir("files", i) / "view.png")

    @app.get("/api/units")
    def units():
        return lib.everything()["units"]

    @app.post("/api/units")
    async def new_unit(req: Request):
        b = await body(req)
        return lib.new_unit(b.get("name") or "", b.get("dir") or "", list(b.get("files") or []), float(b.get("real") or 0))

    @app.get("/api/units/{i}")
    def unit(i: str):
        return lib.unit(i)

    @app.patch("/api/units/{i}")
    async def edit_unit(i: str, req: Request):
        return lib.edit_unit(i, await body(req))

    @app.delete("/api/units/{i}")
    def del_unit(i: str):
        return lib.drop("units", i)

    @app.post("/api/trash/{i}/restore")
    def undrop(i: str):
        return lib.undrop(i)

    @app.post("/api/units/{i}/copy")
    async def copy_unit(i: str, req: Request):
        return lib.copy_unit(i, (await body(req)).get("name") or "")

    @app.get("/api/units/{i}/motion")
    def motion(i: str):
        with lib.lock:
            d = lib._dir("units", i)
            rev = _read(d / "unit.json")["rev"]
            return {"rev": rev, "program": _read(d / "motion" / f"{rev}.json")}

    @app.put("/api/units/{i}/motion")
    async def save_motion(i: str, req: Request):
        data = await body(req)
        with lib.lock:
            d = lib._dir("units", i)
            rev = _read(d / "unit.json")["rev"]
            if lib._busy(i) or not rev or data.get("rev") != rev:
                raise UiError("설비 판이 바뀌었거나 작업 중입니다. 화면을 다시 열어 주세요")
            validate_motion(data, {p["id"] for p in _read(d / "parts.json")["parts"]})
            _write(d / "motion" / f"{rev}.json", {k: data[k] for k in ("axes", "points", "mode", "products", "gripper") if k in data})
            return {"rev": rev}

    @app.put("/api/units/{i}/plan")
    async def set_plan(i: str, req: Request):
        return lib.set_plan(i, await body(req))

    @app.post("/api/units/{i}/plan")
    def make_plan(i: str, max_calls: Optional[int] = None):
        return lib.start(i, "plan", max_calls=max_calls)

    @app.post("/api/units/{i}/build")
    def build(i: str, max_calls: Optional[int] = None):
        return lib.start(i, "build", max_calls=max_calls)

    @app.post("/api/units/{i}/look")
    def look(i: str, max_calls: Optional[int] = None):
        return lib.start(i, "look", max_calls=max_calls)

    @app.post("/api/units/{i}/fix")
    async def fix_part(i: str, req: Request, max_calls: Optional[int] = None):
        b = await body(req)
        return lib.start(i, "fix", str(b.get("text") or ""), [str(x) for x in b.get("ids") or []], b.get("pts"), b.get("marks"), photos=b.get("photos"), max_calls=max_calls)

    @app.delete("/api/units/{i}/question")
    def cancel_question(i: str):
        with lib.lock:
            if lib._busy(i):
                raise UiError("작업이 끝난 뒤에 취소해 주세요")
            _write(lib._dir("units", i) / "question.json", {})
            return {"ok": True}

    @app.post("/api/units/{i}/dims")
    async def set_dims(i: str, req: Request):
        got = (await body(req)).get("values")
        if not isinstance(got, dict) or not got:
            raise UiError("바꿀 숫자를 넣어 주세요")
        return lib.start(i, "dims", values=got)

    @app.post("/api/units/{i}/name")
    def name_dims(i: str):
        return lib.start(i, "name")

    @app.post("/api/units/{i}/stop")
    def stop(i: str):
        return lib.stop(i)

    @app.get("/api/units/{i}/state")
    def state(i: str):
        return lib.state(i)

    @app.post("/api/units/{i}/restore")
    async def back(i: str, req: Request):
        return lib.back(i, int((await body(req)).get("n") or 0))

    @app.put("/api/units/{i}/thumb")
    async def set_thumb(i: str, req: Request):
        return lib.set_thumb(i, await req.body())

    @app.get("/api/units/{i}/thumb")
    def thumb(i: str):
        p = lib._dir("units", i) / "thumb.png"
        if not p.exists():
            raise HTTPException(404, "아직 없음")
        return FileResponse(p)

    @app.get("/api/units/{i}/glb")
    def glb(i: str):
        p = lib._dir("units", i) / "unit.glb"
        if not p.exists():
            raise HTTPException(404, "아직 3D가 없음")
        return FileResponse(p, media_type="model/gltf-binary")

    @app.get("/api/units/{i}/export")
    def export(i: str, kind: str):
        p = lib._dir("units", i) / f"unit.{kind}"
        if kind not in ("step", "glb") or not p.exists():
            raise HTTPException(404, "아직 3D가 없음")
        return FileResponse(p, filename=f"{safe_name(lib.unit(i)['name'], 'unit')}.{kind}")

    @app.get("/api/units/{i}/record")
    def record(i: str):
        return lib.record(i)
