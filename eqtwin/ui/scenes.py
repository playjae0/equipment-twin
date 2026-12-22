"""장면 편집기 저장소: <작업 폴더>/_scenes/<이름>/scene.json + 내보낸 파일(삼면도 DXF·STEP·glb) + 태그 표(tags.csv).

편집기가 보낸 장면을 검사(필수 항목만 오류)한 뒤 scene.build.export_all로 내보내고, 노드에 넣은 태그로
트윈 화면용 태그 표를 만든다. 트윈 화면은 scene.glb + tags.csv를 R30 규칙 그대로 연다.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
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


UL_MAX_MB = 30
UL_EXT = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "BMP": ".bmp"}


def upload_underlay(work_root: Path, file_name: str, data: bytes) -> dict:
    """밑그림 그림을 _scenes/_uploads/<내용 해시>.<확장자>에 둔다. 그림이 아니면 거절. 저장할 때 장면 폴더로 복사된다."""
    if len(data) > UL_MAX_MB * 1024 * 1024:
        raise UiError(f"그림이 너무 큼: {len(data) / 1048576:.0f}MB > {UL_MAX_MB}MB")
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.verify()
        im = Image.open(io.BytesIO(data))
        fmt, px = im.format, [int(im.size[0]), int(im.size[1])]
    except Exception:   # noqa: BLE001 - 무엇이든 그림이 아니면 같은 안내
        raise UiError(f"그림 파일이 아님: {file_name}")
    if fmt not in UL_EXT:
        raise UiError(f"받지 않는 그림 형식: {fmt} (PNG·JPG·GIF·BMP)")
    d = root_of(work_root) / "_uploads"
    d.mkdir(parents=True, exist_ok=True)
    f = d / (hashlib.sha256(data).hexdigest()[:16] + UL_EXT[fmt])
    if not f.exists():
        f.write_bytes(data)
    return {"path": "_uploads/" + f.name, "px": px}


def underlay_path(work_root: Path, name: str, path: str) -> Path:
    """밑그림 그림 파일: 저장 전 _uploads/<파일>, 저장 뒤 장면 폴더의 underlays/<파일>. 다른 경로는 거절."""
    head, _, base = path.partition("/")
    if head not in ("_uploads", "underlays") or not base or "/" in base or "\\" in base or base.startswith("."):
        raise UiError("밑그림 경로가 아님")
    p = (root_of(work_root) / "_uploads" / base) if head == "_uploads" else (scene_dir(work_root, name) / "underlays" / base)
    if not p.exists():
        raise UiError(f"밑그림 그림이 없음: {base}")
    return p


def _keep_underlays(work_root: Path, d: Path, scene: dict) -> None:
    """올린 그림(_uploads)을 장면 폴더 underlays/로 복사하고 경로를 바꾼다(장면 폴더만 옮겨도 그림이 따라감)."""
    for u in scene.get("underlays") or []:
        path = str(u.get("path", ""))
        if path.startswith("_uploads/"):
            src = underlay_path(work_root, d.name, path)
            (d / "underlays").mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, d / "underlays" / src.name)
            u["path"] = "underlays/" + src.name


def save(work_root: Path, name: str, scene: dict) -> dict:
    d = scene_dir(work_root, name)
    r = SC.check(scene)
    if r["errors"]:
        raise UiError("장면 검사 실패: " + ", ".join(f"{a}({b})" for a, b in r["errors"][:6]))
    s = SC.normalize(scene)
    d.mkdir(parents=True, exist_ok=True)
    _keep_underlays(work_root, d, s)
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
           "scene": s,
           "twin_url": f"/twin?path={quote(str(d / 'scene.glb'))}&tags={quote(str(d / 'tags.csv'))}"}
    (d / "save.json").write_text(json.dumps({k: v for k, v in out.items() if k != "scene"}, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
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


def step_files(work_root: Path, limit: int = 300) -> list:
    """작업 폴더 안의 STEP(작업대 부품 모델·조립 결과·편집기 저장본). 정밀 부품 끼워 넣기(E7) 목록."""
    out = []
    for p in sorted(Path(work_root).glob("**/*.st*p")):
        if p.suffix.lower() not in (".step", ".stp") or "_scenes" in p.parts and p.name == "scene.step":
            continue
        rel = p.relative_to(work_root)
        out.append({"path": str(p), "label": " / ".join(rel.parts[-4:])})
        if len(out) >= limit:
            break
    return out


def insert_ref(work_root: Path, extra_roots: list, scene: dict, node: str, path: str) -> dict:
    """노드 형상을 STEP 참조로(E7). 파일은 작업 폴더나 도면 폴더 안의 .step·.stp만."""
    from ..scene import cad_link as CL
    p = Path(path).expanduser().resolve()
    roots = [Path(work_root).resolve()] + [Path(r).resolve() for r in extra_roots if r]
    if p.suffix.lower() not in (".step", ".stp") or not p.exists():
        raise UiError("STEP 파일(.step·.stp)이 아니거나 없음")
    if not any(p == r or r in p.parents for r in roots):
        raise UiError("작업 폴더·도면 폴더 밖의 파일은 쓸 수 없음")
    r = SC.check(scene)
    if r["errors"]:
        raise UiError("장면 검사 실패: " + ", ".join(f"{a}({b})" for a, b in r["errors"][:6]))
    s = SC.normalize(scene)
    try:
        n = CL.insert_ref(s, node, p, source="ref_inserted")
    except ValueError as e:
        raise UiError(str(e))
    except Exception as e:   # noqa: BLE001 - STEP을 못 읽음
        raise UiError(f"STEP을 읽지 못함: {type(e).__name__}")
    return {"scene": s, "node": n}


def from_assembly(assembly_dir: Optional[Path], models: Optional[Path], name: str) -> dict:
    from ..scene import inlet as SI
    if assembly_dir is None or not (Path(assembly_dir) / "assembly.json").exists():
        raise UiError("조립 결과(assembly.json)가 없음")
    rep = json.loads((Path(assembly_dir) / "assembly.json").read_text(encoding="utf-8"))
    return SC.normalize(SI.from_assembly(rep, Path(assembly_dir), models, name))


# ---- E8 LLM 초안(실험) --------------------------------------------------------------------------------------
def upload_draft_input(work_root: Path, file_name: str, data: bytes) -> dict:
    """초안 입력 파일: PPT(.pptx)는 도형을 읽어 확인한 뒤 _uploads/<해시>.pptx, 그림은 밑그림과 같은 곳."""
    if file_name.lower().endswith(".pptx"):
        from ..scene import pptread
        try:
            sh = pptread.read_pptx(data)
        except pptread.PptError as e:
            raise UiError(str(e))
        d = root_of(work_root) / "_uploads"
        d.mkdir(parents=True, exist_ok=True)
        f = d / (hashlib.sha256(data).hexdigest()[:16] + ".pptx")
        if not f.exists():
            f.write_bytes(data)
        return {"path": "_uploads/" + f.name, "kind": "ppt", "shapes": len(sh["shapes"]), "warnings": sh["warnings"]}
    r = upload_underlay(work_root, file_name, data)
    return dict(r, kind="image")


def draft(work_root: Path, client, kind: str, path: str = "", dims: bool = False, text: str = "", name: str = "") -> dict:
    """그림·PPT·설명 글 → 장면 초안(실험). LLM이 없거나 실패해도 자리 상자 장면과 경고를 준다(빈 장면 없음)."""
    import time
    from ..llm.calls import CallLog, Caller
    from ..scene import draft as D, pptread
    image, shapes = None, None
    if kind == "text":
        unit = "text"
        if not text.strip():
            raise UiError("설명 글을 넣으세요")
    else:
        p = underlay_path(work_root, "", path)
        if not p.exists():
            raise UiError(f"입력 파일이 없음: {path}")
        if kind == "ppt" or p.suffix.lower() == ".pptx":
            unit = "ppt"
            try:
                shapes = pptread.read_pptx(p.read_bytes())
            except pptread.PptError as e:
                raise UiError(str(e))
            image = pptread.render_png(shapes)
        else:
            unit = "dims" if dims else "nodims"
            image = p.read_bytes()
    caller = None
    if client is not None:
        d = root_of(work_root) / "_drafts" / time.strftime("%Y%m%d_%H%M%S")
        d.mkdir(parents=True, exist_ok=True)
        caller = Caller(client, CallLog(d, getattr(client, "name", "llm")))
    r = D.run_draft(caller, unit, image=image, text=text, shapes=shapes, name=name, file=path.split("/")[-1])
    return {"scene": r["scene"], "warnings": r["warnings"], "warning_text": r["warning_text"], "calls": r["calls"],
            "check": r["check"], "unit": unit}
