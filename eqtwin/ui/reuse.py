"""보관 시점의 함수 발췌를 제한 실행하고 확인한 결과만 별도 설비로 저장한다."""
import ast
import json
import struct
import secrets
import shutil
import tempfile
import textwrap
import time
from pathlib import Path

from fastapi.responses import FileResponse

from ..make import dims
from ..make.build import run_unit
from .files import UiError
from .library import _hash, _read, _write


def geometry(file, names):
    """우리 GLB의 노드별 배치와 메시 버퍼를 읽는다. 이름과 버퍼 순서는 비교에서 제외한다."""
    raw = file.read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + size])
    nodes = {n["name"]: n for n in doc["nodes"] if "mesh" in n}

    def buffer(index):
        a = doc["accessors"][index]
        view = doc["bufferViews"][a["bufferView"]]
        start = 28 + size + view.get("byteOffset", 0)
        return memoryview(raw)[start:start + view["byteLength"]]

    for name in names:
        node = nodes[name]
        primitive = doc["meshes"][node["mesh"]]["primitives"][0]
        yield (node.get("matrix", [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]),
               buffer(primitive["attributes"]["POSITION"]), buffer(primitive["indices"]))


def unchanged(before, after, items, parts, shift):
    src = [node for item in items for node in item["nodes"]]
    dst = [node for item in parts for node in item["nodes"]]
    if len(src) != len(dst):
        return False
    for a, b in zip(geometry(before, src), geometry(after, dst)):
        if a[1:] != b[1:]:
            return False
        if any(abs(y - x - (shift[i - 12] if 12 <= i < 15 else 0)) > 1e-6
               for i, (x, y) in enumerate(zip(a[0], b[0]))):
            return False
    return True


def compose(code, ref, values, shift, target):
    if not isinstance(values, dict) or not values.keys() <= {d["name"] for d in ref["dimensions"]}:
        raise UiError("보관한 치수만 변경할 수 있습니다")
    if not isinstance(shift, list) or len(shift) != 3 or not all(
            type(n) in (int, float) and abs(n) <= 1e6 for n in shift):
        raise UiError("이동량을 mm 단위 숫자 세 개로 입력하세요")
    try:
        code = dims.put(code, values)
    except ValueError as e:
        raise UiError(str(e)) from e
    tag = secrets.token_hex(5)
    fn = "g_saved_" + tag
    groups = {}
    for p in ref["items"]:
        groups.setdefault(p["fn"], {})[p["id"]] = p["instance"]
    calls = []
    for name, members in groups.items():
        if not name.isidentifier() or not name.startswith("g_"):
            raise UiError("독립적으로 호출할 생성 함수가 없습니다")
        calls.append(f"    collect_saved({name}(), {members!r})")
    base = ""
    if target:
        builds = [n for n in ast.parse(target).body if isinstance(n, ast.FunctionDef) and n.name == "build"]
        if len(builds) != 1:
            raise UiError("대상 설비의 build 함수를 확인해 주세요")
        lines = target.splitlines()
        i = builds[0].lineno - 1
        lines[i] = lines[i].replace("build", "base_" + tag, 1)
        target = "\n".join(lines)
        base = f"list(base_{tag}()) + "
    return f"""{target}

def {fn}():
    import cadquery as cq
    import math
{textwrap.indent(code, '    ')}

    saved = []
    delta = cq.Location(cq.Vector(*{shift!r}))
    def collect_saved(rows, wanted):
        for part in rows:
            key = part["id"]
            if key not in wanted:
                continue
            item = dict(part)
            at = item.get("at") or [cq.Location()]
            if not isinstance(at, (list, tuple)) or isinstance(at[0], (float, int)):
                at = [at]
            places = []
            for pos in at:
                if isinstance(pos, (tuple, list)):
                    pos = cq.Vector(*pos)
                places.append(cq.Location(pos) if isinstance(pos, cq.Vector) else pos)
            index = wanted[key]
            if index != "all":
                places = [places[index]]
            item["at"] = [delta * loc for loc in places]
            item["id"] = "saved_{tag}_" + key
            item["fn"] = "{fn}"
            saved.append(item)
{chr(10).join(calls)}
    return saved


def build():
    return {base}{fn}()
""", "saved_" + tag + "_"


def add_reuse_routes(app, lib, location):
    trials = {}

    def purge():
        for key, trial in list(trials.items()):
            if time.monotonic() - trial["time"] > 1800:
                trials.pop(key)["tmp"].cleanup()

    def target_data(uid):
        if not uid:
            return "", None
        if not isinstance(uid, str):
            raise UiError("대상 설비를 다시 선택하세요")
        d = lib._dir("units", uid)
        f = d / "code/unit.py"
        if lib._busy(uid) or not f.exists():
            raise UiError("생성이 완료된 대상 설비를 선택하세요")
        return f.read_text("utf8"), _hash([_read(d / "unit.json"), _read(d / "plan.json")])

    @app.post("/api/parts/{pid}/preview")
    def preview(pid: str, body: dict):
        with lib.lock:
            purge()
            folder = location(pid)
            ref = _read(folder / "reference.json")
            if not ref or ref["missing"] or not (folder / "excerpt.txt").exists():
                raise UiError("생성 함수가 없는 보관본입니다. 생성 정보 참고만 가능합니다.")
            uid = body.get("unit") or ""
            target, sig = target_data(uid)
            old = _read(lib._dir("units", uid) / "parts.json")["parts"] if uid else []
            code, prefix = compose((folder / "excerpt.txt").read_text("utf8"), ref,
                                   body.get("values", {}), body.get("shift", [0, 0, 0]), target)
        tmp = tempfile.TemporaryDirectory(prefix="eqt-reuse-")
        out = Path(tmp.name)
        try:
            result = run_unit(code, out, timeout_s=120)
            if not result.ok:
                raise UiError("독립 재현 실패 · " + str(result.error)[:300])
            parts = _read(out / "parts.json")["parts"]
            added = parts[len(old):]
            if parts[:len(old)] != old or len(added) != len(ref["items"]) or {
                    p["id"] for p in added} != {prefix + p["id"] for p in ref["items"]}:
                raise UiError("기존 형상이나 선택한 구성과 달라 저장하지 않았습니다.")
            if uid and not unchanged(lib._dir("units", uid) / "unit.glb", out / "unit.glb",
                                     old, parts[:len(old)], [0, 0, 0]):
                raise UiError("대상 설비의 기존 형상이 달라 배치를 중단했습니다")
            if not body.get("values"):
                items = _read(folder / "part.json")["items"]
                if not unchanged(folder / "part.glb", out / "unit.glb", items, added,
                                 body.get("shift", [0, 0, 0])):
                    raise UiError("보관한 형상과 재현 결과가 달라 배치를 중단했습니다")
            token = secrets.token_hex(16)
            with lib.lock:
                purge()
                if len(trials) >= 6:
                    trials.pop(next(iter(trials)))["tmp"].cleanup()
                trials[token] = dict(tmp=tmp, time=time.monotonic(), uid=uid, sig=sig, added=added, pid=pid)
            return {"token": token, "count": sum(len(p["nodes"]) for p in added)}
        except Exception:
            tmp.cleanup()
            raise

    def trial_for(token):
        purge()
        if token not in trials:
            raise UiError("미리보기가 만료됐습니다. 다시 확인하세요")
        return trials[token]

    @app.get("/api/part-preview/{token}")
    def view(token: str):
        with lib.lock:
            return FileResponse(Path(trial_for(token)["tmp"].name) / "unit.glb", media_type="model/gltf-binary")

    @app.post("/api/part-preview/{token}/save")
    def save(token: str, body: dict):
        with lib.lock:
            t = trial_for(token)
            uid = t["uid"]
            if target_data(uid)[1] != t["sig"]:
                raise UiError("대상 설비가 바뀌었습니다. 다시 미리 보세요")
            row = _read(location(t["pid"]) / "part.json")
            name = str(body.get("name") or "").strip()[:80] or row["name"]
            unit = lib.copy_unit(uid, name) if uid else lib.new_unit(name, "", [])
            d = lib._dir("units", unit["id"])
            try:
                plan = unit["plan"] or {"machine": name, "parts": []}
                for p in t["added"]:
                    plan["parts"].append(dict(id=p["id"], name=p["name"], seen=True, conf="높음",
                                              qty=len(p["nodes"]), why="부품 보관함 · " + row["name"]))
                _write(d / "plan.json", plan)
                for filename in ("thumb.png", "question.json", "plan_match.json"):
                    (d / filename).unlink(missing_ok=True)
                lib._publish(d, {"folder": t["tmp"].name}, plan, [], {}, keep=True)
                u = _read(d / "unit.json")
                if not uid or not unit["stale"]:
                    u["made_sig"] = _hash(lib._source(u))
                    u["made_plan"] = _hash(plan)
                if not uid:
                    u["plan_sig"] = u["made_sig"]
                u["step"] = 5
                n = u["vers"][0]["n"] + 1 if u["vers"] else 1
                lib._put(d, d / "versions" / str(n))
                lib._version(u, "부품 배치 · " + row["name"], n)
                _write(d / "unit.json", u)
            except Exception:
                shutil.rmtree(d)
                raise
            trials.pop(token)["tmp"].cleanup()
            return {"id": d.name}
