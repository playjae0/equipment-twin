"""장면 ↔ CAD 경로 연결(계획서 11 P4: 5절 경로 선택, 6절 S2 초기 조건, E7 정밀 부품 끼워 넣기).

- choose_path: 노드마다 CAD로 보낼지(cad), 장면에서 멈추고 빠진 값을 사람에게 보일지(hold), 장면 그대로(scene).
- to_cad: cad 노드를 09 파이프라인(S2~S6)으로 돌려, 통과 솔리드를 ref 노드로 바꿔 끼운다(노드 ID·위치·태그 유지).
  mode="scene"이면 S2 입력에 장면 노드의 외곽을 초기 조건으로 넣고, mode="direct"이면 지금과 같은 입력(초기 조건 없음).
- insert_ref: STEP 파일 하나를 노드의 형상으로 끼운다(E7). 판정 로직(투영 대조 점수·통과 기준)은 건드리지 않는다.
- scene_code: 기본 도형 노드 → CadQuery 코드(build(dwg)). 샌드박스에서 돌아 같은 솔리드를 낸다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from . import schema as SC

SURE_SCALE = ("drawing_dims", "remaining_dims", "title_scale", "user_input")   # user_input = 사람이 편집기에서 넣은 크기
MISSING = {"width_assumed": "폭", "depth_assumed": "깊이", "height_assumed": "높이", "size_unknown": "크기"}


def choose_path(node: dict, part: Optional[dict]) -> Tuple[str, list]:
    """계획서 11 5절. 돌려주는 값: (cad|hold|scene, 이유 코드 목록)."""
    if node.get("kind") != "part" or not node.get("shape"):
        return "scene", ["not_part"]
    if node["shape"]["type"] == "ref":
        return "scene", ["already_ref"]
    if part is None or node.get("grade") == "hand":
        return "scene", ["no_drawing"]
    why = []
    views = [v for v in (part.get("summary", {}).get("views") or []) if v.get("extent")]
    if len(views) < 2:
        why.append("one_view")
    why += [n for n in node.get("note") or [] if n in MISSING]
    if node.get("scale_source") not in SURE_SCALE:
        why.append("scale_" + str(node.get("scale_source")))
    return ("hold", why) if why else ("cad", ["views_dims"])


def init_of(node: dict) -> dict:
    """S2 초기 조건: 장면 노드의 외곽(모델 축 X 폭·Y 깊이·Z 높이, mm)과 형상 종류. 사람이 편집기에서 고친 값이 여기로 간다."""
    sh = node["shape"]
    if sh["type"] in ("box", "ref"):
        size = [sh["w"], sh["d"], sh["h"]]
    elif sh["type"] == "cylinder":
        size = {"z": [sh["d"], sh["d"], sh["h"]], "x": [sh["h"], sh["d"], sh["d"]], "y": [sh["d"], sh["h"], sh["d"]]}[sh.get("axis", "z")]
    else:
        us = [p[0] for p in sh["points"]]
        vs = [p[1] for p in sh["points"]]
        a, b = max(us) - min(us), max(vs) - min(vs)
        size = {"XY": [a, b, sh["h"]], "XZ": [a, sh["h"], b], "YZ": [sh["h"], a, b]}[sh.get("plane", "XY")]
    out = {"외곽_mm": [round(float(v), 3) for v in size], "형상": {"box": "상자", "cylinder": "원통", "extrude": "윤곽 압출",
                                                               "ref": "STEP"}[sh["type"]],
           "등급": node.get("grade"), "배율_출처": node.get("scale_source")}
    gone = [MISSING[n] for n in node.get("note") or [] if n in MISSING]
    if gone:
        out["추정한_값"] = gone
    return out


def insert_ref(scene: dict, nid: str, step: Path, grade: str = "precise", source: str = "") -> dict:
    """노드 nid의 형상을 STEP 참조로 바꾼다. ID·부모·위치·회전·이름·태그·도면번호는 그대로."""
    from ..cad import export as E
    n = next((x for x in scene["nodes"] if x["id"] == nid), None)
    if n is None or n.get("kind") != "part":
        raise ValueError(f"부품 노드가 아님: {nid}")
    bb = E.load(step).BoundingBox()
    n["shape"] = {"type": "ref", "path": str(step), "w": round(bb.xlen, 4), "d": round(bb.ylen, 4), "h": round(bb.zlen, 4)}
    n["grade"] = grade
    note = [x for x in (n.get("note") or []) if x not in MISSING]
    if source:
        note.append(source)
    n["note"] = note
    return n


def scene_code(node: dict) -> str:
    """기본 도형 노드 → CadQuery 코드. 좌표는 build.local_solid와 같다(바닥 가운데 원점)."""
    sh = node["shape"]
    t = sh["type"]
    head = "import cadquery as cq\nimport math\n\n\ndef build(dwg):\n"
    if t in ("box", "ref"):
        body = (f"    return cq.Workplane('XY').box({sh['w']!r}, {sh['d']!r}, {sh['h']!r}, centered=(True, True, False))\n")
    elif t == "cylinder":
        r, h, ax = sh["d"] / 2.0, sh["h"], sh.get("axis", "z")
        if ax == "z":
            body = f"    return cq.Workplane('XY').circle({r!r}).extrude({h!r})\n"
        elif ax == "x":
            body = f"    return cq.Workplane('YZ').workplane(offset={-h / 2!r}).center(0, {r!r}).circle({r!r}).extrude({h!r})\n"
        else:
            body = f"    return cq.Workplane('XZ').workplane(offset={h / 2!r}).center(0, {r!r}).circle({r!r}).extrude({-h!r})\n"
    else:
        pl = sh.get("plane", "XY")
        lines = ["    pts = " + json.dumps(sh["points"]), f"    h = {sh['h']!r}",
                 "    w = cq.Workplane(" + repr(pl) + ").moveTo(pts[0][0], pts[0][1])",
                 "    for i in range(len(pts)):",
                 "        a, b = pts[i], pts[(i + 1) % len(pts)]",
                 "        bg = a[2] if len(a) > 2 else 0.0",
                 "        if abs(bg) > 1e-9:",
                 "            dx, dy = b[0] - a[0], b[1] - a[1]",
                 "            c = math.hypot(dx, dy)",
                 "            s = bg * c / 2.0",
                 "            m = ((a[0] + b[0]) / 2 + dy / c * s, (a[1] + b[1]) / 2 - dx / c * s)",
                 "            w = w.threePointArc(m, (b[0], b[1])) if i < len(pts) - 1 else w.threePointArc(m, (pts[0][0], pts[0][1]))",
                 "        elif i < len(pts) - 1:",
                 "            w = w.lineTo(b[0], b[1])",
                 "    w = w.close()",
                 # XZ 작업면의 법선은 -Y라서 +Y로 밀려면 음수. YZ 법선은 +X, XY 법선은 +Z
                 "    return w.extrude(-h if " + repr(pl) + " == 'XZ' else h)"]
        body = "\n".join(lines) + "\n"
    return head + body


def to_cad(scene: dict, res: dict, caller, out: Path, mode: str = "scene", limits: Optional[dict] = None,
           log: Callable[[str], None] = lambda s: None, run: Optional[Callable] = None) -> dict:
    """cad 노드를 S2~S6으로 돌려 결과를 장면에 반영. scene은 그대로 고쳐 쓴다. 돌려주는 값: 노드별 경로·결과 코드."""
    from ..model.pipeline import run_part
    run = run or run_part
    parts = {}
    multi = len(res["s1"]["sheets"]) > 1
    for p in res["parts"]:
        parts[f"{p['sheet']}.{p['part']}" if multi else p["part"]] = p
    rep: Dict[str, dict] = {}
    for n in SC.parts(scene):
        src = n.get("src") or {}
        key = f"{src['sheet']}.{src['part']}" if src and multi else (src.get("part") if src else n["id"])
        part = parts.get(key)
        path, why = choose_path(n, part)
        row = {"path": path, "why": why, "code": None}
        if path == "cad":
            init = init_of(n) if mode == "scene" else None
            r = run(part, caller, Path(out) / n["id"].replace(".", "_"), limits=limits, log=log, init=init)
            row["code"] = r.get("code")
            step = Path(out) / n["id"].replace(".", "_") / "model.step"
            if r.get("code") in ("MODEL_PASS", "MODEL_BEST") and step.exists():
                insert_ref(scene, n["id"], step, grade="precise" if r["code"] == "MODEL_PASS" else "inferred",
                           source="cad_pass" if r["code"] == "MODEL_PASS" else "cad_best")
            else:
                n["note"] = list(n.get("note") or []) + ["cad_failed"]
        rep[n["id"]] = row
    return rep
