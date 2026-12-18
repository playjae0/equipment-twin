"""사내 LLM 연결·능력 점검(eqtwin-probe/2): `python run.py llm-probe`.

정답을 코드로 아는 작은 문제만 쓴다(사내 도면 아님). 결과 probe.json은 숫자·코드만 담는다(반출 가능).

| 항목 | 묻는 것 | 재는 것 |
|---|---|---|
| connect | 짧은 답 하나 | 연결 성공, 응답 시간, usage 키 |
| json | 정해진 키·값의 JSON 객체 | 첫 답 해석률, 재요청 뒤 해석률, 값 일치 |
| image | 그림 속 숫자·원 개수 | 그림 입력 가능 여부, 정답률 |
| cadquery | 도면 자료(dwg) + 부품 설명 → build(dwg) 코드 | 제한 실행기 통과, 정답 형상과 부피 IoU |
"""
from __future__ import annotations

import io
import json
import re
import statistics
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .answers import extract_code, extract_json
from .base import LLMError, LLMRequest, Message

PROBE_FORMAT = "eqtwin-probe/2"
ITEMS = ("connect", "json", "image", "cadquery")
SYSTEM = "당신은 2D 기계 도면을 읽어 CadQuery로 3D를 만드는 작업자입니다. 요청한 형식으로만 답합니다."
RETRY = "앞 답을 해석하지 못했습니다({err}). 설명 없이 요청한 형식으로만 다시 답하세요."

DWG_API = """사용할 수 있는 것: import cadquery as cq, import math. 파일·네트워크·다른 모듈은 쓸 수 없습니다.
함수 하나를 씁니다: def build(dwg): ... return 솔리드(cq.Workplane 또는 cq.Shape).
좌표계: X = 정면도 가로(오른쪽 +), Y = 깊이(정면에서 멀어지는 쪽 +), Z = 높이(위 +), 부품 외곽 최소점이 원점, mm.
dwg 도우미:
  dwg.size -> [X 길이, Y 길이, Z 길이]
  dwg.dim("D1") -> 치수 값(mm)
  dwg.dia("C1"), dwg.rad("C1"), dwg.center("C1") -> 원 지름·반지름·뷰 좌표 중심 (u, v)
  dwg.profile("L1") -> 닫힌 윤곽 Wire(그 윤곽이 있는 뷰 좌표)
  dwg.view("front"|"top"|"right"|"left"|"bottom"|"back") -> 뷰 v
  v.solid("L1", depth, start=0) -> 그 뷰의 가까운 면에서 start만큼 들어간 곳부터 안쪽으로 depth 돌출
  v.cut(body, "L2", depth, start=0), v.holes(body, ["C1", ...], depth, start=0)
  v.to3d(u, v, depth) -> 뷰 좌표를 3D 점으로
뷰 좌표(u, v)는 그 뷰 외곽 상자의 왼쪽 아래가 (0, 0)입니다.
답은 ```python 코드 블록 하나만 씁니다."""


@dataclass
class Case:
    item: str
    cid: str
    messages: List[Message]
    check: Callable[[str], Dict[str, Any]]      # 답 글자 → {"ok_format": bool, "error": str|None, 점수...}
    tags: Dict[str, Any] = field(default_factory=dict)


# ---- connect / json ------------------------------------------------------------------------------
def _connect_case() -> Case:
    def check(text: str):
        t = (text or "").strip()
        return {"ok_format": bool(t), "error": None if t else "빈 답", "answer_ok": float("OK" in t.upper())}
    return Case("connect", "connect", [Message("system", SYSTEM), Message("user", "OK 두 글자만 답하세요.")], check)


JSON_TRUTHS = [
    {"view": "front", "count": 3},
    {"part": {"name": "bracket", "thickness": 3.0}, "holes": [8, 8]},
    {"ops": [{"op": "extrude", "profile": "L1", "depth": 20}, {"op": "hole", "circle": "C2", "through": True}]},
]


def _json_case(i: int, truth: dict) -> Case:
    def check(text: str):
        obj, err = extract_json(text)
        if err is not None:
            return {"ok_format": False, "error": err}
        if not isinstance(obj, dict):
            return {"ok_format": False, "error": "최상위가 JSON 객체가 아님"}
        return {"ok_format": True, "error": None, "value_ok": float(obj == truth)}
    msg = "다음 JSON 객체를 그대로, 설명 없이 JSON만 답하세요:\n" + json.dumps(truth, ensure_ascii=False)
    return Case("json", f"json{i + 1}", [Message("system", SYSTEM), Message("user", msg)], check, {"depth": i + 1})


# ---- image -----------------------------------------------------------------------------------------
def _image_png(number: int, n_circles: int, px: int = 1024) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(px / 100, px / 100 * 0.7), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 140)
    ax.set_ylim(0, 98)
    ax.axis("off")
    ax.add_patch(plt.Rectangle((10, 10), 120, 70, fill=False, lw=1.5, color="black"))
    for k in range(n_circles):
        ax.add_patch(plt.Circle((30 + k * 25, 45), 6, fill=False, lw=1.2, color="black"))
    ax.text(70, 86, str(number), ha="center", fontsize=16)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _image_case(i: int, number: int, n_circles: int) -> Case:
    def check(text: str):
        obj, err = extract_json(text)
        if err is not None or not isinstance(obj, dict):
            return {"ok_format": False, "error": err or "최상위가 JSON 객체가 아님"}
        try:
            num_ok = float(int(round(float(obj.get("number")))) == number)
            cir_ok = float(int(obj.get("circles")) == n_circles)
        except (TypeError, ValueError):
            return {"ok_format": False, "error": "number·circles가 숫자가 아님"}
        return {"ok_format": True, "error": None, "number_ok": num_ok, "circles_ok": cir_ok}
    msg = ('그림은 직사각형 안에 원 몇 개와 위쪽에 숫자 하나가 있는 도면 조각입니다. '
           '{"number": 위쪽 숫자, "circles": 원 개수} JSON 하나만 답하세요.')
    return Case("image", f"image{i + 1}",
                [Message("system", SYSTEM), Message("user", msg, [_image_png(number, n_circles)])], check)


# ---- cadquery --------------------------------------------------------------------------------------
def _poly(pts) -> List[dict]:
    return [{"type": "line", "p": [*pts[k], *pts[(k + 1) % len(pts)]]} for k in range(len(pts))]


CAD_CASES = [
    {"cid": "plate_hole",
     "desc": "판 하나에 관통 구멍 2개. 평면도(top)의 외형 L1, 두께 D1, 구멍 원 C1·C2.",
     "dwg": {"size": [100, 60, 20], "views": {"top": {"w": 100, "h": 60}, "front": {"w": 100, "h": 20}},
             "profiles": {"L1": {"view": "top", "segs": _poly([(0, 0), (100, 0), (100, 60), (0, 60)])}},
             "dims": {"D1": {"value": 20.0}},
             "circles": {"C1": {"view": "top", "c": [25, 30], "r": 5.0}, "C2": {"view": "top", "c": [75, 30], "r": 5.0}}},
     "answer": ("import cadquery as cq\n\ndef build(dwg):\n"
                "    b = cq.Workplane('XY').box(100, 60, 20, centered=False)\n"
                "    h = cq.Workplane('XY').pushPoints([(25, 30), (75, 30)]).circle(5).extrude(20)\n"
                "    return b.cut(h)\n")},
    {"cid": "l_bracket",
     "desc": "L자 단면 브래킷. 정면도(front)의 L자 외형 L1을 깊이 D1만큼 돌출.",
     "dwg": {"size": [80, 50, 40], "views": {"front": {"w": 80, "h": 40}, "top": {"w": 80, "h": 50}},
             "profiles": {"L1": {"view": "front", "segs": _poly([(0, 0), (80, 0), (80, 5), (5, 5), (5, 40), (0, 40)])}},
             "dims": {"D1": {"value": 50.0}}, "circles": {}},
     "answer": ("import cadquery as cq\n\ndef build(dwg):\n"
                "    pts = [(0, 0), (80, 0), (80, 5), (5, 5), (5, 40), (0, 40)]\n"
                "    return cq.Workplane('XZ').polyline(pts).close().extrude(-50)\n")},
]


def _cad_case(c: dict, work: Path) -> Case:
    from ..cad import export as E
    from ..cad.sandbox import run_code
    ref = run_code(c["answer"], c["dwg"], work / f"{c['cid']}_answer")
    if not ref.ok:
        raise RuntimeError(f"probe 정답 모델 실행 실패: {c['cid']}: {ref.error_line()}")
    ref_shape = E.load(ref.brep)
    n = {"k": 0}

    def check(text: str):
        code, err = extract_code(text)
        if err is not None:
            return {"ok_format": False, "error": err}
        n["k"] += 1
        r = run_code(code, c["dwg"], work / f"{c['cid']}_try{n['k']}")
        if not r.ok:
            return {"ok_format": True, "error": None, "run_ok": 0.0, "run_error": r.error["kind"], "iou": 0.0}
        iou = E.volume_iou(E.load(r.brep), ref_shape)
        return {"ok_format": True, "error": None, "run_ok": 1.0, "iou": round(iou, 4), "sec_run": round(r.seconds, 2)}
    msg = (DWG_API + "\n\n부품: " + c["desc"] + "\n도면 자료(dwg가 이 값을 줍니다):\n"
           + json.dumps(c["dwg"], ensure_ascii=False))
    return Case("cadquery", c["cid"], [Message("system", SYSTEM), Message("user", msg)], check)


def build_cases(work: Path, items=ITEMS) -> List[Case]:
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    cases: List[Case] = []
    if "connect" in items:
        cases.append(_connect_case())
    if "json" in items:
        cases += [_json_case(i, t) for i, t in enumerate(JSON_TRUTHS)]
    if "image" in items:
        cases += [_image_case(0, 37, 3), _image_case(1, 128, 2)]
    if "cadquery" in items:
        cases += [_cad_case(c, work) for c in CAD_CASES]
    return cases


# ---- 실행·요약 -------------------------------------------------------------------------------------
def error_code(e: Exception) -> str:
    s = str(e)
    m = re.search(r"HTTP (\d{3})", s)
    if m:
        return f"http_{m.group(1)}"
    low = s.lower()
    if "timeout" in low or "timed out" in low:
        return "timeout"
    if "connect" in low:
        return "connect"
    return "other"


def _tok(u: dict, *keys: str) -> Optional[int]:
    for k in keys:
        v = u.get(k)
        if isinstance(v, (int, float)):
            return int(v)
    return None


def ask(client, case: Case, retries: int) -> Dict[str, Any]:
    msgs = list(case.messages)
    row: Dict[str, Any] = {"item": case.item, "case": case.cid, **case.tags, "first_ok": False, "final_ok": False,
                           "calls": 0, "error": None, "sec": 0.0, "in_tokens": 0, "out_tokens": 0, "usage_keys": []}
    for attempt in range(retries + 1):
        req = LLMRequest(msgs, meta={"site_id": f"probe:{case.item}", "scope_id": case.cid, "attempt": attempt})
        try:
            res = client.complete(req)
        except LLMError as e:
            row["error"] = error_code(e)
            break
        row["calls"] += 1
        row["sec"] = round(row["sec"] + float(res.seconds or 0.0), 3)
        u = dict(res.usage or {})
        row["usage_keys"] = sorted(set(row["usage_keys"]) | {k for k in u if isinstance(u[k], (int, float))})
        row["in_tokens"] += _tok(u, "prompt_tokens", "input_tokens") or 0
        row["out_tokens"] += _tok(u, "completion_tokens", "output_tokens") or 0
        sc = case.check(res.text or "")
        if sc.get("ok_format"):
            row["first_ok"] = attempt == 0
            row["final_ok"] = True
            row.update({k: v for k, v in sc.items() if k not in ("ok_format", "error")})
            break
        msgs = msgs + [Message("assistant", res.text or ""), Message("user", RETRY.format(err=sc.get("error")))]
    return row


def _mean(xs: List[float]) -> Optional[float]:
    return round(statistics.mean(xs), 4) if xs else None


SCORE_KEYS = ("answer_ok", "value_ok", "number_ok", "circles_ok", "run_ok", "iou")


def summarize(rows: List[dict]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for item in ITEMS:
        rs = [r for r in rows if r["item"] == item]
        if not rs:
            continue
        s: Dict[str, Any] = {"cases": len(rs), "first_ok": _mean([float(r["first_ok"]) for r in rs]),
                             "final_ok": _mean([float(r["final_ok"]) for r in rs]),
                             "errors": sorted({r["error"] for r in rs if r["error"]}),
                             "sec_mean": _mean([r["sec"] for r in rs]),
                             "in_tokens": sum(r["in_tokens"] for r in rs), "out_tokens": sum(r["out_tokens"] for r in rs)}
        for key in SCORE_KEYS:
            vals = [float(r[key]) for r in rs if key in r]
            if vals:
                s[key] = _mean(vals)
        out[item] = s
    keys = sorted({k for r in rows for k in r["usage_keys"]})
    return {"items": out, "usage_keys": keys, "tokens_measured": bool({"prompt_tokens", "input_tokens"} & set(keys))}


def check_exportable(obj: Any, path: str = "$") -> List[str]:
    """반출 파일 검사: 키와 글자 값은 짧은 코드(영문·숫자·_-.:/ 공백)만. 긴 글·한글은 안 됨."""
    bad: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not re.fullmatch(r"[A-Za-z0-9_\-.:/]{1,64}", str(k)):
                bad.append(f"{path} 키 {k!r}")
            bad += check_exportable(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad += check_exportable(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        if not re.fullmatch(r"[A-Za-z0-9_\-.:/ ]{0,80}", obj):
            bad.append(f"{path} 글자 {obj[:20]!r}")
    return bad


def row_line(r: dict) -> str:
    extra = " ".join(f"{k}={r[k]}" for k in SCORE_KEYS if k in r)
    st = "ok" if r["final_ok"] else ("오류 " + (r["error"] or "형식"))
    return (f"  {r['item']:<8} {r['case']:<11} {st:<10} 호출 {r['calls']} {r['sec']:>6.1f}초 "
            f"입력 {r['in_tokens']:>6} 출력 {r['out_tokens']:>5} 토큰 {extra}")


def run_probe(client, out: Path, items=ITEMS, retries: int = 1,
              echo: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="eqtwin_probe_") as td:
        cases = build_cases(Path(td), items)
        rows = []
        for c in cases:
            r = ask(client, c, retries)
            rows.append(r)
            if echo:
                echo(row_line(r))
    res = {"format": PROBE_FORMAT, "client": getattr(client, "name", "llm"), "rows": rows, **summarize(rows)}
    bad = check_exportable(res)
    if bad:
        raise RuntimeError("probe.json에 반출 금지 값: " + "; ".join(bad[:5]))
    (out / "probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def lines(res: Dict[str, Any]) -> List[str]:
    out = [f"LLM 점검 {res['format']} ({res['client']})"]
    for item, s in res["items"].items():
        parts = [f"성공 {s['final_ok']}"] + [f"{k} {s[k]}" for k in SCORE_KEYS if k in s]
        if s["errors"]:
            parts.append("오류 " + ",".join(s["errors"]))
        out.append(f"  {item:<8} " + " · ".join(parts) + f" · 평균 {s['sec_mean']}초")
    out.append("  토큰 실측 " + ("있음" if res["tokens_measured"] else "없음(추정만)")
               + (" · usage 키 " + ",".join(res["usage_keys"]) if res["usage_keys"] else ""))
    return out


def oracle(req: LLMRequest) -> str:
    """정답을 아는 가짜 LLM(selftest·밖 시험용, ScriptClient(fn=oracle)). 통로 확인이지 모델 성능이 아니다."""
    item = str(req.meta.get("site_id", "")).split(":", 1)[-1]
    cid = req.meta.get("scope_id")
    if item == "connect":
        return "OK"
    if item == "json":
        return "```json\n" + json.dumps(JSON_TRUTHS[int(cid[4:]) - 1]) + "\n```"
    if item == "image":
        return json.dumps({"number": 37, "circles": 3} if cid == "image1" else {"number": 128, "circles": 2})
    if item == "cadquery":
        return "```python\n" + next(c["answer"] for c in CAD_CASES if c["cid"] == cid) + "```"
    return ""
