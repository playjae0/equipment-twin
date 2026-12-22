"""장면 편집기 저장소: <작업 폴더>/_scenes/<이름>/scene.json + 내보낸 파일(삼면도 DXF·STEP·glb) + 태그 표(tags.csv).

편집기가 보낸 장면을 검사(필수 항목만 오류)한 뒤 scene.build.export_all로 내보내고, 노드에 넣은 태그로
트윈 화면용 태그 표를 만든다. 트윈 화면은 scene.glb + tags.csv를 R30 규칙 그대로 연다.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from ..scene import schema as SC
from .files import UiError, safe_name

FILES = {"scene.json": "편집기 저장 파일(scene.json, 편집기 [장면 열기]로 다시 엶)", "scene.dxf": "삼면도 DXF(정면·평면·우측면)",
         "scene.step": "3D 모델 STEP(CAD에서 열기)", "scene.glb": "트윈 장면 파일(scene.glb)", "tags.csv": "태그 표(CSV)"}


def root_of(work_root: Path) -> Path:
    return Path(work_root) / "_scenes"


def scene_dir(work_root: Path, name: str) -> Path:
    n = safe_name(name, "")
    if not n:
        raise UiError("장면 이름이 비었거나 쓸 수 없는 글자뿐임")
    return root_of(work_root) / n


def write_tags(scene: dict, path: Path) -> int:
    """부품 노드마다 한 줄(node_id,name,dwg_no,tag,label,warn,alarm). 태그를 넣은 부품 수를 돌려준다."""
    n = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["node_id", "name", "dwg_no", "tag", "label", "warn", "alarm"])
        for nd in SC.parts(scene):
            tag = (nd.get("tag") or "").strip()
            n += bool(tag)
            # 태그가 빈 줄은 설명·기준값도 비운다(빈 태그 + 설명 = 트윈의 bad_row 경고, D-192)
            w.writerow([nd["id"], nd.get("name") or "", nd.get("dwg_no") or "", tag, (nd.get("label") or "") if tag else "",
                        nd.get("warn", "") if tag else "", nd.get("alarm", "") if tag else ""])
    return n


def save(work_root: Path, name: str, scene: dict) -> dict:
    d = scene_dir(work_root, name)
    r = SC.check(scene)
    if r["errors"]:
        raise UiError("장면 검사 실패: " + ", ".join(f"{a}({b})" for a, b in r["errors"][:6]))
    s = SC.normalize(scene)
    from ..scene import build as SB   # CadQuery를 쓸 때만 읽는다
    d.mkdir(parents=True, exist_ok=True)
    rep = SB.export_all(s, d)
    tagged = write_tags(s, d / "tags.csv")
    errs = {w["file"]: w["error"] for w in rep["warnings"]}
    files = []
    for nm, lb in FILES.items():
        p = d / nm
        ok = p.exists() and (nm not in rep["files"] or rep["files"][nm])
        files.append({"name": nm, "label": lb, "ok": ok, "kb": round(p.stat().st_size / 1024, 1) if ok else 0,
                      "error": errs.get(nm)})
    n_parts = len(SC.parts(s))
    no_dwg = sum(1 for n in SC.parts(s) if not (n.get("dwg_no") or "").strip())
    out = {"name": d.name, "dir": str(d), "files": files, "parts": n_parts, "tagged": tagged, "no_dwg": no_dwg,
           "untagged": n_parts - tagged, "warnings": [list(w) for w in r["warnings"]],
           "twin_url": f"/twin?path={quote(str(d / 'scene.glb'))}&tags={quote(str(d / 'tags.csv'))}"}
    (d / "save.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def listing(work_root: Path) -> list:
    out = []
    r = root_of(work_root)
    for f in sorted(r.glob("*/scene.json")) if r.exists() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            out.append({"name": f.parent.name, "parts": sum(1 for n in s.get("nodes", []) if n.get("kind") == "part")})
        except (OSError, ValueError):
            continue
    return out


def load(work_root: Path, name: str) -> dict:
    d = scene_dir(work_root, name)
    f = d / "scene.json"
    if not f.exists():
        raise UiError(f"저장한 장면이 없음: {d.name}")
    try:
        s = SC.load(f)
    except SC.SceneError as e:
        raise UiError(f"장면 파일 검사 실패: {e}")
    saved = None
    if (d / "save.json").exists():
        try:
            saved = json.loads((d / "save.json").read_text(encoding="utf-8"))
        except ValueError:
            saved = None
    return {"scene": s, "saved": saved, "warnings": [list(w) for w in SC.check(s)["warnings"]]}


def file_path(work_root: Path, name: str, file: str) -> Path:
    if file not in FILES:
        raise UiError("내려받을 수 없는 파일 이름")
    p = scene_dir(work_root, name) / file
    if not p.exists():
        raise UiError(f"아직 없음: {file}")
    return p


def from_assembly(assembly_dir: Optional[Path], models: Optional[Path], name: str) -> dict:
    from ..scene import inlet as SI
    if assembly_dir is None or not (Path(assembly_dir) / "assembly.json").exists():
        raise UiError("조립 결과(assembly.json)가 없음")
    rep = json.loads((Path(assembly_dir) / "assembly.json").read_text(encoding="utf-8"))
    return SC.normalize(SI.from_assembly(rep, Path(assembly_dir), models, name))
