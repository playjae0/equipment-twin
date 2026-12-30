"""설비에서 선택한 형상만 별도 GLB로 보관한다. 생성 코드는 실행하지 않는다."""
import ast
import tokenize
import json
import re
import secrets
import shutil
import struct
import tempfile
import time
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse

from ..make import dims
from .files import UiError
from .library import _read, _write
from .shelf import folder


def extract(raw, chosen):
    """eqtwin.make.build 형식 전용. 선택한 노드가 참조하는 버퍼만 복사한다."""
    magic, version, size, length, tag = struct.unpack_from("<5I", raw)
    if (magic, version, size, tag) != (0x46546C67, 2, len(raw), 0x4E4F534A):
        raise UiError("설비 GLB 형식을 확인해 주세요")
    g = json.loads(raw[20:20+length])
    start = 28 + length
    binary = bytearray()
    mesh_ids, mat_ids = {}, {}
    accessors, views, nodes, meshes = [], [], [], []
    source = [n for n in g["nodes"] if "mesh" in n and n["name"] in chosen]
    if len(source) != len(chosen):
        raise UiError("부품 목록과 3D가 다릅니다. 설비를 다시 열어 주세요.")

    def copy_buffer(index):
        acc = g["accessors"][index].copy()
        view = g["bufferViews"][acc["bufferView"]].copy()
        pos = start + view.get("byteOffset", 0)
        end = pos + view["byteLength"]
        if not start <= pos < end <= len(raw):
            raise UiError("부품 형상 데이터가 손상되었습니다")
        binary.extend(bytes(-len(binary) % 4))
        view["byteOffset"] = len(binary)
        binary.extend(raw[pos:end])
        acc["bufferView"] = len(views)
        views.append(view)
        accessors.append(acc)
        return len(accessors) - 1

    for n in source:
        m = n["mesh"]
        if m not in mesh_ids:
            mesh_ids[m] = len(meshes)
            mesh = g["meshes"][m]
            for prim in mesh["primitives"]:
                mat = prim["material"]
                prim["material"] = mat_ids.setdefault(mat, len(mat_ids))
                prim["attributes"] = {k: copy_buffer(v) for k, v in prim["attributes"].items()}
                prim["indices"] = copy_buffer(prim["indices"])
            meshes.append(mesh)
        nodes.append(dict(n, mesh=mesh_ids[m]))
    root = dict(g["nodes"][0], children=list(range(1, len(nodes)+1)))
    binary.extend(bytes(-len(binary) % 4))
    g.update(nodes=[root, *nodes], meshes=meshes, accessors=accessors, bufferViews=views,
             materials=[g["materials"][i] for i in mat_ids], buffers=[{"byteLength": len(binary)}])
    data = json.dumps(g, ensure_ascii=False, separators=(",", ":")).encode()
    data += b" " * (-len(data) % 4)
    return (struct.pack("<5I", magic, 2, 28 + len(data) + len(binary), len(data), tag) + data +
            struct.pack("<2I", len(binary), 0x004E4942) + binary)


def reference(src, parts, selection):
    """생성 당시 파일만 읽는다. 수정 중인 계획이나 원본 코드 전체는 보관하지 않는다."""
    selected = [parts[i] for i in selection]
    data = {"items": [{k: p[k] for k in ("id", "name", "why", "motion", "fn") if k in p}
                      | {"instance": selection[p["id"]]} for p in selected],
            "dimensions": [], "shared": [], "missing": [], "code": ""}
    functions = {p["fn"] for p in selected if p.get("fn")}
    data["shared"] = sorted({p["fn"] for p in parts.values()
                             if p.get("fn") in functions and p["id"] not in selection})
    file = src / "code" / "unit.py"
    definitions = {}
    try:
        code = file.read_text("utf-8")
        tree = ast.parse(code)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name != "build":
                definitions[node.name] = node
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                definitions[node.targets[0].id] = node
        pending = list(functions)
        used = set()
        while pending:
            key = pending.pop()
            if key in used or key not in definitions:
                continue
            used.add(key)
            pending.extend(n.id for n in ast.walk(definitions[key])
                           if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
        lines = code.splitlines()
        nodes = {definitions[k] for k in used}
        nodes.update(n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom)))
        data["code"] = "\n\n".join("\n".join(lines[n.lineno-1:n.end_lineno])
                                     for n in tree.body if n in nodes)
        data["dimensions"] = [{k: v for k, v in d.items() if k != "fns"}
                              for d in dims.find(code) if functions.intersection(d["fns"])]
    except (OSError, SyntaxError, ValueError, RecursionError, tokenize.TokenError):
        definitions = {}
        data["code"] = ""
    data["missing"] = [p["name"] for p in selected
                       if not isinstance(definitions.get(p.get("fn")), ast.FunctionDef)]
    return data


def snapshot(lib, request):
    uid = request.get("unit")
    if not isinstance(uid, str):
        raise UiError("원본 설비를 선택해 주세요")
    src = lib._dir("units", uid)
    u = _read(src / "unit.json")
    if lib._busy(uid) or not u["rev"] or request.get("rev") != u["rev"]:
        raise UiError("만드는 중이거나 설비 판이 바뀌었습니다. 다시 열어 주세요.")
    parts = {p["id"]: p for p in _read(src / "parts.json")["parts"]}
    selection = request.get("selection")
    if not isinstance(selection, dict) or not selection or not selection.keys() <= parts.keys():
        raise UiError("보관할 부품을 선택해 주세요")
    chosen, boxes, items = set(), [], []
    for pid, which in selection.items():
        p = parts[pid]
        indices = range(len(p["nodes"]))
        if which != "all":
            if type(which) is not int or which not in indices:
                raise UiError("반복 부품의 위치를 확인해 주세요")
            indices = [which]
        names = [p["nodes"][i] for i in indices]
        chosen.update(names)
        boxes.extend(p["boxes"][i] for i in indices)
        items.append({k: p[k] for k in ("id", "name", "mat", "basis", "fn", "no") if k in p} | {"nodes": names})
    if not boxes:
        raise UiError("선택한 부품의 형상이 없습니다")
    size = [round(max(b[1][i] for b in boxes) - min(b[0][i] for b in boxes), 2) for i in range(3)]
    asset = {"id": "p-" + secrets.token_hex(8), "unit": uid, "rev": u["rev"], "source": u["name"],
             "kind": "유닛" if len(items) > 1 else "부품", "size": size, "count": len(chosen),
             "items": items, "at": time.time(), **metadata(request)}
    glb = extract((src / "unit.glb").read_bytes(), chosen)
    root = lib.root / "parts"
    root.mkdir(exist_ok=True)
    temp = Path(tempfile.mkdtemp(dir=root, prefix=".saving-"))
    try:
        (temp / "part.glb").write_bytes(glb)
        ref = reference(src, parts, selection)
        asset["hasCode"] = bool(ref["code"])
        asset["dimCount"] = len(ref["dimensions"])
        snippet = ref.pop("code")
        if snippet:
            (temp / "excerpt.txt").write_text(snippet, encoding="utf-8")
        _write(temp / "reference.json", ref)
        _write(temp / "part.json", asset)
        temp.rename(root / asset["id"])
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    return asset


def metadata(body):
    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise UiError("이름을 1~80자로 입력해 주세요")
    return {"name": name.strip(), "dir": folder(body.get("dir", ""))}


def add_part_routes(app, lib):
    root = lib.root / "parts"

    def location(pid):
        if not re.fullmatch("p-[0-9a-f]{16}", pid) or not (root / pid / "part.json").is_file():
            raise HTTPException(404, "저장한 부품을 찾지 못했습니다")
        return root / pid

    from .reuse import add_reuse_routes
    add_reuse_routes(app, lib, location)

    @app.get("/api/parts")
    def listing():
        with lib.lock:
            rows = [_read(p) for p in root.glob("p-*/part.json")]
            return sorted(rows, key=lambda r: -r["at"])

    @app.post("/api/parts")
    def create(body: dict):
        with lib.lock:
            return snapshot(lib, body)

    @app.get("/api/parts/{pid}/reference")
    def get_reference(pid: str, code: bool = False):
        with lib.lock:
            file = location(pid) / "reference.json"
            if not file.exists():
                return {}
            data = _read(file)
            excerpt = file.with_name("excerpt.txt")
            if code and excerpt.exists():
                data["code"] = excerpt.read_text("utf-8")
            return data

    @app.get("/api/parts/{pid}/glb")
    def shape(pid: str):
        return FileResponse(location(pid) / "part.glb", media_type="model/gltf-binary", filename=pid + ".glb")

    @app.patch("/api/parts/{pid}")
    def edit(pid: str, body: dict):
        with lib.lock:
            path = location(pid) / "part.json"
            row = _read(path)
            row.update(metadata(row | body))
            _write(path, row)
            return row

    @app.delete("/api/parts/{pid}")
    def remove(pid: str):
        with lib.lock:
            path = location(pid)
            if lib.shelf.linked(pid):
                raise UiError("지식 저장소에서 참고 연결을 먼저 해제해 주세요.")
            trash = lib.root / "trash"
            trash.mkdir(exist_ok=True)
            path.rename(trash / pid)
            return {"id": pid}
