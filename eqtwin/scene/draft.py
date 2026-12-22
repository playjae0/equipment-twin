"""E8 LLM 초안(계획서 11 4절, 실험): 그림(스캔·사진·PPT 그림)·PPT 도형 목록·설명 글 → 장면 초안.

흐름: 첫 답(덩어리 목록 JSON) → 장면으로 바꿔 삼면도를 그림 → 입력과 비교 1회(바꿀 것 있으면 새 목록) → 장면.
빼기(구멍·홈)는 장면 v1에 없으므로 바깥 덩어리만 만든다(구멍·홈은 CAD 경로의 몫).
초안이 실패해도 빈 장면을 주지 않는다. 자리 상자 하나와 경고를 준다(원칙 8).
"""
from __future__ import annotations

import io
import json
import math
from typing import Any, Dict, List, Optional, Tuple

from . import schema as SC

MAX_PARTS = 40
DRAFT_GUIDE = """너는 기계 부품·설비 그림(스캔 도면, PPT 모형, 사진)이나 설명 글을 보고 3D 장면 초안을 기본 도형 덩어리로 만드는 엔지니어다.
[좌표] X 오른쪽(정면도 가로), Y 깊이(정면에서 안쪽으로 +), Z 위. 정면도 = X-Z, 평면도 = X-Y(위에서 봄, 평면도 그림의 아래쪽이 앞 Y=0), 우측면도 = Y-Z(그림 왼쪽이 앞 Y=0).
[투영법] 표시가 없으면 3각법(평면도는 정면도 위, 우측면도는 정면도 오른쪽). 1각법 기호가 보이면 그에 따른다. 정면을 정하기 어려우면 가장 많은 특징이 보이는 뷰를 정면으로 둔다.
[선] 실선 = 보이는 모서리, 점선 = 숨은 모서리, 일점쇄선 = 중심선.
[도형] 세 가지만 쓴다. 빼기는 없다.
- box: {{"type": "box", "w": X 폭, "d": Y 깊이, "h": Z 높이}}. 원점 = 바닥면 가운데.
- cylinder: {{"type": "cylinder", "d": 지름, "h": 길이, "axis": "z" | "x" | "y"}}. axis z: 원점 = 바닥 원의 중심. axis x·y: 바닥(Z=0)에 누운 원통, 원점 = 길이 가운데의 바닥 접점(축 높이 = 지름/2).
- extrude: {{"type": "extrude", "plane": "XY" | "XZ" | "YZ", "points": [[u, v], ...], "h": 두께}}. 원점 = 윤곽 좌표의 원점. XY: (u, v) = (x, y), +Z로 h. XZ: (u, v) = (x, z), +Y로 h. YZ: (u, v) = (y, z), +X로 h. 호는 점에 세 번째 값 bulge를 넣는다(DXF와 같은 뜻, 시작점→다음 점 반시계 반원 = 1).
[구멍] 작은 구멍·홈·장공·모따기는 무시한다. 외곽의 1/3 이상인 큰 관통 구멍(링·관·하우징 보어)은 extrude 윤곽으로 바깥 둘레와 안쪽 둘레를 아주 좁은 틈(외곽의 0.2% 정도)으로 이어 링 모양으로 만든다.
[배치] 덩어리마다 "pos": [x, y, z] = 형상 원점의 위치, "rot": [rx, ry, rz] 도(X → Y → Z 순서, 원점 기준), 보통 [0, 0, 0]. 덩어리끼리 겹쳐도 되고, 합친 모양이 물체가 된다. 바닥은 Z = 0.
[단위] {unit}
[출력] ```json 블록 하나만 쓴다: {{"name": 한 줄 설명, "units": "mm" | "ratio", "assumed": [가정한 값], "parts": [{{"name": 덩어리 이름, "shape": {{...}}, "pos": [x, y, z], "rot": [0, 0, 0]}}]}}. 덩어리는 {max_parts}개 이하."""

UNIT = {
    "dims": "그림의 치수 문자를 읽어 mm로 만든다(\"units\": \"mm\"). 못 읽는 치수는 그림 비율로 추정하고 assumed에 적는다.",
    "nodims": "치수가 없다. 그림에서 잰 비율로 만든다(\"units\": \"ratio\"). 나중에 기준값 하나로 전체를 같은 배율로 키운다. 가장 긴 외곽을 100으로 두기를 권한다. 뷰끼리 비율을 맞춘다.",
    "ppt": "치수가 없다. 아래 도형 목록 좌표(mm, 슬라이드 좌상단 원점, 아래로 +)를 그대로 재서 쓴다(\"units\": \"ratio\"). 슬라이드 축척은 모른다(나중에 기준값 하나로 같은 배율). 그림 위 글자는 이름표다.",
    "text": "설명에 나온 치수(mm)를 쓴다(\"units\": \"mm\"). 치수가 없으면 비율로 만들고 \"units\": \"ratio\"로 적는다.",
}
SOURCE_KIND = {"dims": "scan", "nodims": "scan", "ppt": "ppt", "text": "hand"}
WARN_TEXT = {
    "draft_failed": "초안 실패: LLM 답에서 쓸 수 있는 덩어리가 없어 자리 상자 하나로 둠",
    "no_llm": "LLM이 설정되지 않아 초안을 만들지 못함(자리 상자 하나로 둠)",
    "llm_error": "LLM 호출 실패",
    "parse": "답 해석 실패",
    "bad_part": "형상이 깨진 덩어리를 뺌",
    "too_many": f"덩어리가 {MAX_PARTS}개를 넘어 앞 {MAX_PARTS}개만 씀",
    "ratio_only": "크기 근거 없음(상대 크기): 기준값 하나를 넣어야 실제 크기가 됨",
    "check_failed": "비교 답을 쓰지 못해 첫 답을 씀",
    "views_failed": "삼면도를 그리지 못해 비교를 건너뜀",
}


def guide(unit: str) -> str:
    return DRAFT_GUIDE.format(unit=UNIT[unit], max_parts=MAX_PARTS)


def first_user(unit: str, text: str = "", shapes: Optional[dict] = None) -> str:
    if unit == "ppt":
        u = "PPT 슬라이드로 그린 모형이다. 그림과 도형 목록(PPT 파일 XML에서 손실 없이 읽은 좌표)을 보고 3D 장면 초안을 만들어라.\n"
        u += "[도형 목록 JSON]\n" + json.dumps({k: shapes[k] for k in ("slide_mm", "shapes")}, ensure_ascii=False, indent=0)
    elif unit == "text":
        u = "설명 글을 보고 3D 장면 초안을 만들어라.\n[설명]\n" + text
    else:
        u = "스캔한 도면(또는 사진) 그림이다(기울기·잡음 있을 수 있음). 그림 속 물체를 3D 장면 초안으로 만들어라."
    if text and unit != "text":
        u += "\n[덧붙인 설명]\n" + text
    return u


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _vec(v, default) -> List[float]:
    if isinstance(v, (list, tuple)) and len(v) == 3 and all(_num(x) for x in v):
        return [float(x) for x in v]
    return list(default)


def clean_shape(sh: Any) -> Optional[dict]:
    """답의 형상 하나 → 장면 형상(깨지면 None). 형식 검사는 schema와 같은 규칙."""
    if not isinstance(sh, dict):
        return None
    t = sh.get("type")
    out: Dict[str, Any] = {"type": t}
    if t == "box":
        out.update({k: sh.get(k) for k in ("w", "d", "h")})
    elif t == "cylinder":
        out.update(d=sh.get("d"), h=sh.get("h"), axis=str(sh.get("axis", "z")).lower())
    elif t == "extrude":
        pts = sh.get("points")
        if isinstance(pts, list):
            pts = [[float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 and _num(p[2]) else 0.0]
                   for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2 and _num(p[0]) and _num(p[1])]
        out.update(plane=str(sh.get("plane", "XY")).upper(), points=pts, h=sh.get("h"))
    else:
        return None
    err: list = []
    SC._check_shape(out, "s", err)
    if err:
        return None
    if t == "extrude":
        from .build import extrude_solid
        try:
            if extrude_solid(out).Volume() <= 1e-9:
                return None
        except Exception:   # noqa: BLE001 - 윤곽이 닫히지 않거나 꼬인 경우
            return None
    return out


def parse(text: str) -> Tuple[Optional[dict], List[str]]:
    """LLM 답 → {name, units, assumed, parts: [(이름, 형상, pos, rot)]}, 경고. 쓸 덩어리가 없으면 None."""
    from ..llm.answers import extract_json
    obj, err = extract_json(text or "")
    warn: List[str] = []
    if obj is None or not isinstance(obj, dict):
        return None, ["parse"]
    raw = obj.get("parts") if isinstance(obj.get("parts"), list) else []
    if len(raw) > MAX_PARTS:
        warn.append("too_many")
        raw = raw[:MAX_PARTS]
    parts = []
    for p in raw:
        sh = clean_shape(p.get("shape") if isinstance(p, dict) else None)
        if sh is None:
            warn.append("bad_part")
            continue
        parts.append((str(p.get("name") or "")[:60], sh, _vec(p.get("pos"), (0, 0, 0)), _vec(p.get("rot"), (0, 0, 0))))
    if not parts:
        return None, warn + ["parse"]
    units = "mm" if str(obj.get("units", "")).lower() == "mm" else "ratio"
    assumed = [str(a)[:120] for a in obj.get("assumed", []) if isinstance(a, (str, int, float))][:20] \
        if isinstance(obj.get("assumed"), list) else []
    return {"name": str(obj.get("name") or "")[:80], "units": units, "assumed": assumed, "parts": parts}, warn


def to_scene(d: dict, unit: str, name: str = "", file: str = "") -> dict:
    """해석한 답 → 장면(설비 하나, 덩어리마다 부품 노드). 등급 inferred, 배율 출처는 단위에 따라."""
    ss = "remaining_dims" if (d["units"] == "mm" and unit in ("dims", "text")) else "ratio_only"
    note = ["llm_draft"] + (["llm_read_dims"] if ss == "remaining_dims" else [])
    eq = {"id": "EQ1", "kind": "equipment", "name": name or d.get("name") or "초안", "parent": None,
          "grade": "inferred", "scale_source": ss, "note": list(note)}
    nodes = [eq]
    for i, (nm, sh, pos, rot) in enumerate(d["parts"], 1):
        nodes.append({"id": f"P{i}", "kind": "part", "name": nm or f"덩어리 {i}", "parent": "EQ1", "shape": sh,
                      "pos": [round(v, 4) for v in pos], "rot": [round(v, 4) for v in rot], "grade": "inferred",
                      "scale_source": ss, "note": list(note)})
    sc = {"format": SC.FORMAT, "units": "mm", "source": {"kind": SOURCE_KIND[unit], "file": file}, "nodes": nodes}
    if d.get("assumed"):
        sc["draft_assumed"] = d["assumed"]
    return SC.normalize(sc)


def fallback_scene(unit: str, name: str = "", file: str = "", why: str = "draft_failed") -> dict:
    """초안이 실패해도 빈 장면이 아니라 자리 상자 하나(사람이 고쳐 쓰도록)."""
    sc = to_scene({"name": name or "초안", "units": "ratio", "assumed": [],
                   "parts": [("자리 상자", {"type": "box", "w": 100.0, "d": 100.0, "h": 100.0}, [0, 0, 0], [0, 0, 0])]},
                  "nodims", name, file)
    sc["source"]["kind"] = SOURCE_KIND[unit]
    for n in sc["nodes"]:
        n["grade"] = "hand"
        n["note"] = [why]
    return sc


def extent(scene: dict) -> Optional[List[float]]:
    """장면 전체 외곽 [xmin, ymin, zmin, xmax, ymax, zmax] (형상 없으면 None)."""
    from .build import world_solids
    bb = None
    for s in world_solids(scene).values():
        b = s.BoundingBox()
        cur = [b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax]
        bb = cur if bb is None else [min(bb[i], cur[i]) for i in range(3)] + [max(bb[i], cur[i]) for i in range(3, 6)]
    return bb


def apply_reference(scene: dict, length: float, axis: str = "x") -> dict:
    """기준값 하나(전체 외곽의 axis 방향 길이 = length mm)로 장면 전체를 같은 배율로 키움. 배율 출처 user_input."""
    import copy
    ax = "xyz".index(axis)
    bb = extent(scene)
    if bb is None or not (length > 0):
        raise ValueError("기준값을 넣을 형상이 없거나 길이가 0 이하")
    cur = bb[ax + 3] - bb[ax]
    if cur <= 1e-9:
        raise ValueError(f"{axis} 방향 외곽 길이가 0")
    k = length / cur
    s = copy.deepcopy(scene)
    for n in s["nodes"]:
        n["pos"] = [round(v * k, 4) for v in n.get("pos", [0, 0, 0])]
        sh = n.get("shape")
        if sh:
            if sh["type"] == "box":
                for q in ("w", "d", "h"):
                    sh[q] = round(sh[q] * k, 4)
            elif sh["type"] == "cylinder":
                sh["d"], sh["h"] = round(sh["d"] * k, 4), round(sh["h"] * k, 4)
            elif sh["type"] == "extrude":
                sh["h"] = round(sh["h"] * k, 4)
                sh["points"] = [[round(p[0] * k, 4), round(p[1] * k, 4), p[2] if len(p) > 2 else 0.0] for p in sh["points"]]
        n["scale_source"] = "user_input"
    s.setdefault("scale_refs", []).append({"a": [round(bb[i], 4) if i == ax else 0.0 for i in range(3)],
                                           "b": [round(bb[ax + 3], 4) if i == ax else 0.0 for i in range(3)],
                                           "length": float(length), "scope": "scene"})
    return s


def fused(scene: dict):
    """장면의 덩어리를 합친 솔리드 하나(겹친 덩어리를 겹치지 않게). 합치기 실패면 겹친 묶음."""
    import cadquery as cq
    from .build import world_solids
    ws = list(world_solids(scene).values())
    s = ws[0]
    try:
        for o in ws[1:]:
            s = s.fuse(o)
        return s.clean()
    except Exception:   # noqa: BLE001
        return cq.Compound.makeCompound(ws)


def views_png(scene: dict) -> Tuple[bytes, List[float]]:
    """장면 → 삼면도 그림(3각법, 검은 선 = 보이는 선, 회색 = 숨은선) + 외곽 크기 X·Y·Z."""
    from PIL import Image, ImageDraw
    import cadquery as cq
    from ..cad.hlr import project_clean, item_points
    s = fused(scene)
    bb = s.BoundingBox()
    s = s.translate(cq.Vector(-bb.xmin, -bb.ymin, -bb.zmin))
    Dx, Dy, Dz = bb.xlen, bb.ylen, bb.zlen
    sc = 700 / max(Dx + Dy, Dy + Dz, 1e-9)
    gap = 40
    W, H = int((Dx + Dy) * sc + 3 * gap + 40), int((Dy + Dz) * sc + 3 * gap + 60)
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    from .pptread import korean_font
    font, ko = korean_font(22)
    label = {"front": "정면", "top": "평면", "right": "우측면"} if ko else {"front": "FRONT", "top": "TOP", "right": "RIGHT"}
    org = {"top": (gap, gap), "front": (gap, gap * 2 + Dy * sc), "right": (gap * 2 + Dx * sc, gap * 2 + Dy * sc)}
    hgt = {"top": Dy, "front": Dz, "right": Dz}
    from ..cad.views import project_point
    vs, fs = s.tessellate(max(Dx, Dy, Dz) / 400.0, 0.3)
    P = [(q.x, q.y, q.z) for q in vs]
    for v in ("front", "top", "right"):   # 채운 윤곽 먼저(숨은선 계산이 바깥 윤곽을 놓쳐도 모양이 보이게)
        ox, oy = org[v]
        for tri in fs:
            pts = [project_point(v, P[i]) for i in tri]
            dr.polygon([(ox + x * sc, oy + (hgt[v] - y) * sc) for x, y in pts], fill=(228, 228, 228))
    for v in ("front", "top", "right"):
        res = project_clean(s, v)
        ox, oy = org[v]
        for role, items in res.items():
            col = "black" if role in ("visible", "outline") else (150, 150, 150)
            for it in items:
                if it["type"] in ("circle", "arc"):
                    cx, cy = it["c"]
                    r = it["r"]
                    box = [ox + (cx - r) * sc, oy + (hgt[v] - cy - r) * sc, ox + (cx + r) * sc, oy + (hgt[v] - cy + r) * sc]
                    if it["type"] == "circle":
                        dr.ellipse(box, outline=col, width=2)
                    else:
                        dr.arc(box, -it["a1"], -it["a0"], fill=col, width=2)
                    continue
                pts = item_points(it)
                dr.line([(ox + x * sc, oy + (hgt[v] - y) * sc) for x, y in pts], fill=col, width=2)
        dr.text((ox, oy + hgt[v] * sc + 4), label[v], fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue(), [round(Dx, 2), round(Dy, 2), round(Dz, 2)]


def run_draft(caller, unit: str, image: Optional[bytes] = None, text: str = "", shapes: Optional[dict] = None,
              name: str = "", file: str = "", check: bool = True) -> dict:
    """초안 한 번: {scene, warnings(코드), warning_text, calls, check: none|no_change|changed|failed, first_scene}.
    caller가 None이면 자리 상자 장면과 no_llm 경고. 어떤 경우에도 scene은 비지 않는다."""
    if unit not in UNIT:
        raise ValueError(f"unit: {unit}")
    if unit != "text" and image is None and not (unit == "ppt" and shapes):
        raise ValueError("그림이 없음")
    if unit == "text" and not text.strip():
        raise ValueError("설명 글이 없음")
    warn: List[str] = list((shapes or {}).get("warnings") or [])
    out = {"calls": 0, "check": "none", "first_scene": None}
    if caller is None:
        sc = fallback_scene(unit, name, file, "no_llm")
        return _done(out, sc, warn + ["no_llm"])
    imgs = [image] if image is not None else []
    system, user = guide(unit), first_user(unit, text, shapes)
    try:
        ans = caller.call("draft", system, user, imgs)
        out["calls"] += 1
    except Exception as e:   # noqa: BLE001 - 호출 실패도 빈 장면 대신 자리 상자
        from ..llm.clients import ExchangePending
        if isinstance(e, ExchangePending):
            raise
        return _done(out, fallback_scene(unit, name, file), warn + ["llm_error", "draft_failed"], err=str(e)[:200])
    d, w = parse(ans)
    warn += w
    if d is None:
        return _done(out, fallback_scene(unit, name, file), warn + ["draft_failed"])
    sc = to_scene(d, unit, name, file)
    out["first_scene"] = sc
    if check:
        try:
            png, ext = views_png(sc)
        except Exception:   # noqa: BLE001
            return _done(out, sc, warn + ["views_failed"])
        u2 = user + "\n\n[이전 답]\n```json\n" + _answer_json(d) + "\n```\n" + \
            f"[대조] 위 답으로 만든 장면의 삼면도(마지막 그림, 3각법, 검은 선 = 보이는 선, 회색 = 숨은선)와 외곽 크기 X·Y·Z = {ext}.\n" + \
            "입력과 비교해 형상·비율·덩어리 배치가 다르면 고친 전체 답을 같은 형식(json)으로 써라. 같다고 보면 json 없이 '변경 없음' 한 줄만 써라."
        try:
            ans2 = caller.call("draft_check", system, u2, imgs + [png])
            out["calls"] += 1
        except Exception as e:   # noqa: BLE001
            from ..llm.clients import ExchangePending
            if isinstance(e, ExchangePending):
                raise
            out["check"] = "failed"
            return _done(out, sc, warn + ["check_failed"])
        if "{" not in (ans2 or ""):
            out["check"] = "no_change"
        else:
            d2, w2 = parse(ans2)
            if d2 is None:
                out["check"] = "failed"
                warn += ["check_failed"]
            else:
                out["check"] = "changed"
                warn += w2
                sc = to_scene(d2, unit, name, file)
    return _done(out, sc, warn)


def _answer_json(d: dict) -> str:
    return json.dumps({"name": d["name"], "units": d["units"], "assumed": d["assumed"],
                       "parts": [{"name": n, "shape": s, "pos": p, "rot": r} for n, s, p, r in d["parts"]]}, ensure_ascii=False)


def _done(out: dict, sc: dict, warn: List[str], err: str = "") -> dict:
    if any(n.get("scale_source") == "ratio_only" for n in sc["nodes"]) and "ratio_only" not in warn:
        warn.append("ratio_only")
    seen = []
    for w in warn:
        if w not in seen:
            seen.append(w)
    out.update(scene=sc, warnings=seen, warning_text=[WARN_TEXT.get(w, w) + (f": {err}" if w == "llm_error" and err else "")
                                                     for w in seen])
    return out
