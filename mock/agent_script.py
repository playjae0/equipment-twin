"""밖 시험용 대본 LLM(R19): 정답을 아는 가짜 작업자가 실제 LLM이 낼 법한 도구 호출을 낸다.

- 정답 = mock 묶음의 labels(도면 종류·뷰 상자·유닛 상자) 또는 배치도 truth.
- 형상은 정답을 쓰지 않고 shape_candidates 결과에서 투영 IoU가 가장 높은 후보를 고른다(도구를 실제로 쓴다).
- 오류 주입(결정적): format(설명만, JSON 없음) · wrong_box(첫 유닛 상자를 옆으로 밀어 줌 → 대조 실패 → 고침) ·
  wrong_shape(상자 후보를 먼저 고름 → 대조 실패 → 고침) · give_up(유닛 지정 전에 포기).
- 이 점수는 통로 확인일 뿐 품질 근거가 아니다(품질은 사내 LLM 숫자).

모음(make_sets): part(M4 단품 + 주기 도면), assembly(M1·M2·M3 GA + 조립도), layout(배치도).
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Dict, List, Optional

from eqtwin.llm.base import LLMResponse
from eqtwin.llm.protocol import extract_json

from .build import write_bundle
from .layout import layout_sheet
from .messy import notes_sheet

REPORT_MARK = "[작업 보고 요청]"
LAYOUT_HEIGHT = 2000.0
KINDS = ("format", "wrong_box", "wrong_shape")


# 정답 모음 ---------------------------------------------------------------------------------------
def bundle_truth(b: Path) -> dict:
    lab = json.loads((b / "labels.json").read_text(encoding="utf-8"))
    spec = json.loads((b / "spec.json").read_text(encoding="utf-8"))
    names = {u["id"]: u["name"] for u in spec["units"]}
    cls = {u["id"]: u.get("function_class", "other") for u in spec["units"]}
    sheets, model = {}, None
    for sh in lab["sheets"]:
        sc = f"sheet:{sh['sheet_no']}"
        st = {"type": sh["type"], "views": [], "units": []}
        if sh["type"] in ("ga", "part") and model is None:
            model = sh["sheet_no"]
            st["views"] = [{"view_id": v["view_id"], "kind": v["kind"], "box": v["bbox"]}
                           for v in lab["sites"]["S02"][sc]["views"]]
            for u in lab["sites"]["S07"][sc]["units"]:
                k = u["unit_key"].split("@")[0]
                st["units"].append({"key": u["unit_key"], "name": names.get(k, k), "class": cls.get(k, "other"),
                                    "boxes": {v: list(bb) for v, bb in u["view_bbox"].items()}})
        sheets[sh["sheet_no"]] = st
    return {"sheets": sheets, "model": model}


def layout_truth(sid: str, tr: dict) -> dict:
    eq = tr["equipment"]
    box = [min(e["bbox"][0] for e in eq), min(e["bbox"][1] for e in eq),
           max(e["bbox"][2] for e in eq), max(e["bbox"][3] for e in eq)]
    units = [{"key": e["tag"], "name": f"{e['tag']} {e['name']}", "class": "other", "boxes": {"plan": e["bbox"]},
              "height": LAYOUT_HEIGHT} for e in eq]
    return {"sheets": {sid: {"type": "layout", "views": [{"view_id": "plan", "kind": "plan", "box": box}],
                             "units": units}}, "model": sid}


def make_sets(root: Path, quick: bool = False) -> Dict[str, dict]:
    """{이름: {"dir": 폴더, "truth": 정답, "kind": part|assembly|layout}}."""
    root = Path(root)
    out: Dict[str, dict] = {}
    plan = [("part", "m4", "d0", s) for s in ((0,) if quick else (0, 1, 2, 3))]
    plan += [("assembly", k, "d0", 0) for k in (("m1",) if quick else ("m1", "m2", "m3"))]
    for kind, m, diff, seed in plan:
        b = write_bundle(root / "_bundles", m, diff, seed)
        d = root / f"{kind}_{b.name}"
        d.mkdir(parents=True, exist_ok=True)
        for p in b.glob("*.dxf"):
            (d / p.name).write_bytes(p.read_bytes())
        tr = bundle_truth(b)
        if kind == "part":
            no = f"N{seed}-NOTES"
            (d / f"{no}.dxf").write_text(notes_sheet(no, "PART"), encoding="utf-8")
            tr["sheets"][no] = {"type": "excluded", "views": [], "units": []}
        out[d.name] = {"dir": d, "truth": tr, "kind": kind}
    for seed in ((0,) if quick else (0, 1)):
        d = root / f"layout_s{seed:03d}"
        d.mkdir(parents=True, exist_ok=True)
        text, tr = layout_sheet(seed)
        sid = f"LAYOUT-{seed:04d}"
        (d / f"{sid}.dxf").write_text(text, encoding="utf-8")
        out[d.name] = {"dir": d, "truth": layout_truth(sid, tr), "kind": "layout"}
    return out


# 대본 LLM ---------------------------------------------------------------------------------------
def _call(tool: str, args: dict, why: str) -> str:
    return "다음 도구를 씁니다.\n" + json.dumps({"tool": tool, "args": args, "why": why}, ensure_ascii=False)


def _state(text: str) -> dict:
    m = re.search(r"## 작업 상태\n(\{.*?\})\n\n## ", text, re.S)
    return json.loads(m.group(1)) if m else {"sheets": [], "units": []}


def _last(text: str) -> Optional[dict]:
    if "## 마지막 도구 결과\n```json" not in text:
        return None
    obj, _ = extract_json(text.split("## 마지막 도구 결과", 1)[1])
    return obj if isinstance(obj, dict) else None


def _iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / u if u > 0 else 0.0


class ScriptedAgent:
    """정답을 아는 대본 작업자. faults: 주입할 오류 종류 목록(순서대로 한 번씩)."""
    name = "script"

    def __init__(self, truth: dict, faults=(), seed: int = 0, format_rate: float = 0.0):
        self.t = truth
        self.faults = list(faults)
        self.rng = random.Random(f"script-{seed}")
        self.format_rate = format_rate
        self.done_faults: set = set()
        self.looked = False
        self.refit: set = set()          # 형상을 다시 고른 유닛
        self.wrong: set = set()          # 일부러 틀린 상자를 준 유닛 이름
        self.calls = 0

    def complete(self, req) -> LLMResponse:
        self.calls += 1
        text = req.messages[-1].text if req.messages else ""
        if REPORT_MARK in text:
            return LLMResponse(self._report(text), model="script")
        attempt = int(req.meta.get("attempt") or 0)
        if attempt == 0 and ("format" in self.faults and "format" not in self.done_faults):
            self.done_faults.add("format")
            return LLMResponse("도면을 보니 정면도와 평면도가 있습니다. 먼저 유닛을 나누겠습니다.", model="script")
        if attempt == 0 and self.format_rate and self.rng.random() < self.format_rate:
            return LLMResponse("다음으로 형상을 고르겠습니다(JSON 빠짐).", model="script")
        if attempt > 0:            # 형식 오류 뒤 재요청: 원래 요청은 그 앞 user 메시지
            text = req.messages[1].text
        return LLMResponse(self._next(text), model="script")

    def _report(self, text: str) -> str:
        m = re.search(r"끝난 이유 코드: (\w+)", text)
        return f"대본 작업자 보고: 끝난 이유 {m.group(1) if m else '?'}. 도면 종류·뷰·유닛을 지정하고 형상을 골라 대조했습니다."

    def _next(self, text: str) -> str:
        st, last = _state(text), _last(text)
        T = self.t
        model = T["model"]
        if last is None:
            return _call("sheets", {}, "도면 목록부터 봅니다")
        if not self.looked:
            self.looked = True
            return _call("look", {"sheet": model, "px": 1024}, "3D로 만들 도면을 봅니다")
        types = {s["sheet"]: s["type"] for s in st["sheets"]}
        for sid, ts in sorted(T["sheets"].items()):
            if types.get(sid) is None:
                return _call("set_sheet", {"sheet": sid, "type": ts["type"]}, f"{sid}는 {ts['type']} 도면")
        if "give_up" in self.faults:
            return _call("give_up", {"reason": "대본 오류 주입: 유닛을 나눌 근거를 찾지 못함"}, "더 못 함")
        ms = next(s for s in st["sheets"] if s["sheet"] == model)
        tm = T["sheets"][model]
        if not ms["views"]:
            views = [{"view_id": v["view_id"], "kind": v["kind"], "box": self._rough(v["box"])} for v in tm["views"]]
            return _call("set_views", {"sheet": model, "views": views}, "뷰 상자를 지정합니다")
        units = {u["name"]: u for u in st["units"]}
        tool = (last or {}).get("tool")
        res = (last or {}).get("result") or {}
        # 형상 후보 결과를 받았으면 고른다
        if tool == "shape_candidates" and (last or {}).get("ok"):
            uid = res.get("unit")
            cands = res.get("candidates") or []
            th = next((tu for tu in tm["units"] if units.get(tu["name"], {}).get("unit") == uid), None)
            if not cands:
                h = (th or {}).get("height", LAYOUT_HEIGHT)
                return _call("set_shape", {"unit": uid, "height": h}, "뷰가 하나라 높이로 상자")
            best = sorted(cands, key=lambda c: (-(c.get("iou_min") or 0.0), int(c["id"][1:])))[0]
            pick = best
            if "wrong_shape" in self.faults and "wrong_shape" not in self.done_faults and best["kind"] != "box":
                self.done_faults.add("wrong_shape")
                pick = next((c for c in cands if c["kind"] == "box"), best)
            return _call("set_shape", {"unit": uid, "candidate": pick["id"]},
                         f"{pick['id']} {pick['kind']} 투영 IoU {pick.get('iou_min')}")
        # 유닛 지정
        for i, tu in enumerate(tm["units"]):
            if tu["name"] not in units:
                boxes = {v: self._rough(b) for v, b in tu["boxes"].items()}
                if i == 0 and "wrong_box" in self.faults and "wrong_box" not in self.done_faults:
                    self.done_faults.add("wrong_box")
                    boxes = {v: self._shift(b) for v, b in tu["boxes"].items()}
                    self.wrong.add(tu["name"])
                args = {"sheet": model, "name": tu["name"], "boxes": boxes, "class": tu["class"]}
                if "height" in tu:
                    args["height"] = tu["height"]
                return _call("add_unit", args, f"{tu['name']} 유닛")
        # 형상
        for tu in tm["units"]:
            u = units[tu["name"]]
            if u["shape"] is None:
                return _call("shape_candidates", {"unit": u["unit"]}, f"{u['unit']} 형상 후보를 봅니다")
        if tool in ("set_shape", "add_unit", "remove_unit", "place", "set_views") or tool == "look":
            return _call("build", {}, "3D를 만듭니다")
        if tool == "build":
            return _call("verify", {}, "투영 대조로 확인합니다")
        if tool == "verify" and res.get("pass"):
            return _call("done", {"summary": f"대조 점수 {res.get('score')}"}, "기준을 넘었습니다")
        if tool in ("verify", "done"):
            flagged = res.get("units_flagged") or []
            fix = self._fix(flagged, units, tm, model, text)
            if fix:
                return fix
            return _call("give_up", {"reason": f"대조 점수 {res.get('score')}에서 더 고칠 곳을 찾지 못함"}, "더 못 함")
        return _call("verify", {}, "현재 상태를 대조합니다")

    def _fix(self, flagged, units, tm, model, text) -> Optional[str]:
        bad = []
        for f in flagged:
            if f["unit"] not in bad:
                bad.append(f["unit"])
        by_uid = {u["unit"]: u for u in units.values()}
        for uid in bad:
            u = by_uid.get(uid)
            if u is None:
                continue
            tu = next((x for x in tm["units"] if x["name"] == u["name"]), None)
            if tu is None:
                return _call("remove_unit", {"unit": uid}, "정답에 없는 유닛")
            if tu["name"] in self.wrong:
                self.wrong.discard(tu["name"])
                args = {"sheet": model, "id": uid, "name": tu["name"],
                        "boxes": {v: self._rough(b) for v, b in tu["boxes"].items()}, "class": tu["class"]}
                return _call("add_unit", args, f"{uid} 상자가 어긋나 다시 줍니다")
            if (u["shape_from"] in ("C1",) or u["shape"] == "box") and uid not in self.refit:
                self.refit.add(uid)
                return _call("shape_candidates", {"unit": uid}, f"{uid} 형상을 다시 고릅니다")
        return None

    def _rough(self, b) -> List[float]:
        """LLM 상자 오차 흉내: 가장자리 ±1.5% 흔들기(결정적)."""
        w, h = b[2] - b[0], b[3] - b[1]
        j = lambda: self.rng.uniform(-0.015, 0.015)
        return [round(b[0] + j() * w, 2), round(b[1] + j() * h, 2), round(b[2] + j() * w, 2), round(b[3] + j() * h, 2)]

    def _shift(self, b) -> List[float]:
        w = b[2] - b[0]
        return [b[0] + 0.3 * w, b[1], b[2] + 0.3 * w, b[3]]
