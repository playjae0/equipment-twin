"""S2 해석 계획 호출·복구와 S6 조건부 수정(문서 08 6장·7장).

S2: system(어휘·예시 3개) + user(번호 목록) + 뷰 확대 그림 → plan.json
복구: 마지막 JSON 블록 추출 → 형식·참조 검사 → 오류만 짚어 1회 재요청 → 그래도 실패면 M6(코드 후보를 번호로 고르기)
S6: 검증 실패 항목 + 현재 계획 → 수정 계획(최대 2회, 대화 이력 없이 매번 새 요청)
"""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional, Tuple

from ..geom import parts as P
from .index import Index
from .look import ZOOM_PX, item_table, zoom_image
from .plan import BASE_KINDS, check_plan, normalize
from .shapes import ShapeError, build_part
from .verify import verify

S2_SYSTEM = """너는 기계 단품 도면을 3D 형상 계획으로 바꾸는 판독자다. 그림과 목록의 번호(영역 R, 윤곽 L, 원 C, 치수 D)로만 답한다.
숫자 값은 쓰지 않는다. 값은 코드가 번호로 채운다.

좌표축: 정면도 가로=X 세로=Z, 평면도 가로=X 세로=Y, 우측면도 가로=Y 세로=Z.
시선: 정면도=Y, 평면도=Z, 우측면도=X. 축이 X인 회전체는 우측면도에서 원, Z이면 평면도에서 원으로 보인다.

기본형 base.kind와 ref 파라미터(ref는 확실할 때만, 빼면 코드가 뷰에서 잰다):
- box: size_x, size_y, size_z
- cylinder: axis, d, length
- cone: axis, d_base, d_top(뾰족하면 생략), height. 원뿔·원뿔대
- lathe: axis, outline=축을 포함하는 뷰의 외곽 윤곽 L. 계단·경사·홈이 있는 회전체
- prism: axis(=outline 뷰의 시선), outline=외곽 윤곽 L, thickness. 판·브래킷처럼 한 방향으로 민 단면
- hull: 근사 대체 수단. 다른 종류가 안 될 때만
특징 features:
- hole: {"kind":"hole","circles":["C1","C2"],"through":true} 관통 구멍. 원이 보이는 뷰의 시선 방향으로 뚫는다
- bore: {"kind":"bore","ref":{"d":"D2"},"through":true} 회전체 속빔(관). 치수가 없으면 "d":"measure:C2"
- chamfer: {"kind":"chamfer","ref":{"size":"D5"},"at":"start|end"} cylinder·cone 끝 모따기
판독 관례: 숨은선 = 속빔·구멍 경계. 바깥 원과 같은 중심의 안쪽 원 = 속빔 또는 구멍. 중심선 원은 구멍이 아니다.

답은 JSON 하나:
{"parts":[{"name":"..","regions":["R2","R3"],"base":{..},"features":[..],"why":"한 줄"}]}

예 1 원뿔: {"parts":[{"name":"cone","regions":["R2","R3"],"base":{"kind":"cone","axis":"Z","ref":{"d_base":"D1","height":"D2"}},"features":[],"why":"평면도 원, 정면도 삼각형"}]}
예 2 관: {"parts":[{"name":"tube","regions":["R2","R3"],"base":{"kind":"cylinder","axis":"Z","ref":{"d":"D1","length":"D3"}},"features":[{"kind":"bore","ref":{"d":"D2"},"through":true}],"why":"동심원, 정면도 숨은선"}]}
예 3 구멍판: {"parts":[{"name":"plate","regions":["R2","R3"],"base":{"kind":"prism","axis":"Z","outline":"L3","ref":{"thickness":"D4"}},"features":[{"kind":"hole","circles":["C1","C2"],"through":true}],"why":"평면도 윤곽과 구멍 2"}]}"""

S2_USER_TAIL = """위 번호로 이 부품의 계획 JSON을 답하라. 확대가 꼭 필요하면 계획 대신
{"need":{"region":"R2","zoom":[x0,y0,x1,y1]}} (그림 비율, 왼쪽 위 원점)을 한 번만 요청할 수 있다."""

RETRY_HEAD = "직전 답에 아래 오류가 있다. 오류만 고친 계획 JSON 하나를 다시 답하라."

CHOICE_SYSTEM = """너는 기계 단품 도면 판독자다. 코드가 만든 형상 계획 후보 중 도면과 맞는 것 하나를 번호로 고른다.
답은 JSON 하나: {"pick": 1, "why": "한 줄"}"""

FIX_SYSTEM = S2_SYSTEM.split("\n예 1")[0] + """

지금은 수정 단계다. 코드가 계획대로 3D를 만들어 도면과 대조했더니 아래 항목이 맞지 않았다.
항목 뜻: V1 외곽 윤곽 IoU, V2 선(외곽선·숨은선) 재현·정밀, V3 원 대응, V4 치수 재측정, V5 형상 종류 성질.
같은 형식의 수정 계획 JSON 하나만 답한다. 바꿀 것이 없다고 보면 그대로 다시 답한다."""


# ---- 응답 추출 -----------------------------------------------------------------------------------
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Optional[dict]:
    """마지막 JSON 객체. 코드 블록이 있으면 그 안에서."""
    if not text:
        return None
    blocks = _FENCE.findall(text)
    for src in reversed(blocks + [text]):
        obj = _last_object(src)
        if obj is not None:
            return obj
    return None


def _last_object(s: str) -> Optional[dict]:
    dec = json.JSONDecoder()
    best = None
    i = 0
    while True:
        j = s.find("{", i)
        if j < 0:
            break
        try:
            obj, end = dec.raw_decode(s, j)
        except json.JSONDecodeError:
            i = j + 1
            continue
        if isinstance(obj, dict):
            best = obj
        i = end
    return best


# ---- 요청 만들기 ----------------------------------------------------------------------------------
def view_ids(idx: Index) -> List[str]:
    return [r.id for r in idx.regions if r.kind == "view"]


def plan_user(idx: Index) -> str:
    return "번호 목록(그림의 번호와 같다. 좌표는 없음):\n" + item_table(idx) + "\n\n" + S2_USER_TAIL


def plan_images(ir, idx: Index, zoom: Optional[dict] = None, max_images: int = 3,
                px: int = ZOOM_PX) -> List[bytes]:
    ims = [zoom_image(ir, idx, rid, px=px) for rid in view_ids(idx)[:max_images]]
    if zoom:
        try:
            ims.append(zoom_image(ir, idx, zoom["region"], px=px, sub=zoom.get("zoom")))
        except (KeyError, TypeError, ValueError):
            pass
    return ims


# ---- 계획 평가(S3~S5) -----------------------------------------------------------------------------
def evaluate(plan: dict, idx: Index) -> dict:
    """계획 하나를 형상·검증까지. {"ok", "errors", "shape", "binder", "verify", "score"}"""
    try:
        plan = normalize(plan)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "errors": [f"형식: {e}"], "score": 0.0}
    errs = check_plan(plan, idx)
    if errs:
        return {"ok": False, "errors": errs, "score": 0.0, "plan": plan}
    try:
        shape, binder = build_part(plan["parts"][0], idx)
        v = verify(shape, idx)
    except (ShapeError, P.PartError, ValueError, KeyError) as e:
        return {"ok": False, "errors": [f"형상: {e}"], "score": 0.0, "plan": plan}
    score = sum(1 for i in v["items"] if i["pass"]) / max(1, len(v["items"]))
    return {"ok": True, "errors": [], "plan": plan, "shape": shape, "binder": binder, "verify": v, "score": score}


# ---- M6 후보 ------------------------------------------------------------------------------------
def _main_loop(idx: Index, view: str):
    r = idx.view_region(view)
    ls = [l for l in idx.loops if r is not None and l.region == r.id]
    return max(ls, key=lambda l: l.poly.area) if ls else None


def _inner_circles(idx: Index, view: str, outer) -> List:
    r = idx.view_region(view)
    if r is None:
        return []
    cs = [c for c in idx.circles if c.region == r.id and c.role != "center"]
    if outer is not None and outer.is_circle:
        x0, y0, x1, y1 = outer.poly.bounds
        R = (x1 - x0) / 2
        cs = [c for c in cs if abs(c.r - R) > max(0.05, 0.01 * R)]
    return cs


def candidates(idx: Index, limit: int = 4) -> List[Tuple[str, dict]]:
    """규칙으로 만든 계획 후보(설명, 계획). 회전 축 = 시선 뷰 외곽이 원인 축."""
    views = idx.views()
    rids = view_ids(idx)
    out: List[Tuple[str, dict]] = []

    def part(base, feats, name):
        return {"parts": [{"name": name, "regions": rids, "base": base, "features": feats}]}
    for axis, los in P.LOS_VIEW.items():
        if los not in views:
            continue
        lp = _main_loop(idx, los)
        if lp is None:
            continue
        inner = _inner_circles(idx, los, lp)
        if lp.is_circle:
            cen = lp.poly.centroid
            conc = [c for c in inner if abs(c.center[0] - cen.x) + abs(c.center[1] - cen.y) <= max(0.1, 0.005 * c.r)]
            bores = [[]]
            if conc:   # 동심원은 속빔일 수도, 계단 지름일 수도 있다 → 둘 다 후보
                bores.append([{"kind": "bore", "ref": {"d": "measure:" + min(conc, key=lambda c: c.r).id}, "through": True}])
            side = [v for v in views if v != los and v in P.VIEWS]
            sl = next((l for l in (_main_loop(idx, v) for v in side) if l is not None), None)
            sv = next((v for v in side if _main_loop(idx, v) is not None), None)
            for bore in bores:
                tag = " + 속빔" if bore else ""
                if sl is not None:
                    out.append((f"회전체(lathe, 축 {axis}, {sv} 윤곽 {sl.id}){tag}",
                                part({"kind": "lathe", "axis": axis, "outline": sl.id}, bore, "lathe")))
                out.append((f"원통(cylinder, 축 {axis}){tag}", part({"kind": "cylinder", "axis": axis}, bore, "cylinder")))
            out.append((f"원뿔(cone, 축 {axis})", part({"kind": "cone", "axis": axis}, [], "cone")))
        holes = [c.id for c in inner]
        for v, r in views.items():
            if v != los:
                holes += [c.id for c in idx.circles if c.region == r.id and c.role != "center"]
        feats = [{"kind": "hole", "circles": holes, "through": True}] if holes else []
        out.append((f"단면 밀기(prism, 축 {axis}, {los} 윤곽 {lp.id})" + (f" + 구멍 {len(holes)}" if holes else ""),
                    part({"kind": "prism", "axis": axis, "outline": lp.id}, feats, "prism")))
    if len([v for v in views if v in P.VIEWS]) >= 2:
        out.append(("뷰 교차 근사(hull)", part({"kind": "hull"}, [], "hull")))
    seen, uniq = set(), []
    for d, p in out:
        k = json.dumps(p, sort_keys=True)
        if k not in seen:
            seen.add(k)
            uniq.append((d, p))
    return uniq


def ranked_candidates(idx: Index, limit: int = 4) -> List[dict]:
    rows = []
    for desc, plan in candidates(idx):
        ev = evaluate(plan, idx)
        rows.append({"desc": desc, "plan": plan, "ok": ev["ok"], "pass": bool(ev.get("verify", {}).get("pass")),
                     "score": round(ev["score"], 3),
                     "summary": ev.get("verify", {}).get("summary") or "; ".join(ev.get("errors", []))})
    rows.sort(key=lambda r: (not r["pass"], -r["score"]))
    return rows[:limit]


def choice_user(rows: List[dict], idx: Index) -> str:
    lines = ["번호 목록:", item_table(idx), "", "후보(코드가 만들어 도면과 대조한 결과):"]
    for k, r in enumerate(rows, 1):
        lines.append(f"{k}. {r['desc']} — 대조 {'통과' if r['pass'] else '불통'}: {r['summary']}")
    lines.append("도면과 맞는 후보 번호 하나를 고르라.")
    return "\n".join(lines)


def fix_user(plan: dict, ver: dict, idx: Index) -> str:
    bad = [i for i in ver["items"] if not i["pass"]]
    return ("번호 목록:\n" + item_table(idx) + "\n\n현재 계획:\n" + json.dumps(plan, ensure_ascii=False)
            + "\n\n맞지 않은 항목:\n" + json.dumps(bad, ensure_ascii=False) + "\n요약: " + ver["summary"]
            + "\n\n수정 계획 JSON 하나를 답하라.")


# ---- S2 전체 --------------------------------------------------------------------------------------
CallFn = Callable[[str, str, str, List[bytes], int], str]   # (stage, system, user, images, format_retry) → 글자


def request_plan(call: CallFn, ir, idx: Index, notes: List[str], instructions: str = "",
                 left: Callable[[], int] = lambda: 99, look: Optional[dict] = None) -> Tuple[Optional[dict], str]:
    """(plan, how). how = llm | llm_retry | m6 | m6_rule | none. left() = 남은 호출 수(문서 08: 한 장 최대 4회).
    look = {zoom_px, max_images}(빼면 기본값. 기본값이면 요청이 바뀌지 않아 교환 답 해시가 그대로 맞는다)."""
    lk = _look(look)
    user = plan_user(idx) + (f"\n\n사용자 지시: {instructions}" if instructions else "")
    images = plan_images(ir, idx, **lk)
    text = call("S2", S2_SYSTEM, user, images, 0)
    ans = extract_json(text)
    if isinstance(ans, dict) and isinstance(ans.get("need"), dict) and left() > 0:
        notes.append(f"S2 확대 요청: {ans['need']}")
        images = plan_images(ir, idx, zoom=ans["need"], **lk)
        text = call("S2", S2_SYSTEM, user + "\n\n(요청한 확대 그림을 마지막에 붙였다. 이제 계획 JSON을 답하라.)",
                    images, 0)
        ans = extract_json(text)
    errs = ["JSON 객체를 찾지 못함"] if ans is None else check_plan(ans, idx)
    if not errs:
        return ans, "llm"
    notes.append("S2 형식 오류: " + "; ".join(errs[:5]))
    if left() <= 0:
        return _rule_pick(idx, notes)
    retry_user = (user + "\n\n" + RETRY_HEAD + "\n직전 답:\n" + (text or "")[:3000] + "\n오류:\n- " + "\n- ".join(errs[:10]))
    text = call("S2", S2_SYSTEM, retry_user, images, 1)
    ans = extract_json(text)
    errs = ["JSON 객체를 찾지 못함"] if ans is None else check_plan(ans, idx)
    if not errs:
        return ans, "llm_retry"
    notes.append("S2 재요청도 형식 오류: " + "; ".join(errs[:5]) + " → 후보 고르기(M6)")
    rows = ranked_candidates(idx)
    if not rows:
        return None, "none"
    if left() <= 0:
        return _rule_pick(idx, notes, rows)
    text = call("S2_choice", CHOICE_SYSTEM, choice_user(rows, idx), images[:1], 0)
    ans = extract_json(text) or {}
    try:
        k = int(ans.get("pick"))
    except (TypeError, ValueError):
        k = 1
        notes.append("후보 번호를 읽지 못해 1번(대조 점수 최고) 사용")
    k = min(max(1, k), len(rows))
    return rows[k - 1]["plan"], "m6"


def _rule_pick(idx: Index, notes: List[str], rows: Optional[List[dict]] = None) -> Tuple[Optional[dict], str]:
    rows = rows if rows is not None else ranked_candidates(idx)
    if not rows:
        return None, "none"
    notes.append("호출 상한에 닿아 대조 점수 최고 후보 사용")
    return rows[0]["plan"], "m6_rule"


def _look(look: Optional[dict]) -> dict:
    lk = look or {}
    return {"max_images": int(lk.get("max_images") or 3), "px": int(lk.get("zoom_px") or ZOOM_PX)}


def request_fix(call: CallFn, ir, idx: Index, plan: dict, ver: dict, attempt: int, notes: List[str],
                look: Optional[dict] = None) -> Optional[dict]:
    text = call("S6", FIX_SYSTEM, fix_user(plan, ver, idx), plan_images(ir, idx, **_look(look)), 0)
    ans = extract_json(text)
    errs = ["JSON 객체를 찾지 못함"] if ans is None else check_plan(ans, idx)
    if errs:
        notes.append(f"S6 {attempt}회 형식 오류: " + "; ".join(errs[:5]))
        return None
    return ans


__all__ = ["S2_SYSTEM", "extract_json", "request_plan", "request_fix", "evaluate", "candidates",
           "ranked_candidates", "BASE_KINDS"]


def rule_plan_fn(idx: Index, out=None) -> Optional[dict]:
    """LLM 없이(llm none) 돌릴 때 S2 자리: 대조 점수가 가장 높은 규칙 후보. 기준선 비교·화면 미리보기용."""
    rows = ranked_candidates(idx)
    return rows[0]["plan"] if rows else None
