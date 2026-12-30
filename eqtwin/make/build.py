"""설비 코드(build() → 부품 dict 목록)를 별도 프로세스에서 돌려 unit.step, unit.glb, parts.json, checks.txt를 만든다.

코드 검사는 eqtwin/cad/sandbox.py의 것을 그대로 쓴다. 부품 하나를 받는 실행기와 달리 목록을 받고 제한이 15분이다.
"""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path
from typing import List

from ..cad.sandbox import RunResult, check_code
from .prompt import materials

RUNNER = Path(__file__).resolve().parent / "_runner.py"
OUTPUTS = ("unit.step", "unit.glb", "parts.json", "checks.txt", "result.json")
KEEP = ("id", "no", "name", "mat", "color", "basis", "why", "motion", "fn")
BASIS = ("자료", "추론")


def run_unit(code: str, out: Path, timeout_s: float = 900.0) -> RunResult:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for n in OUTPUTS:
        (out / n).unlink(missing_ok=True)
    (out / "unit.py").write_text(code, encoding="utf-8")
    bad = [b.replace("build(dwg)", "build()") for b in check_code(code)]
    if bad:
        return RunResult(False, 0.0, {"kind": "check", "type": "Forbidden", "message": "; ".join(bad[:5])})
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE")}
    try:
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", str(RUNNER), str(out)], input=code, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired:
        return RunResult(False, timeout_s, {"kind": "timeout", "type": "Timeout", "message":
                                            f"실행이 {timeout_s:.0f}초를 넘겼다. 불리언 연산과 필렛을 줄여라."})
    rp = out / "result.json"
    if not rp.exists():
        return RunResult(False, 0.0, {"kind": "exception", "type": "RunnerError", "message": (p.stderr or p.stdout)[-800:]})
    r = json.loads(rp.read_text(encoding="utf-8"))
    return RunResult(r["ok"], r["seconds"], r["error"], r["stats"], str(out / "unit.step") if r["ok"] else None)


# ---- 아래는 실행기 안에서만 부른다 ------------------------------------------------------------------------
def tidy(items) -> List[str]:
    """모양과 상관없는 적는 법의 차이를 맞춘다: 겹친 id, basis의 다른 말, 숫자로 적은 자리. 고친 것을 돌려준다.
    이런 것 때문에 코드 전체를 다시 받으면 한 번에 3만 토큰이 든다. 모양과 좌표는 바꾸지 않는다."""
    import cadquery as cq
    if not isinstance(items, (list, tuple)):
        return []
    said, rows = [], [it for it in items if isinstance(it, dict) and isinstance(it.get("id"), str)]
    all_ids, seen = {it["id"] for it in rows}, set()
    for it in rows:
        i = it["id"]
        if i in seen:
            k = 2
            while f"{i}_part_{k}" in all_ids:
                k += 1
            it["id"] = f"{i}_part_{k}"
            all_ids.add(it["id"])
            said.append(f"겹친 id {i} → {it['id']}")
        seen.add(it["id"])
        b = it.get("basis")
        if isinstance(b, str) and b and b not in BASIS:
            it["basis"] = "추론" if "추론" in b or not any(w in b for w in ("자료", "도면", "그림", "사진")) else "자료"
            said.append(f"{it['id']}: basis {b[:20]} → {it['basis']}")
        if it.get("color") is None:
            it.pop("color", None)
        elif not re.fullmatch(r"#[0-9a-fA-F]{6}", str(it["color"])):
            said.append(f"{it['id']}: 색 {str(it.pop('color'))[:20]}을 읽지 못해 재질의 색을 씀")
        at = it.get("at")
        if at is None:
            continue
        num = lambda v: isinstance(v, (tuple, list)) and len(v) == 3 and all(type(n) in (int, float) for n in v)     # noqa: E731
        at = [at] if num(at) or isinstance(at, (cq.Location, cq.Vector)) else list(at) if isinstance(at, (tuple, list)) else [at]
        if at:
            new = [cq.Location(q if isinstance(q, cq.Vector) else cq.Vector(*q)) if num(q) or isinstance(q, cq.Vector) else q for q in at]
            if any(a is not b for a, b in zip(new, at)):
                said.append(f"{it['id']}: 숫자로 적은 자리")
            bad = next((q for q in new if not isinstance(q, cq.Location)), None)
            if bad is not None:
                raise ValueError(f"{it['id']}: at은 cq.Location의 목록이어야 함. 지금은 {type(bad).__name__}: {str(bad)[:80]}")
            it["at"] = new
    return said


def validate(items) -> None:
    """모델이 고칠 수 있게, 어느 부품의 무엇이 틀렸는지 적어 멈춘다."""
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError("build()가 부품 dict의 목록을 돌려주지 않음")
    mats, seen, bad = materials(), set(), []
    for k, it in enumerate(items, 1):
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            raise ValueError(f"{k}번째 부품이 id가 있는 dict가 아님")
        i = it["id"]
        lack = [n for n in ("name", "mat", "shape", "basis", "why") if it.get(n) in (None, "")]
        if lack:
            bad.append(f"{i}: {', '.join(lack)} 값이 없음")
            continue
        if i in seen:
            bad.append(f"id 중복: {i}")
        seen.add(i)
        if it["mat"] not in mats:
            bad.append(f"{i}: 재질 이름 {it['mat']}이 없음. 쓸 수 있는 이름: {', '.join(mats)}")
        if it["basis"] not in BASIS:
            bad.append(f"{i}: basis는 자료 또는 추론")
    if bad:                                     # 한 번에 모두 알려 주어 고치는 횟수를 줄인다
        raise ValueError("; ".join(bad[:12]))


def mesh(shape, tol: float, ang: float):
    """면마다 정점을 따로 두고 곡면의 실제 법선을 쓴다 → 모서리는 날카롭고 원통은 매끈하다."""
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    BRepMesh_IncrementalMesh(shape.wrapped, tol, False, ang, True)
    P, N, I, base = [], [], [], 0
    for f in shape.Faces():
        loc = TopLoc_Location()
        t = BRep_Tool.Triangulation_s(f.wrapped, loc)
        if t is None:
            continue
        tr, n, g = loc.Transformation(), t.NbNodes(), BRepGProp_Face(f.wrapped)
        pts, nor = np.empty((n, 3)), np.zeros((n, 3))
        for i in range(1, n + 1):
            p = t.Node(i).Transformed(tr)
            pts[i - 1] = (p.X(), p.Y(), p.Z())
            if t.HasUVNodes():
                uv, q, v = t.UVNode(i), gp_Pnt(), gp_Vec()
                try:
                    g.Normal(uv.X(), uv.Y(), q, v)
                    m = v.Magnitude()
                    if m > 1e-12:
                        nor[i - 1] = (v.X() / m, v.Y() / m, v.Z() / m)
                except Exception:  # noqa: BLE001 - 법선이 없는 점은 아래에서 삼각형으로 구한다
                    pass
        tri = np.array([t.Triangle(k).Get() for k in range(1, t.NbTriangles() + 1)], dtype=np.int64).reshape(-1, 3) - 1
        if f.wrapped.Orientation() == TopAbs_REVERSED:
            tri = tri[:, ::-1]
        fn = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]], pts[tri[:, 2]] - pts[tri[:, 0]])
        acc = np.zeros((n, 3))
        for k in range(3):
            np.add.at(acc, tri[:, k], fn)
        bad = np.linalg.norm(nor, axis=1) < .5
        nor[bad] = acc[bad] / np.maximum(np.linalg.norm(acc[bad], axis=1, keepdims=True), 1e-12)
        s = np.sign((nor * acc).sum(1))
        s[s == 0] = 1
        P.append(pts)
        N.append(nor * s[:, None])
        I.append(tri + base)
        base += n
    return np.vstack(P).astype("f4"), np.vstack(N).astype("f4"), np.vstack(I).astype("u4")


def cylinders(shape, most: int = 6) -> List[dict]:
    """형상에 있는 원통의 중심선. 넓은 것부터. p: 가운데 점, d: 방향, r: 반지름. 회전축을 진짜 자리에 보이는 데 쓴다."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    rows: dict = {}
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        c = BRepAdaptor_Surface(f.wrapped).Cylinder()
        o, v = c.Axis().Location(), c.Axis().Direction()
        o, v = np.array([o.X(), o.Y(), o.Z()]), np.array([v.X(), v.Y(), v.Z()])
        v = v * (-1 if v[np.argmax(np.abs(v))] < 0 else 1)
        foot = o - v * (o @ v)                      # 원점에서 가장 가까운 점: 같은 중심선이면 같다
        b = f.BoundingBox()
        mid = np.array([b.xmin + b.xmax, b.ymin + b.ymax, b.zmin + b.zmax]) / 2
        r = rows.setdefault(tuple(np.round(np.r_[v, foot / 10], 1) + 0.0), {"a": 0.0, "s": 0.0, "v": v, "foot": foot, "r": 0.0})
        a = f.Area()
        r["a"] += a
        r["s"] += a * float(mid @ v)
        r["r"] = max(r["r"], c.Radius())
    best = sorted(rows.values(), key=lambda r: -r["a"])[:most]
    return [{"p": r["foot"] + r["v"] * (r["s"] / r["a"]), "d": r["v"], "r": r["r"]} for r in best]


def _rgb(color: str) -> List[float]:
    return [int(color[j:j + 2], 16) / 255 for j in (1, 3, 5)]


def export(items: List[dict], out: Path, tol: float = 0.25, ang: float = 0.22) -> dict:
    """부품 목록 → unit.step, unit.glb(mm, Z 위), parts.json, checks.txt. 반환은 요약 숫자."""
    import cadquery as cq
    import numpy as np
    from ..cad._runner import to_shape
    said = tidy(items)
    validate(items)
    mats, used = materials(), {it["id"] for it in items if len(it.get("at") or [0]) == 1}
    looks = [(k, None) for k in mats]                   # glb의 재질: 재질표 + 부품이 따로 정한 색
    looks += dict.fromkeys((it["mat"], it["color"].lower()) for it in items if it.get("color"))
    order = {k: i for i, k in enumerate(looks)}
    buf, acc, views, meshes, nodes, parts, warn = bytearray(), [], [], [], [], [], []
    asm, lo, hi, tris = cq.Assembly(name="UNIT"), np.full(3, 1e9), np.full(3, -1e9), 0

    def push(a, ctype: int, typ: str, target: int) -> int:
        buf.extend(b"\0" * (-len(buf) % 4))
        views.append({"buffer": 0, "byteOffset": len(buf), "byteLength": a.nbytes, "target": target})
        buf.extend(a.tobytes())
        d = {"bufferView": len(views) - 1, "componentType": ctype, "count": int(a.shape[0]), "type": typ}
        if typ == "VEC3":
            d.update(min=[float(x) for x in a.min(0)], max=[float(x) for x in a.max(0)])
        acc.append(d)
        return len(acc) - 1

    for it in items:
        i, mat, tint = it["id"], mats[it["mat"]], (it.get("color") or "").lower() or None
        try:
            sh = to_shape(it["shape"], cq)
        except (TypeError, ValueError) as e:
            raise ValueError(f"{i}: shape가 CadQuery 형상이 아님({type(e).__name__})") from e
        if not sh.Solids():
            raise ValueError(f"{i}: 빈 형상")
        if not sh.isValid():
            warn.append(f"형상 검사 실패: {i}")
        fine, at = float(it.get("fine") or 1), list(it.get("at") or [cq.Location()])
        p, n, t = mesh(sh, tol * fine, ang * fine)
        tris += len(t) * len(at)
        idx = t.reshape(-1).astype("u2") if len(p) < 65535 else t.reshape(-1)
        meshes.append({"name": i, "primitives": [{
            "attributes": {"POSITION": push(p, 5126, "VEC3", 34962), "NORMAL": push(n, 5126, "VEC3", 34962)},
            "indices": push(idx, 5123 if idx.dtype == np.uint16 else 5125, "SCALAR", 34963), "material": order[it["mat"], tint]}]})
        names, boxes, cyl, own = [], [], [], cylinders(sh)
        for q, loc in enumerate(at, 1):
            name = i if len(at) == 1 else f"{i}__{q:02d}"
            while len(at) > 1 and name in used:     # guide__02라는 부품이 따로 있을 때
                name += "_"
            used.add(name)
            tr = loc.wrapped.Transformation()
            m = np.array([[tr.Value(r, c) for c in range(1, 5)] for r in range(1, 4)] + [[0, 0, 0, 1]])
            node = {"name": name, "mesh": len(meshes) - 1}
            if not np.allclose(m, np.eye(4)):
                node["matrix"] = [float(x) for x in m.T.reshape(-1)]
            nodes.append(node)
            asm.add(sh, name=name, loc=loc, color=cq.Color(*_rgb(tint or mat["color"]), mat.get("alpha", 1)))
            w = (np.c_[p, np.ones(len(p))] @ m.T)[:, :3]
            lo, hi = np.minimum(lo, w.min(0)), np.maximum(hi, w.max(0))
            names.append(name)
            cyl += [{"p": [round(float(x), 1) for x in m[:3, :3] @ c["p"] + m[:3, 3]],
                     "d": [round(float(x), 3) for x in m[:3, :3] @ c["d"]], "r": round(float(c["r"]), 1)} for c in own]
            boxes.append([[round(float(x), 1) for x in w.min(0)], [round(float(x), 1) for x in w.max(0)]])
        parts.append({k: it[k] for k in KEEP if k in it} | {"nodes": names, "boxes": boxes, "cyl": cyl[:240], "tris": len(t)})

    gl = {"asset": {"version": "2.0", "generator": "eqtwin.make"}, "scene": 0, "scenes": [{"nodes": [0]}],
          "nodes": [{"name": "UNIT", "children": list(range(1, len(nodes) + 1)), "extras": {"unit": "mm", "up": "Z"}}] + nodes,
          "meshes": meshes, "accessors": acc, "bufferViews": views, "buffers": [{"byteLength": len(buf) + (-len(buf) % 4)}],
          "materials": [{"name": k + (c or ""), "pbrMetallicRoughness": {"baseColorFactor": _rgb(c or v["color"]) + [v.get("alpha", 1)],
                                                             "metallicFactor": v["metal"], "roughnessFactor": v["rough"]},
                         **({"alphaMode": "BLEND"} if "alpha" in v else {})} for k, c in looks for v in [mats[k]]]}
    j = json.dumps(gl, ensure_ascii=False, separators=(",", ":")).encode()
    j += b" " * (-len(j) % 4)
    buf.extend(b"\0" * (-len(buf) % 4))
    (out / "unit.glb").write_bytes(
        struct.pack("<III", 0x46546C67, 2, 28 + len(j) + len(buf)) + struct.pack("<II", len(j), 0x4E4F534A) + j +
        struct.pack("<II", len(buf), 0x004E4942) + bytes(buf))
    (out / "parts.json").write_text(json.dumps({"bbox": [lo.tolist(), hi.tolist()], "parts": parts}, ensure_ascii=False,
                                               indent=1, default=str), encoding="utf-8")
    asm.export(str(out / "unit.step"))
    text = [f"부품 항목 {len(items)}, 놓인 개수 {len(nodes)}, 삼각형 {tris:,}",
            "전체 외곽 " + "  ".join(f"{a} {lo[k]:.1f}~{hi[k]:.1f}" for k, a in enumerate("XYZ"))] + warn + [f"적는 법을 맞춤: {s}" for s in said]
    (out / "checks.txt").write_text("\n".join(text), encoding="utf-8")
    return {"items": len(items), "placed": len(nodes), "tris": tris, "bbox": [lo.tolist(), hi.tolist()], "warnings": warn, "tidied": len(said)}
