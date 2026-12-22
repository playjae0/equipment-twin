"""도면 없는 설비용 사진 → 부위별 상자·원통 근사(R30, 해보기 우선, 게이트 아님).

정면 사진 한 장과 알려진 실치수 하나(전체 폭 또는 높이, mm)를 받는다. LLM(그림 입력)이 부위마다 이름·종류(box·
cylinder)·사진 픽셀 상자·깊이/폭 비를 JSON으로 답하고, 코드가 픽셀 → mm로 환산해 상자·원통을 만든다(상대 비율 →
W×D×H). LLM이 없으면 같은 형식의 parts.json을 사람이 써서 준다.

한계(기록용): 정면 한 장이라 깊이는 추정, 원근 왜곡 무시(정면·멀리서 찍은 사진 가정), 가려진 부위 없음, 부위 위치의
깊이 방향은 앞면을 맞춘다. 결과 노드에는 OUT_MISSING_INFO(깊이 추정)를 붙인다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

SYSTEM = (
    "너는 설비 사진에서 부위를 나누는 도우미다. 정면에 가깝게 찍은 설비 사진 한 장을 보고, 눈에 띄는 부위마다 "
    "상자(box) 또는 원통(cylinder)으로 근사한다. 사진 좌표는 왼쪽 위가 (0,0), 오른쪽·아래가 +이다. "
    "출력은 JSON 코드 블록 하나뿐이다.")
USER = (
    "사진 크기: 가로 {w}px, 세로 {h}px. 알려진 실치수: {known}.\n"
    "아래 형식으로 답하라.\n"
    "```json\n{{\"overall\": [x0, y0, x1, y1],\n \"parts\": [{{\"name\": \"부위 이름\", \"kind\": \"box\" 또는 \"cylinder\", "
    "\"bbox\": [x0, y0, x1, y1], \"depth_ratio\": 깊이/폭 추정(0.1~3), \"axis\": \"x\"·\"y\"·\"z\"(원통 축, 상자는 생략)}}]}}\n```\n"
    "규칙: overall은 설비 전체를 감싸는 상자. parts는 서로 다른 부위를 빠짐없이, 큰 것부터. 픽셀 값은 정수. "
    "원통 축은 x=좌우, y=사진 안쪽(깊이), z=위아래. 구멍·홈은 부위가 아니다: 넣지 않거나 kind를 \"hole\"로 쓴다.")


def _scale(ans: dict, known: Dict[str, float]) -> float:
    x0, y0, x1, y1 = ans["overall"]
    if known.get("width_mm"):
        return float(known["width_mm"]) / max(1e-9, x1 - x0)
    return float(known["height_mm"]) / max(1e-9, y1 - y0)


HOLE_WORDS = ("hole", "bore", "구멍", "관통홀", "홀", "홈")


def _is_hole(p: dict) -> bool:
    if str(p.get("kind", "")).lower() == "hole":
        return True
    n = str(p.get("name", "")).lower()
    return str(p.get("kind", "")).lower().startswith("cyl") and any(w in n for w in HOLE_WORDS)


def _resolve(ans: dict) -> Tuple[dict, List[dict]]:
    """전체 상자(overall)가 없으면 부위 상자들을 합쳐 쓴다(경고). 둘 다 없으면 오류(필수 입력)."""
    o = ans.get("overall")
    try:
        if len(o) == 4 and float(o[2]) > float(o[0]) and float(o[3]) > float(o[1]):
            return dict(ans, overall=[float(v) for v in o]), []
    except (TypeError, ValueError):
        pass
    bbs = []
    for p in ans.get("parts", []) or []:
        try:
            if isinstance(p, dict) and not _is_hole(p):
                b = [float(v) for v in p["bbox"]]
                if len(b) == 4 and b[2] > b[0] and b[3] > b[1]:
                    bbs.append(b)
        except (KeyError, TypeError, ValueError):
            continue
    if not bbs:
        raise ValueError("overall도 부위 상자도 없음")
    o = [min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs)]
    return dict(ans, overall=o), [{"code": "overall_from_parts"}]


def to_parts(ans: dict, known: Dict[str, float]) -> Tuple[List[dict], List[dict]]:
    """LLM 답 → 부위별 [{name, kind, axis, box:[x0,y0,z0,x1,y1,z1](mm), size:[W,D,H]}], 경고. 외곽 최소점 = 원점."""
    warns: List[dict] = []
    ans, w0 = _resolve(ans)
    warns += w0
    s = _scale(ans, known)
    ox0, oy0, ox1, oy1 = ans["overall"]
    rows = []
    for k, p in enumerate(ans.get("parts", []), 1):
        if isinstance(p, dict) and _is_hole(p):    # 구멍은 형상으로 만들지 않음(빼기 형상 미지원)
            warns.append({"code": "hole_skipped", "index": k})
            continue
        try:
            bx0, by0, bx1, by1 = [float(v) for v in p["bbox"]]
        except (KeyError, TypeError, ValueError):
            warns.append({"code": "bad_part", "index": k})
            continue
        if bx1 <= bx0 or by1 <= by0:
            warns.append({"code": "empty_bbox", "index": k})
            continue
        dr = p.get("depth_ratio")
        try:
            dr = float(dr)
        except (TypeError, ValueError):
            warns.append({"code": "depth_ratio_default", "index": k})
            dr = 1.0
        dr = min(3.0, max(0.1, dr))
        w, h = (bx1 - bx0) * s, (by1 - by0) * s
        d = dr * w
        kind = "cylinder" if str(p.get("kind", "box")).lower().startswith("cyl") else "box"
        axis = str(p.get("axis", "z")).lower() if kind == "cylinder" else ""
        if kind == "cylinder" and axis == "y":
            d = min(w, h)
        x, z = (bx0 - ox0) * s, (oy1 - by1) * s
        rows.append({"name": str(p.get("name", f"P{k}"))[:40], "kind": kind, "axis": axis,
                     "box": [round(x, 2), 0.0, round(z, 2), round(x + w, 2), round(d, 2), round(z + h, 2)],
                     "size": [round(w, 2), round(d, 2), round(h, 2)], "depth_ratio": dr})
    if rows:
        dmax = max(r["box"][4] for r in rows)
        for r in rows:          # 깊이 방향은 가운데 맞춤
            off = (dmax - r["size"][1]) / 2
            r["box"][1], r["box"][4] = round(off, 2), round(off + r["size"][1], 2)
    return rows, warns


def solid(r: dict):
    import cadquery as cq
    w, d, h = r["size"]
    if r["kind"] == "box":
        return cq.Workplane("XY").box(w, d, h, centered=False).val()
    ax = r["axis"] or "z"
    if ax == "z":
        rr, L, dirv = min(w, d) / 2, h, (0, 0, 1)
        base = (w / 2, d / 2, 0)
    elif ax == "x":
        rr, L, dirv = min(d, h) / 2, w, (1, 0, 0)
        base = (0, d / 2, h / 2)
    else:
        rr, L, dirv = min(w, h) / 2, d, (0, 1, 0)
        base = (w / 2, 0, h / 2)
    return cq.Solid.makeCylinder(rr, L, cq.Vector(*base), cq.Vector(*dirv))


def write_glb(rows: List[dict], out: Path, name: str = "photo") -> Path:
    from ..cad import export as E
    kids = [{"name": r["name"], "translation": r["box"][:3], "shape": solid(r),
             "extras": {"id": f"U1.P{k}", "name": r["name"], "dwg_no": "", "rev": "", "item_no": str(k),
                        "source": f"photo_{r['kind']}", "reasons": ["OUT_MISSING_INFO"]}}
            for k, r in enumerate(rows, 1)]
    root = {"name": name, "extras": {"id": "EQ", "kind": "equipment", "units_m": True},
            "children": [{"name": "PHOTO", "extras": {"id": "U1", "dwg_no": "", "rev": "", "kind": "unit"},
                          "children": kids}]}
    return E.write_glb_tree(root, out)


def ask(client, image: Path, known: Dict[str, float]) -> Tuple[dict, str]:
    """그림 + 알려진 치수 → LLM 답(JSON). (답 dict, 원문)."""
    from PIL import Image

    from ..llm.answers import extract_json
    from ..llm.base import LLMRequest, Message
    w, h = Image.open(image).size
    kn = (f"전체 폭 {known['width_mm']} mm" if known.get("width_mm") else f"전체 높이 {known['height_mm']} mm")
    req = LLMRequest(messages=[Message("system", SYSTEM),
                               Message("user", USER.format(w=w, h=h, known=kn), images=[Path(image).read_bytes()])],
                     meta={"site_id": "photo"})
    text = client.complete(req).text
    ans, _ = extract_json(text)
    if not isinstance(ans, dict) or not ans.get("parts"):
        raise ValueError("답에 parts가 없음")
    return ans, text


def run_photo(image: Path, out: Path, known: Dict[str, float], client=None, parts_json: Optional[Path] = None) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if parts_json:
        ans = json.loads(Path(parts_json).read_text(encoding="utf-8"))
        src = "file"
    elif client is not None:
        ans, text = ask(client, image, known)
        (out / "photo_answer.txt").write_text(text, encoding="utf-8")
        src = "llm"
    else:
        raise ValueError("LLM도 parts.json도 없음")
    rows, warns = to_parts(ans, known)
    ans, _ = _resolve(ans)
    rep = {"source": src, "known": known, "scale_mm_per_px": round(_scale(ans, known), 5), "parts": rows,
           "warnings": warns}
    if rows:
        write_glb(rows, out / "photo.glb")
    (out / "photo_parts.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


# ---- 해보기용: mock 설비 정면 그림과 정답 비교 -------------------------------------------------------------
def render_front(parts: Sequence[Tuple[str, object, Sequence[float]]], path: Path, px: int = 900) -> Tuple[Path, dict]:
    """[(이름, 솔리드(조립 좌표), 색 rgb)] → 정면(XZ) 그림. 먼 면부터 칠하고 모서리선. (경로, 픽셀 변환 정보)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    tris = []
    lo = [1e18, 1e18]
    hi = [-1e18, -1e18]
    for name, shp, col in parts:
        vs, fs = shp.tessellate(0.2, 0.3)
        for a, b, c in fs:
            P = [vs[a], vs[b], vs[c]]
            nrm = (P[1] - P[0]).cross(P[2] - P[0])
            if nrm.Length == 0 or nrm.y > 0:      # 앞(-y)을 보는 면만
                continue
            shade = 0.55 + 0.45 * abs(nrm.normalized().y)
            ymid = sum(p.y for p in P) / 3
            tris.append((ymid, [(p.x, p.z) for p in P], [min(1.0, ch * shade) for ch in col]))
            for p in P:
                lo = [min(lo[0], p.x), min(lo[1], p.z)]
                hi = [max(hi[0], p.x), max(hi[1], p.z)]
    tris.sort(key=lambda t: -t[0])
    W, H = hi[0] - lo[0], hi[1] - lo[1]
    pad = 0.08 * max(W, H)
    fig_w = px / 100.0
    fig_h = fig_w * (H + 2 * pad) / (W + 2 * pad)
    fig = plt.figure(figsize=(fig_w, fig_h), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.add_collection(PolyCollection([t[1] for t in tris], facecolors=[t[2] for t in tris], edgecolors="none"))
    ax.set_xlim(lo[0] - pad, hi[0] + pad)
    ax.set_ylim(lo[1] - pad, hi[1] + pad)
    ax.set_facecolor((0.93, 0.93, 0.9))
    ax.axis("off")
    fig.savefig(path, dpi=100, facecolor=(0.93, 0.93, 0.9))
    plt.close(fig)
    from PIL import Image
    iw, ih = Image.open(path).size
    k = iw / (W + 2 * pad)
    return Path(path), {"k": k, "x0": lo[0] - pad, "z1": hi[1] + pad, "w": iw, "h": ih}


def evaluate(rows: List[dict], truth: List[dict]) -> dict:
    """정답 부위 [{name, box(mm, 외곽 최소점 원점)}]와 비교: 정면 사각형 IoU로 짝, W·H·D 오차 비율."""
    def iou2(a, b):
        ix = max(0.0, min(a[3], b[3]) - max(a[0], b[0]))
        iz = max(0.0, min(a[5], b[5]) - max(a[2], b[2]))
        inter = ix * iz
        ua = (a[3] - a[0]) * (a[5] - a[2]) + (b[3] - b[0]) * (b[5] - b[2]) - inter
        return 0.0 if ua <= 0 else inter / ua
    out = []
    used = set()
    for t in truth:
        best = max(((iou2(r["box"], t["box"]), i) for i, r in enumerate(rows) if i not in used), default=(0.0, None))
        if best[1] is None or best[0] < 0.3:
            out.append({"name": t["name"], "matched": False})
            continue
        used.add(best[1])
        r = rows[best[1]]
        tw, td, th = t["box"][3] - t["box"][0], t["box"][4] - t["box"][1], t["box"][5] - t["box"][2]
        out.append({"name": t["name"], "matched": True, "front_iou": round(best[0], 3),
                    "w_err": round(abs(r["size"][0] - tw) / tw, 3), "h_err": round(abs(r["size"][2] - th) / th, 3),
                    "d_err": round(abs(r["size"][1] - td) / td, 3)})
    m = [x for x in out if x["matched"]]
    return {"rows": out, "matched": len(m), "truth": len(truth), "extra": len(rows) - len(used),
            "front_iou_mean": round(sum(x["front_iou"] for x in m) / len(m), 3) if m else None,
            "w_err_max": max([x["w_err"] for x in m] or [None]), "h_err_max": max([x["h_err"] for x in m] or [None]),
            "d_err_max": max([x["d_err"] for x in m] or [None])}
