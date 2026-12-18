"""사내 LLM 성능 점검(eqtwin-probe/1): `python run.py llm-probe`.

정답을 아는 mock 도면(코드로 만든 가짜 도면, 사내 도면 아님)으로 LLM에게 문제를 내고 숫자로 채점한다.
결과는 숫자·코드만 담은 probe.json(반출 가능)과, 에이전트 설정 권장값 probe_recommend.yaml.

| 항목 | 묻는 것 | 재는 것 |
|---|---|---|
| json | 도구 호출 JSON 한 줄(인자 깊이 1~3) | 첫 답 해석률, 재요청 후 해석률, 값 정확도(깊이별) |
| sheet_type | 도면 1장 그림 → 종류(ga·assembly·part·layout·excluded) | 정확도(종류별) |
| views | 도면 그림 → 투상 뷰 상자(그림 비율 0~1) | 개수 정확도, IoU 중앙·최소, 뷰 종류 정확도 (해상도별) |
| dims | 뷰 부분 그림 → 보이는 치수 숫자 | 재현율·정밀도 |
| images | 그림 1·2·4장 → 각 장의 종류(순서대로) | 전부 맞힌 비율(장 수별) |
| context | 긴 엔티티 목록 속 한 항목의 코드 | 글자 수별 성공·오류 코드 |
| pick | 번호 붙은 뷰 그림(목록 없이) → 지정 윤곽·원 번호 | 번호 고르기 정확도(그림 해상도별, 문서 08 M1) |
| agree | 워크플로우 S2 요청 그대로 3회, temperature 0·0.3 | 세 번 같은 계획 비율, 형식·형상 종류·검증 통과 비율(M5) |
| usage | 모든 호출의 API usage | 토큰 실측 키(prompt_tokens·completion_tokens)가 오는 비율과 키 이름 |
| latency | 모든 호출 | 응답 시간 p50·p90·최대, 오류 코드 수 |

에이전트(R19)는 이 결과로 그림 해상도·첨부 장 수·입력 글자 상한·재요청 횟수·인자 깊이를 정한다.
mock 그림은 실도면보다 깨끗하므로 그림 읽기 점수는 상한에 가깝다. 실제 판정은 agent-bench(사내 실도면).
"""
from __future__ import annotations

import json
import math
import random
import re
import statistics
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .base import LLMError, LLMRequest, Message
from .protocol import extract_json

PROBE_FORMAT = "eqtwin-probe/1"
ITEMS = ("json", "sheet_type", "views", "dims", "images", "context", "pick", "agree", "usage")
PICK_PX = (1024, 1600)
QUICK_PICK_PX = (1024,)
AGREE_TEMPS = (0.0, 0.3)
AGREE_SAMPLES = 3
RESOLUTIONS = (768, 1024, 1600, 2048)
QUICK_RESOLUTIONS = (1024, 1600)
CONTEXT_CHARS = (8000, 32000, 64000, 128000, 256000, 400000)
QUICK_CONTEXT_CHARS = (8000, 32000)
SHEET_TYPES = ("ga", "assembly", "part", "layout", "excluded")
VIEW_KINDS = ("front", "top", "side_left", "side_right", "rear", "bottom", "detail", "section", "iso", "unknown")
SHEET_PX = 1024
DIMS_PX = 1600

SYSTEM = ("당신은 2D 기계 도면을 읽어 설비 3D를 만드는 작업자입니다. 답은 항상 JSON 객체 하나만 씁니다. "
          "설명 글, 코드 블록 표시, 주석을 붙이지 않습니다.")
RETRY = "앞 답을 해석하지 못했습니다({err}). 설명 없이 JSON 객체 하나만 다시 답하세요. 필요한 키: {keys}"
AGENT_SYSTEM = ("당신은 도면을 3D로 만드는 작업자이고, 정해진 도구를 불러 일합니다. 매 답은 도구 호출 하나이며 "
                'JSON 한 줄로만 씁니다: {"tool": 도구 이름, "args": {인자}, "why": 짧은 이유}. 다른 글은 쓰지 않습니다.')
SHEET_DEF = ("도면 종류 정의:\n"
             "- ga: 설비 전체 외형도. 여러 유닛이 모인 설비 전체, 큰 외곽 치수, 풍선 번호\n"
             "- assembly: 유닛·하위 조립도. 부품 여러 개와 풍선 번호, 부품표\n"
             "- part: 부품 1개 상세도(단품). 풍선·부품표 없이 한 부품의 뷰와 치수\n"
             "- layout: 공장 배치도. 기둥 격자선, 설비 자리 사각형 여러 개\n"
             "- excluded: 3D화 대상 아님. 글자 주기·표만 있는 도면 등")


@dataclass
class Case:
    item: str
    cid: str                      # 사례 id(mock 이름·번호만)
    messages: List[Message]
    truth: Any                    # 정답 출력(mock LLM의 답이기도 하다)
    keys: Tuple[str, ...]         # 답에 꼭 있어야 하는 최상위 키
    score: Callable[[dict, Any], Dict[str, float]]
    tags: Dict[str, Any] = field(default_factory=dict)   # px, depth, n, chars, sheet_type
    meta: Dict[str, Any] = field(default_factory=dict)   # 요청 meta에 더할 값(agree의 temperature)


# ---- 채점 -------------------------------------------------------------------------------------
def _num_eq(a: Any, b: Any, tol: float = 1e-6) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_num_eq(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_num_eq(x, y, tol) for x, y in zip(a, b))
    return a == b


def score_json(ans: dict, truth: dict) -> Dict[str, float]:
    ok = ans.get("tool") == truth["tool"] and _num_eq(ans.get("args"), truth["args"])
    return {"exact": float(ok), "has_why": float(isinstance(ans.get("why"), str))}


def score_sheet(ans: dict, truth: dict) -> Dict[str, float]:
    return {"acc": float(ans.get("sheet_type") == truth["sheet_type"])}


def iou(a: List[float], b: List[float]) -> float:
    try:
        ax0, ay0, ax1, ay1 = (float(v) for v in a)
        bx0, by0, bx1, by1 = (float(v) for v in b)
    except (TypeError, ValueError):
        return 0.0
    ax0, ax1 = min(ax0, ax1), max(ax0, ax1)
    ay0, ay1 = min(ay0, ay1), max(ay0, ay1)
    iw = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / union if union > 0 else 0.0


def match_boxes(pred: List[dict], truth: List[dict]) -> List[Tuple[int, int, float]]:
    """IoU 큰 쌍부터 하나씩 짝짓는다. (정답 번호, 답 번호, IoU)"""
    pairs = sorted(((iou(p.get("box"), t["box"]), ti, pi) for ti, t in enumerate(truth)
                    for pi, p in enumerate(pred) if isinstance(p, dict)), reverse=True)
    used_t, used_p, out = set(), set(), []
    for v, ti, pi in pairs:
        if v <= 0 or ti in used_t or pi in used_p:
            continue
        used_t.add(ti)
        used_p.add(pi)
        out.append((ti, pi, v))
    return out


def score_views(ans: dict, truth: dict) -> Dict[str, float]:
    pred = ans.get("views") if isinstance(ans.get("views"), list) else []
    t = truth["views"]
    m = match_boxes(pred, t)
    per = [0.0] * len(t)
    kind_ok = 0
    for ti, pi, v in m:
        per[ti] = v
        kind_ok += pred[pi].get("kind") == t[ti]["kind"] and v >= 0.3
    return {"count_ok": float(len(pred) == len(t)), "iou_median": statistics.median(per) if per else 0.0,
            "iou_min": min(per) if per else 0.0, "kind_acc": kind_ok / len(t) if t else 0.0}


def _val_match(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.5, 0.005 * abs(b))


def score_dims(ans: dict, truth: dict) -> Dict[str, float]:
    pred = []
    for v in ans.get("values") or []:
        try:
            pred.append(float(v))
        except (TypeError, ValueError):
            continue
    left = list(truth["values"])
    hit = 0
    for p in pred:
        for i, t in enumerate(left):
            if _val_match(p, t):
                hit += 1
                left.pop(i)
                break
    n_t = len(truth["values"])
    return {"recall": hit / n_t if n_t else 1.0, "precision": hit / len(pred) if pred else (1.0 if not n_t else 0.0)}


def score_images(ans: dict, truth: dict) -> Dict[str, float]:
    got = ans.get("sheet_types") if isinstance(ans.get("sheet_types"), list) else []
    t = truth["sheet_types"]
    each = sum(1 for a, b in zip(got, t) if a == b) / len(t)
    return {"all_ok": float(got == t), "each": each}


def score_context(ans: dict, truth: dict) -> Dict[str, float]:
    return {"ok": float(str(ans.get("code", "")).strip().upper() == truth["code"])}


# ---- 그림 --------------------------------------------------------------------------------------
def _lim(ir, region=None, margin: float = 0.05) -> Tuple[float, float, float, float]:
    """render_ir과 같은 화면 범위(도면 좌표)."""
    ext = region or ir.sheet.extents or (0.0, 0.0, 1.0, 1.0)
    w, h = max(ext[2] - ext[0], 1e-6), max(ext[3] - ext[1], 1e-6)
    return ext[0] - w * margin, ext[1] - h * margin, ext[2] + w * margin, ext[3] + h * margin


def norm_box(b, lim) -> List[float]:
    """도면 좌표 상자 → 그림 비율 상자(왼쪽 위 원점)."""
    W, H = lim[2] - lim[0], lim[3] - lim[1]
    return [round((b[0] - lim[0]) / W, 4), round((lim[3] - b[3]) / H, 4),
            round((b[2] - lim[0]) / W, 4), round((lim[3] - b[1]) / H, 4)]


def png(ir, px: int, region=None) -> bytes:
    from ..io.render import render_ir
    with tempfile.TemporaryDirectory() as d:
        return Path(render_ir(ir, Path(d) / "p.png", region=region, px=px)).read_bytes()


# ---- 사례 만들기 --------------------------------------------------------------------------------
@dataclass
class Sheet:
    sid: str          # 사례 id 조각
    stype: str
    ir: Any
    views: List[dict]   # S02 정답(도면 좌표)


def _json_cases(n_per_depth: int) -> List[Case]:
    rng = random.Random("probe-json")
    out = []
    for depth in (1, 2, 3):
        for k in range(n_per_depth):
            if depth == 1:
                if k % 2 == 0:
                    a = {"x0": round(rng.uniform(0, 0.4), 2), "y0": round(rng.uniform(0, 0.4), 2),
                         "x1": round(rng.uniform(0.5, 1), 2), "y1": round(rng.uniform(0.5, 1), 2),
                         "px": rng.choice([768, 1024, 1600])}
                    t = {"tool": "look", "args": a}
                    task = (f"도구 look으로 그림 영역 왼쪽 {a['x0']}, 위 {a['y0']}, 오른쪽 {a['x1']}, 아래 {a['y1']}을 "
                            f"{a['px']}픽셀로 확대해 보세요. 인자 모양: "
                            '{"x0": 수, "y0": 수, "x1": 수, "y1": 수, "px": 정수}')
                else:
                    a = {"sheet": f"S{rng.randint(1, 9)}", "type": rng.choice(SHEET_TYPES), "unit": rng.choice(["mm", "inch"])}
                    t = {"tool": "set_sheet", "args": a}
                    task = (f"도구 set_sheet로 도면 {a['sheet']}의 종류를 {a['type']}, 단위를 {a['unit']}로 정하세요. "
                            '인자 모양: {"sheet": 글자, "type": 글자, "unit": 글자}')
            elif depth == 2:
                views = []
                for kind in rng.sample(["front", "top", "side_right"], rng.randint(2, 3)):
                    x0, y0 = round(rng.uniform(0, 0.5), 2), round(rng.uniform(0, 0.5), 2)
                    views.append({"kind": kind, "box": [x0, y0, round(x0 + rng.uniform(0.1, 0.45), 2),
                                                        round(y0 + rng.uniform(0.1, 0.45), 2)]})
                a = {"sheet": f"S{rng.randint(1, 9)}", "views": views}
                t = {"tool": "set_views", "args": a}
                desc = "; ".join(f"{v['kind']} 상자 {v['box']}" for v in views)
                task = (f"도구 set_views로 도면 {a['sheet']}의 뷰를 이 순서대로 정하세요: {desc}. "
                        '인자 모양: {"sheet": 글자, "views": [{"kind": 글자, "box": [x0, y0, x1, y1]}, ...]}')
            else:
                L, W = float(rng.randint(8, 30) * 10), float(rng.randint(4, 12) * 10)
                holes = [{"center": [round(rng.uniform(10, L - 10), 1), round(rng.uniform(10, W - 10), 1)],
                          "r": float(rng.choice([4, 5, 6]))} for _ in range(rng.randint(1, 3))]
                a = {"unit": f"U{rng.randint(1, 20):02d}",
                     "shape": {"kind": "extrude", "plane": rng.choice(["xy", "xz", "yz"]),
                               "profile": {"points": [[0.0, 0.0], [L, 0.0], [L, W], [0.0, W]], "holes": holes},
                               "depth": float(rng.randint(2, 30))}}
                t = {"tool": "set_shape", "args": a}
                hd = ", ".join(f"중심 {h['center']} 반지름 {h['r']}" for h in holes)
                task = (f"도구 set_shape로 유닛 {a['unit']}의 형상을 정하세요: 종류 extrude, 평면 {a['shape']['plane']}, "
                        f"외곽 점 {a['shape']['profile']['points']}, 구멍 [{hd}], 두께 {a['shape']['depth']}. "
                        '인자 모양: {"unit": 글자, "shape": {"kind": 글자, "plane": 글자, "profile": {"points": [[x, y], ...], '
                        '"holes": [{"center": [x, y], "r": 수}, ...]}, "depth": 수}}')
            t = {**t, "why": "probe"}
            msgs = [Message("system", AGENT_SYSTEM), Message("user", task)]
            out.append(Case("json", f"json:d{depth}:{k:02d}", msgs, t, ("tool", "args"), score_json, {"depth": depth}))
    return out


def _sheet_case(sh: Sheet) -> Case:
    text = (SHEET_DEF + "\n\n그림의 도면 종류를 고르세요. 형식: {\"sheet_type\": \"ga|assembly|part|layout|excluded\"}")
    msgs = [Message("system", SYSTEM), Message("user", text, [png(sh.ir, SHEET_PX)])]
    return Case("sheet_type", f"sheet:{sh.sid}", msgs, {"sheet_type": sh.stype}, ("sheet_type",), score_sheet,
                {"sheet_type": sh.stype})


def _views_case(sh: Sheet, px: int) -> Case:
    lim = _lim(sh.ir)
    truth = {"views": [{"kind": v["kind"], "box": norm_box(v["bbox"], lim)} for v in sh.views]}
    text = ("그림은 기계 도면 1장입니다. 투상 뷰(정면·평면·측면 등 같은 물체를 다른 방향에서 그린 그림)를 모두 찾으세요. "
            "치수선·글자·표제란·도곽은 뷰 상자에 넣지 않습니다. 상자는 그림 너비·높이에 대한 비율 0~1, "
            "왼쪽 위가 [0, 0]입니다. kind는 " + "·".join(VIEW_KINDS) + " 중 하나.\n"
            '형식: {"views": [{"kind": "front", "box": [x0, y0, x1, y1]}, ...]}')
    msgs = [Message("system", SYSTEM), Message("user", text, [png(sh.ir, px)])]
    return Case("views", f"views:{sh.sid}@{px}", msgs, truth, ("views",), score_views, {"px": px})


def _dims_case(sh: Sheet, view: dict) -> Optional[Case]:
    vb = view["bbox"]
    pad = 0.02 * max(vb[2] - vb[0], vb[3] - vb[1])
    near = [d for d in sh.ir.dimensions if d.measurement is not None and d.defpoints and any(
        vb[0] - pad <= p[0] <= vb[2] + pad and vb[1] - pad <= p[1] <= vb[3] + pad for p in d.defpoints)]
    if not near:
        return None
    xs = [vb[0], vb[2]] + [p[0] for d in near for p in d.defpoints]
    ys = [vb[1], vb[3]] + [p[1] for d in near for p in d.defpoints]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    crop = (min(xs) - 0.12 * w, min(ys) - 0.12 * h, max(xs) + 0.12 * w, max(ys) + 0.12 * h)
    inside = [d for d in sh.ir.dimensions if d.measurement is not None and d.defpoints and all(
        crop[0] <= p[0] <= crop[2] and crop[1] <= p[1] <= crop[3] for p in d.defpoints)]
    truth = {"values": sorted(round(float(d.measurement), 2) for d in inside)}
    text = ("그림은 기계 도면의 한 부분입니다. 보이는 치수 숫자를 모두 읽으세요. 단위·공차·Ø·R 기호는 빼고 숫자만, "
            '같은 숫자가 두 번 보이면 두 번 씁니다. 형식: {"values": [숫자, ...]}')
    msgs = [Message("system", SYSTEM), Message("user", text, [png(sh.ir, DIMS_PX, region=crop)])]
    return Case("dims", f"dims:{sh.sid}:{view['view_id']}", msgs, truth, ("values",), score_dims, {"n": len(inside)})


def _images_case(sheets: List[Sheet], n: int) -> Case:
    pick = sheets[:n]
    text = (SHEET_DEF + f"\n\n그림 {n}장이 순서대로 붙어 있습니다. 각 그림의 도면 종류를 순서대로 고르세요. "
            '형식: {"sheet_types": ["...", ...]}')
    msgs = [Message("system", SYSTEM), Message("user", text, [png(s.ir, SHEET_PX) for s in pick])]
    return Case("images", f"images:{n}", msgs, {"sheet_types": [s.stype for s in pick]}, ("sheet_types",),
                score_images, {"n": n})


def _context_case(chars: int) -> Case:
    rng = random.Random(f"probe-ctx-{chars}")
    code = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(2)) + str(rng.randint(10, 99)) + "-" + \
        str(rng.randint(1000, 9999))
    items: List[str] = []
    total = 0
    i = 0
    while total < chars - 200:
        x, y = rng.randint(0, 4000), rng.randint(0, 3000)
        e = {"id": f"E{i:05d}", "kind": rng.choice(["LINE", "ARC", "CIRCLE", "LWPOLYLINE"]),
             "layer": rng.choice(["OUTLINE", "CENTER", "HIDDEN", "DIM"]),
             "p": [[x, y], [x + rng.randint(-500, 500), y + rng.randint(-500, 500)]]}
        s = json.dumps(e, separators=(",", ":"))
        items.append(s)
        total += len(s) + 1
        i += 1
    needle = json.dumps({"id": "E_NOTE", "kind": "TEXT", "layer": "TEXT", "note": f"검사 코드 {code}"},
                        ensure_ascii=False, separators=(",", ":"))
    items.insert(int(len(items) * 0.6), needle)
    payload = "[" + ",".join(items) + "]"
    text = ("아래는 도면 엔티티 목록(JSON)입니다.\n" + payload + "\n\n질문: kind가 TEXT이고 note가 있는 항목의 검사 코드"
            '(AB12-3456 같은 모양)를 답하세요. 형식: {"code": "..."}')
    msgs = [Message("system", SYSTEM), Message("user", text)]
    return Case("context", f"context:{chars}", msgs, {"code": code}, ("code",), score_context, {"chars": chars})


@dataclass
class FlowSheet:
    """워크플로우 항목(pick·agree)용 mock 단품 한 장: 정답 영역으로 만든 번호 목록과 정답 계획(번호)."""
    sid: str
    ir: Any
    idx: Any
    plan: dict


def score_pick(ans: dict, truth: dict) -> Dict[str, float]:
    a = ans.get("answers") if isinstance(ans.get("answers"), dict) else {}
    t = truth["answers"]
    ok = [str(a.get(k, "")).strip().upper() == v for k, v in t.items()]
    return {"acc": sum(ok) / max(1, len(ok)), "n_q": len(ok)}


def _pick_cases(fs: FlowSheet, px: int) -> List[Case]:
    """뷰마다 그림 1장(목록 없음): 가장 바깥 윤곽 L, 가장 큰 원 C(중심선 원 제외). 그림의 번호만 보고 고른다."""
    from ..flow.llm_plan import _main_loop
    from ..flow.look import zoom_image
    out = []
    for vname, reg in sorted(fs.idx.views().items()):
        qs, truth = [], {}
        lp = _main_loop(fs.idx, vname)
        if lp is not None:
            truth["q1"] = lp.id
            qs.append("q1: 가장 바깥 외곽 윤곽(둘러싼 넓이가 가장 큰 L)의 번호")
        cs = [c for c in fs.idx.circles if c.region == reg.id and c.role != "center"]
        if cs:
            big = max(cs, key=lambda c: c.r)
            if sum(1 for c in cs if abs(c.r - big.r) < 1e-6) == 1:
                truth["q2"] = big.id
                qs.append("q2: 지름이 가장 큰 원 C의 번호(중심선 원 제외)")
        if not truth:
            continue
        text = ("그림은 기계 도면 뷰 하나이고 윤곽 L·원 C·치수 D 번호가 붙어 있습니다. 그림의 번호만 보고 답하세요.\n"
                + "\n".join(qs) + '\n형식: {"answers": {"q1": "L3", "q2": "C2"}} (모르면 빈 글자)')
        msgs = [Message("system", SYSTEM), Message("user", text, [zoom_image(fs.ir, fs.idx, reg.id, px=px)])]
        out.append(Case("pick", f"pick:{fs.sid}:{vname}@{px}", msgs, {"answers": truth}, ("answers",), score_pick,
                        {"px": px}))
    return out


def plan_signature(plan: dict) -> str:
    """계획 비교용 짧은 코드(형상 종류·축·윤곽·특징). 반출 검사 글자만 쓴다."""
    try:
        p = plan["parts"][0]
        b = p.get("base") or {}
        feats = sorted(f"{f.get('kind')}{len(f.get('circles') or [])}" for f in p.get("features") or [])
        sig = f"{b.get('kind')}:{b.get('axis') or '-'}:{b.get('outline') or '-'}:{'+'.join(feats) or '-'}"
    except (KeyError, IndexError, TypeError, AttributeError):
        return "invalid"
    sig = re.sub(r"[^A-Za-z0-9_.:+\-]", "", sig)
    return sig[:64] or "invalid"


def _agree_score(idx):
    def score(ans: dict, truth: dict) -> Dict[str, Any]:
        from ..flow.llm_plan import evaluate
        from ..flow.plan import check_plan
        valid = not check_plan(ans, idx)
        kind = ((ans.get("parts") or [{}])[0].get("base") or {}).get("kind") if valid else None
        tkind = truth["parts"][0]["base"]["kind"]
        ev = evaluate(ans, idx) if valid else {"ok": False}
        return {"valid": float(valid), "kind_ok": float(kind == tkind),
                "pass": float(bool(ev.get("ok") and ev.get("verify", {}).get("pass"))),
                "sig": plan_signature(ans) if valid else "invalid"}
    return score


def _agree_cases(fs: FlowSheet) -> List[Case]:
    """워크플로우 S2 요청을 그대로(같은 system·목록·그림) 온도별 3회. 표본마다 사례 id가 달라 교환 답을 재사용하지 않는다."""
    from ..flow.llm_plan import S2_SYSTEM, plan_images, plan_user
    msgs = [Message("system", S2_SYSTEM), Message("user", plan_user(fs.idx), plan_images(fs.ir, fs.idx))]
    sc = _agree_score(fs.idx)
    return [Case("agree", f"agree:{fs.sid}@t{t}-s{k}", msgs, fs.plan, ("parts",), sc,
                 {"sheet": fs.sid, "temp": t, "sample": k}, {"temperature": t})
            for t in AGREE_TEMPS for k in range(1, AGREE_SAMPLES + 1)]


def build_cases(work: Path, quick: bool = False, items: Iterable[str] = ITEMS,
                sheets_fn: Optional[Callable[[Path], List[Sheet]]] = None,
                flow_fn: Optional[Callable[[Path, bool], List[FlowSheet]]] = None) -> List[Case]:
    """sheets_fn(work) = 정답 붙은 도면 목록(mock.probe_sheets.make_sheets), flow_fn(work, quick) = 단품 목록
    (mock.probe_sheets.make_flow_sheets). eqtwin은 mock을 import하지 않는다."""
    items = set(items)
    cases: List[Case] = []
    if "json" in items:
        cases += _json_cases(2 if quick else 7)
    need_sheets = items & {"sheet_type", "views", "dims", "images"}
    if need_sheets and sheets_fn is None:
        raise ValueError("그림 항목에는 sheets_fn(정답 붙은 도면 목록)이 필요함")
    sheets = sheets_fn(work) if need_sheets else []
    if "sheet_type" in items:
        pick = sheets if not quick else [s for s in sheets if s.sid.split(":")[0] in
                                         ("m1_d0_s000", "m4_d0_s000", "layout_s000", "notes_0")][:5]
        cases += [_sheet_case(s) for s in pick]
    with_views = [s for s in sheets if s.views]
    view_set = []
    if with_views:
        view_set = [with_views[0], *[s for s in with_views if s.stype == "ga"][1:2],
                    *[s for s in with_views if s.stype == "part"][:2]]
        if quick:
            view_set = [view_set[0], [s for s in with_views if s.stype == "part"][1]]
    if "views" in items:
        for px in (QUICK_RESOLUTIONS if quick else RESOLUTIONS):
            cases += [_views_case(s, px) for s in view_set]
    if "dims" in items:
        dc = [_dims_case(s, s.views[0]) for s in view_set]
        cases += [c for c in dc if c is not None]
    if "images" in items:
        mixed = []
        for t in ("ga", "part", "layout", "excluded", "assembly"):
            mixed += [s for s in sheets if s.stype == t][:1]
        cases += [_images_case(mixed, n) for n in ((1, 2) if quick else (1, 2, 4))]
    if "context" in items:
        cases += [_context_case(c) for c in (QUICK_CONTEXT_CHARS if quick else CONTEXT_CHARS)]
    if items & {"pick", "agree"}:
        if flow_fn is None:
            raise ValueError("pick·agree 항목에는 flow_fn(정답 붙은 단품 목록)이 필요함")
        fss = flow_fn(work, quick)
        if "pick" in items:
            for px in (QUICK_PICK_PX if quick else PICK_PX):
                for fs in fss:
                    cases += _pick_cases(fs, px)
        if "agree" in items:
            for fs in fss:
                cases += _agree_cases(fs)
    if "usage" in items and not cases:
        cases += _json_cases(1)[:1]   # usage만 고르면 호출 하나로 키만 본다
    return cases


# ---- 실행 --------------------------------------------------------------------------------------
def unwrap(obj: Any) -> Any:
    """기존 약속 봉투({"output": ..., "confidence", "evidence"})로 답했으면 안쪽을 꺼낸다."""
    if isinstance(obj, dict) and "output" in obj and set(obj) <= {"output", "confidence", "evidence"}:
        return obj["output"]
    return obj


def error_code(e: Exception) -> str:
    s = str(e)
    m = re.search(r"HTTP (\d{3})", s)
    if m:
        return f"http_{m.group(1)}"
    low = s.lower()
    if "timeout" in low or "timed out" in low:
        return "timeout"
    if "replay" in low:
        return "replay_miss"
    if "connect" in low:
        return "connect"
    return "other"


def ask(client, case: Case, retries: int) -> Dict[str, Any]:
    msgs = list(case.messages)
    secs: List[float] = []
    usages: List[dict] = []
    row: Dict[str, Any] = {"item": case.item, "case": case.cid, **case.tags, "first_ok": False, "final_ok": False,
                           "attempts": 0, "error": None}
    for attempt in range(retries + 1):
        req = LLMRequest(msgs, meta={"site_id": f"probe:{case.item}", "scope_id": case.cid, "attempt": attempt,
                                     **case.meta})
        try:
            res = client.complete(req)
        except LLMError as e:
            row["error"] = error_code(e)
            break
        row["attempts"] = attempt + 1
        secs.append(float(res.seconds or 0.0))
        usages.append(dict(res.usage or {}))
        obj, err = extract_json(res.text)
        obj = unwrap(obj)
        if err is None and not isinstance(obj, dict):
            err = "최상위가 JSON 객체가 아님"
        if err is None:
            missing = [k for k in case.keys if k not in obj]
            if missing:
                err = "키 없음: " + ", ".join(missing)
        if err is None:
            row["first_ok"] = attempt == 0
            row["final_ok"] = True
            row.update({k: (round(float(v), 4) if isinstance(v, (int, float)) else v)
                        for k, v in case.score(obj, case.truth).items()})
            break
        msgs = msgs + [Message("assistant", res.text or ""),
                       Message("user", RETRY.format(err=err, keys=", ".join(case.keys)))]
    row["sec"] = round(sum(secs), 3)
    row["calls"] = len(secs)
    row["_secs"] = secs
    row["_usage"] = usages
    tin = [_tok(u, "prompt_tokens", "input_tokens") for u in usages]
    tout = [_tok(u, "completion_tokens", "output_tokens") for u in usages]
    row["tok_in"] = sum(tin) if tin and all(x is not None for x in tin) else None
    row["tok_out"] = sum(tout) if tout and all(x is not None for x in tout) else None
    return row


def _tok(u: dict, *keys: str) -> Optional[int]:
    for k in keys:
        if isinstance(u.get(k), (int, float)) and not isinstance(u.get(k), bool):
            return int(u[k])
    return None


def _mean(xs: List[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 4) if xs else None


def _pct(xs: List[float], q: float) -> Optional[float]:
    if not xs:
        return None
    s = sorted(xs)
    k = min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))
    return round(s[k], 3)


def summarize(rows: List[dict]) -> Dict[str, Any]:
    by: Dict[str, List[dict]] = {}
    for r in rows:
        by.setdefault(r["item"], []).append(r)
    out: Dict[str, Any] = {}

    def base(rs):
        return {"n": len(rs), "first_pass": _mean([float(r["first_ok"]) for r in rs]),
                "after_retry": _mean([float(r["final_ok"]) for r in rs]),
                "errors": sum(1 for r in rs if r["error"])}

    if "json" in by:
        rs = by["json"]
        d = base(rs)
        d["exact"] = _mean([r.get("exact", 0.0) for r in rs])
        d["by_depth"] = {str(k): {**base(g), "exact": _mean([r.get("exact", 0.0) for r in g])}
                         for k in (1, 2, 3) for g in [[r for r in rs if r["depth"] == k]] if g}
        out["json"] = d
    if "sheet_type" in by:
        rs = by["sheet_type"]
        d = base(rs)
        d["acc"] = _mean([r.get("acc", 0.0) for r in rs])
        d["by_type"] = {t: _mean([r.get("acc", 0.0) for r in rs if r["sheet_type"] == t])
                        for t in SHEET_TYPES if any(r["sheet_type"] == t for r in rs)}
        out["sheet_type"] = d
    if "views" in by:
        rs = by["views"]
        d = base(rs)
        d["by_px"] = {}
        for px in sorted({r["px"] for r in rs}):
            g = [r for r in rs if r["px"] == px]
            ious = [r.get("iou_median", 0.0) for r in g]
            d["by_px"][str(px)] = {"n": len(g), "count_acc": _mean([r.get("count_ok", 0.0) for r in g]),
                                   "iou_median": round(statistics.median(ious), 4),
                                   "iou_min": round(min(r.get("iou_min", 0.0) for r in g), 4),
                                   "kind_acc": _mean([r.get("kind_acc", 0.0) for r in g]),
                                   "sec_mean": _mean([r["sec"] for r in g]), "errors": sum(1 for r in g if r["error"])}
        out["views"] = d
    if "dims" in by:
        rs = by["dims"]
        d = base(rs)
        d.update(recall=_mean([r.get("recall", 0.0) for r in rs]), precision=_mean([r.get("precision", 0.0) for r in rs]),
                 n_values=sum(r["n"] for r in rs))
        out["dims"] = d
    if "images" in by:
        rs = by["images"]
        d = base(rs)
        d["by_n"] = {str(r["n"]): {"all_ok": r.get("all_ok", 0.0), "each": r.get("each", 0.0), "sec": r["sec"],
                                   "error": r["error"]} for r in rs}
        out["images"] = d
    if "context" in by:
        rs = by["context"]
        d = base(rs)
        d["by_chars"] = {str(r["chars"]): {"ok": bool(r.get("ok", 0.0) >= 1.0), "sec": r["sec"], "error": r["error"]}
                         for r in rs}
        d["max_ok_chars"] = contiguous_max({r["chars"]: r.get("ok", 0.0) >= 1.0 for r in rs})
        d["max_any_ok_chars"] = max([r["chars"] for r in rs if r.get("ok", 0.0) >= 1.0], default=0)
        out["context"] = d
    if "pick" in by:
        rs = by["pick"]
        d = base(rs)
        d["acc"] = _mean([r.get("acc", 0.0) for r in rs])
        d["by_px"] = {str(px): {"n": len(g), "acc": _mean([r.get("acc", 0.0) for r in g]),
                                "errors": sum(1 for r in g if r["error"])}
                      for px in sorted({r["px"] for r in rs}) for g in [[r for r in rs if r["px"] == px]]}
        out["pick"] = d
    if "agree" in by:
        rs = by["agree"]
        d = base(rs)
        d["by_temp"] = {}
        for t in sorted({r["temp"] for r in rs}):
            g = [r for r in rs if r["temp"] == t]
            sheets = sorted({r["sheet"] for r in g})
            same = [float(len({r.get("sig", "invalid") for r in g if r["sheet"] == sh}) == 1) for sh in sheets]
            d["by_temp"][str(t)] = {"n": len(g), "sheets": len(sheets), "agree": _mean(same),
                                    "valid": _mean([r.get("valid", 0.0) for r in g]),
                                    "kind_ok": _mean([r.get("kind_ok", 0.0) for r in g]),
                                    "pass": _mean([r.get("pass", 0.0) for r in g]),
                                    "errors": sum(1 for r in g if r["error"])}
        out["agree"] = d
    us = [u for r in rows for u in r["_usage"]]
    keys = sorted({str(k) for u in us for k in u if _SAFE.match(str(k))})
    out["usage"] = {"n_calls": len(us),
                    "with_tokens": _mean([float(_tok(u, "prompt_tokens", "input_tokens") is not None
                                                and _tok(u, "completion_tokens", "output_tokens") is not None)
                                          for u in us]),
                    "keys": keys[:20],
                    "in_tokens": sum(r["tok_in"] or 0 for r in rows), "out_tokens": sum(r["tok_out"] or 0 for r in rows)}
    secs = [s for r in rows for s in r["_secs"]]
    errs: Dict[str, int] = {}
    for r in rows:
        if r["error"]:
            errs[r["error"]] = errs.get(r["error"], 0) + 1
    out["latency"] = {"n_calls": len(secs), "p50": _pct(secs, 0.5), "p90": _pct(secs, 0.9),
                      "max": round(max(secs), 3) if secs else None, "errors": errs}
    return out


# ---- 권장 설정 ---------------------------------------------------------------------------------
DEFAULT_AGENT = {"image_px": 1600, "max_images": 2, "context_chars": 60000, "format_retries": 2, "args_depth": 3,
                 "max_steps": 80, "max_minutes": 30, "vision": "mid", "dims_from": "entities"}


def contiguous_max(ok_by_size: Dict[int, bool]) -> int:
    """작은 것부터 연달아 성공한 가장 큰 값(중간에 한 번 실패하면 거기서 멈춘다). 하나도 없으면 0."""
    best = 0
    for k in sorted(ok_by_size):
        if not ok_by_size[k]:
            break
        best = k
    return best


def recommend(items: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """(agent 설정 값, 값마다 근거 한 줄). 잰 항목이 없으면 기본값을 그대로 둔다."""
    rec = dict(DEFAULT_AGENT)
    why = {k: "측정 안 함(기본값)" for k in rec}
    j = items.get("json")
    if j:
        fp, ar = j["first_pass"] or 0.0, j["after_retry"] or 0.0
        rec["format_retries"] = 1 if fp >= 0.95 else (2 if ar >= 0.95 else 3)
        why["format_retries"] = f"json 첫 답 해석률 {fp}, 재요청 후 {ar}"
        rec["args_depth"] = contiguous_max({int(k): (v["exact"] or 0) >= 0.9 for k, v in j["by_depth"].items()}) or 1
        why["args_depth"] = "깊이별 값 정확도 " + ", ".join(f"{k}:{v['exact']}" for k, v in j["by_depth"].items())
    v = items.get("views")
    if v and v["by_px"]:
        best = max(v["by_px"].items(), key=lambda kv: (kv[1]["iou_median"], kv[1]["count_acc"] or 0,
                                                       kv[1]["kind_acc"] or 0, kv[1]["iou_min"], -int(kv[0])))
        rec["image_px"] = int(best[0])
        why["image_px"] = "해상도별 뷰 IoU 중앙값 " + ", ".join(f"{k}:{x['iou_median']}" for k, x in v["by_px"].items())
    im = items.get("images")
    if im:
        rec["max_images"] = contiguous_max({int(n): x["all_ok"] >= 1.0 for n, x in im["by_n"].items()}) or 1
        why["max_images"] = "장 수별 전부 맞힘 " + ", ".join(f"{n}:{x['all_ok']}" for n, x in im["by_n"].items())
    c = items.get("context")
    if c:
        m = c["max_ok_chars"]
        rec["context_chars"] = max(8000, min(400000, int(m * 0.7) // 1000 * 1000)) if m else 8000
        why["context_chars"] = f"작은 것부터 연달아 성공한 최대 입력 {m}자의 70%"
    lat = items.get("latency") or {}
    if lat.get("p90"):
        rec["max_minutes"] = int(min(120, max(5, math.ceil(lat["p90"] * rec["max_steps"] * 1.3 / 60))))
        why["max_minutes"] = f"응답 p90 {lat['p90']}초 × 단계 {rec['max_steps']} × 1.3"
    st = items.get("sheet_type")
    if st and v and v["by_px"]:
        iou_best = max(x["iou_median"] for x in v["by_px"].values())
        acc = st["acc"] or 0.0
        rec["vision"] = "strong" if (acc >= 0.8 and iou_best >= 0.6) else ("weak" if (acc < 0.6 or iou_best < 0.3) else "mid")
        why["vision"] = f"도면 종류 정확도 {acc}, 뷰 IoU 최고 {iou_best}"
    d = items.get("dims")
    if d:
        rec["dims_from"] = "image" if (d["recall"] or 0) >= 0.8 and (d["precision"] or 0) >= 0.8 else "entities"
        why["dims_from"] = f"치수 읽기 재현율 {d['recall']}, 정밀도 {d['precision']}"
    return rec, why


DEFAULT_FLOW = {"region_px": 1600, "zoom_px": 1024, "max_images": 3, "max_calls": 4, "temperature": 0.0}


def recommend_flow(items: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """워크플로우(config flow 절 + llm 온도) 권장값과 근거. 잰 항목이 없으면 기본값(밖 G2를 통과한 값)."""
    rec = dict(DEFAULT_FLOW)
    why = {k: "측정 안 함(기본값)" for k in rec}
    v = items.get("views")
    if v and v["by_px"]:
        best = max(v["by_px"].items(), key=lambda kv: (kv[1]["iou_median"], kv[1]["kind_acc"] or 0,
                                                       int(kv[0]) == DEFAULT_FLOW["region_px"], -int(kv[0])))
        rec["region_px"] = int(best[0])
        why["region_px"] = "S1 전체 도면: 해상도별 뷰 IoU 중앙값 " + ", ".join(f"{k}:{x['iou_median']}" for k, x in v["by_px"].items())
    pk = items.get("pick")
    if pk and pk["by_px"]:
        best = max(pk["by_px"].items(), key=lambda kv: (kv[1]["acc"] or 0, int(kv[0]) == DEFAULT_FLOW["zoom_px"],
                                                        -int(kv[0])))
        rec["zoom_px"] = int(best[0])
        why["zoom_px"] = "S2 뷰 그림: 해상도별 번호 고르기 정확도 " + ", ".join(f"{k}:{x['acc']}" for k, x in pk["by_px"].items())
    im = items.get("images")
    if im:
        ok = {int(n): x["all_ok"] >= 1.0 for n, x in im["by_n"].items()}
        m = contiguous_max(ok)
        rec["max_images"] = 3 if m and m == max(ok) else min(3, m or 1)   # 잰 장 수까지 다 맞으면 기본 3 유지
        why["max_images"] = "장 수별 전부 맞힘(상한 3) " + ", ".join(f"{n}:{x['all_ok']}" for n, x in im["by_n"].items())
    ag = items.get("agree")
    if ag and ag["by_temp"]:
        best = max(ag["by_temp"].items(), key=lambda kv: ((kv[1]["pass"] or 0), (kv[1]["agree"] or 0), -float(kv[0])))
        rec["temperature"] = float(best[0])
        why["temperature"] = "온도별 검증 통과·일치 " + ", ".join(f"{k}:{x['pass']}/{x['agree']}" for k, x in ag["by_temp"].items())
        p = (ag["by_temp"].get(str(rec["temperature"])) or {}).get("valid") or 0
        if p < 0.9:
            rec["max_calls"] = 4
            why["max_calls"] = f"S2 형식 맞음 {p} < 0.9: 재요청·M6 여유를 위해 4 유지"
        else:
            why["max_calls"] = f"S2 형식 맞음 {p}: 정상 2회, 상한 4 유지"
    return rec, why


def recommend_yaml(rec: Dict[str, Any], why: Dict[str, str], flow: Optional[Dict[str, Any]] = None,
                   flow_why: Optional[Dict[str, str]] = None) -> str:
    lines = [f"# llm-probe 권장 설정 ({PROBE_FORMAT}). config/inhouse.yaml에 이 agent 절을 붙여 넣는다.",
             "# vision: strong이면 그림 판단을 먼저, weak이면 규칙 의견·엔티티 목록을 먼저 쓴다.",
             "# dims_from: image면 그림에서 읽은 치수도 쓰고, entities면 DXF 치수 목록만 쓴다.", "agent:"]
    for k, v in rec.items():
        lines.append(f"  {k}: {v}    # {why.get(k, '')}")
    if flow:
        lines += ["# 워크플로우(문서 08). temperature는 llm.openai.temperature로 들어간다(inhouse 명령이 자동으로 넣음).",
                  "flow:"]
        for k, v in flow.items():
            if k != "temperature":
                lines.append(f"  {k}: {v}    # {(flow_why or {}).get(k, '')}")
        lines += ["llm:", "  openai:", f"    temperature: {flow.get('temperature', 0.0)}    # {(flow_why or {}).get('temperature', '')}"]
    return "\n".join(lines) + "\n"


# ---- 반출 검사 ---------------------------------------------------------------------------------
_SAFE = re.compile(r"^[A-Za-z0-9_.:/@+\-]{0,64}$")


def check_exportable(obj: Any, path: str = "$") -> List[str]:
    """숫자·참거짓·null과 짧은 코드 글자만 허용. 문장·도면 글자·모델 이름이 끼면 목록으로 돌려준다."""
    bad: List[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not _SAFE.match(str(k)):
                bad.append(f"{path}.<key>")
            bad += check_exportable(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad += check_exportable(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        if not _SAFE.match(obj):
            bad.append(path)
    elif obj is not None and not isinstance(obj, (int, float, bool)):
        bad.append(path)
    return bad


def run_probe(client, cases: List[Case], out: Path, quick: bool = False, retries: int = 2,
              client_kind: str = "", version: str = "", log: Callable[[str], None] = print) -> Dict[str, Any]:
    """사례를 차례로 묻고 probe.json·probe_recommend.yaml을 쓴다. mock이면 client의 정답은 oracle_for(cases)."""
    out.mkdir(parents=True, exist_ok=True)
    log(f"llm-probe: 사례 {len(cases)}건 ({', '.join(sorted({c.item for c in cases}))})")
    rows = []
    for i, c in enumerate(cases, 1):
        r = ask(client, c, retries)
        rows.append(r)
        mark = "ERR " + r["error"] if r["error"] else ("OK" if r["final_ok"] else "FMT")
        tok = (f"입력 {r['tok_in']} 출력 {r['tok_out']} 토큰" if r["tok_in"] is not None else "토큰 usage 없음")
        log(f"  [{i:>3}/{len(cases)}] {c.cid:<44} {mark:<12} {r['sec']:>7.2f}s 호출 {r['calls']} {tok}")
    items_sum = summarize(rows)
    rec, _why = recommend(items_sum)
    frec, fwhy = recommend_flow(items_sum)
    result = {"format": PROBE_FORMAT, "version": version, "client": client_kind, "quick": bool(quick),
              "retries": retries, "items": items_sum, "recommend": rec, "recommend_flow": frec,
              "cases": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]}
    bad = check_exportable(result)
    if bad:
        raise ValueError("probe.json 반출 검사 실패: " + ", ".join(bad[:5]))
    (out / "probe.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "probe_recommend.yaml").write_text(recommend_yaml(rec, _why, frec, fwhy), encoding="utf-8")
    return result


def oracle_for(cases: List[Case]):
    table = {(f"probe:{c.item}", c.cid): c.truth for c in cases}
    return lambda s, sc: table.get((s, sc))


def lines(res: Dict[str, Any]) -> List[str]:
    it = res["items"]
    out = [f"llm-probe {res['format']} client={res['client']} quick={res['quick']}"]
    if "json" in it:
        j = it["json"]
        out.append(f"  json        첫 답 {j['first_pass']} · 재요청 후 {j['after_retry']} · 값 정확 {j['exact']} · 깊이별 "
                   + " ".join(f"{k}:{v['exact']}" for k, v in j["by_depth"].items()))
    if "sheet_type" in it:
        s = it["sheet_type"]
        out.append(f"  sheet_type  정확도 {s['acc']} · " + " ".join(f"{k}:{v}" for k, v in s["by_type"].items()))
    if "views" in it:
        for px, v in it["views"]["by_px"].items():
            out.append(f"  views@{px:<5} 개수 {v['count_acc']} · IoU 중앙 {v['iou_median']} 최소 {v['iou_min']} · "
                       f"종류 {v['kind_acc']} · 평균 {v['sec_mean']}s")
    if "dims" in it:
        d = it["dims"]
        out.append(f"  dims        재현율 {d['recall']} · 정밀도 {d['precision']} (치수 {d['n_values']}개)")
    if "images" in it:
        out.append("  images      " + " ".join(f"{n}장:{v['all_ok']}" for n, v in it["images"]["by_n"].items()))
    if "context" in it:
        c = it["context"]
        out.append("  context     " + " ".join(f"{k}:{'OK' if v['ok'] else (v['error'] or 'X')}"
                                             for k, v in c["by_chars"].items()) + f" · 연달아 성공 최대 {c['max_ok_chars']}자")
    if "pick" in it:
        p = it["pick"]
        out.append(f"  pick        정확도 {p['acc']} · " + " ".join(f"{k}:{v['acc']}" for k, v in p["by_px"].items()))
    if "agree" in it:
        out.append("  agree       " + " · ".join(f"t={k} 일치 {v['agree']} 형식 {v['valid']} 종류 {v['kind_ok']} 통과 {v['pass']}"
                                              for k, v in it["agree"]["by_temp"].items()))
    u = it.get("usage")
    if u:
        out.append(f"  usage       토큰 실측 {u['with_tokens']} (호출 {u['n_calls']}) · 키 {','.join(u['keys']) or '-'}"
                   f" · 입력 {u['in_tokens']} 출력 {u['out_tokens']}")
    lat = it["latency"]
    out.append(f"  latency     호출 {lat['n_calls']} · p50 {lat['p50']}s · p90 {lat['p90']}s · 최대 {lat['max']}s · 오류 {lat['errors']}")
    out.append("  권장: " + ", ".join(f"{k}={v}" for k, v in res["recommend"].items()))
    if res.get("recommend_flow"):
        out.append("  권장 flow: " + ", ".join(f"{k}={v}" for k, v in res["recommend_flow"].items()))
    return out
