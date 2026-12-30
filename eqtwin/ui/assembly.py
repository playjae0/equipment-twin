"""유닛 배치는 원본 설비를 수정하지 않고 위치와 방향만 기록한다."""
import re
import secrets
import time

from .files import UiError
from .library import _read, _write


def mount_data(value, count):
    if not isinstance(value, dict):
        raise UiError("장착 정보를 확인하세요")
    parent, part, scale = (value.get(k) for k in ("parent", "part", "scale"))
    if (type(parent) is not int or not 0 <= parent < count or not isinstance(part, str)
            or not part.strip() or type(scale) not in (int, float) or not 0 < scale <= 1e7):
        raise UiError("장착할 유닛과 부품을 확인하세요")
    mount = dict(parent=parent, part=part, scale=scale)
    for key in ("point", "normal", "basePoint", "baseNormal"):
        v = value.get(key)
        if (not isinstance(v, list) or len(v) != 3 or
                not all(type(x) in (int, float) and abs(x) <= 1e7 for x in v)):
            raise UiError("장착점 좌표를 확인하세요")
        if key in ("normal", "baseNormal") and abs(sum(x*x for x in v) - 1) > 1e-5:
            raise UiError("장착면 방향을 확인하세요")
        mount[key] = v
    return mount


def validate(body):
    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise UiError("배치 이름을 1~80자로 입력하세요")
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise UiError("유닛을 하나 이상 놓으세요")
    result = []
    for row in items:
        if not isinstance(row, dict) or not re.fullmatch(r"u(?:-[0-9a-f]{8}|[0-9]+)", str(row.get("unit"))):
            raise UiError("유닛을 다시 선택하세요")
        pose = row.get("pose")
        if (not isinstance(pose, list) or len(pose) != 7 or
                not all(type(v) in (float, int) and abs(v) <= 1e7 for v in pose) or pose[-1] <= 0):
            raise UiError("위치·각도와 양수 배율을 확인하세요")
        result.append({"unit": row["unit"], "rev": row.get("rev"), "pose": pose})
        if "mount" in row:
            result[-1]["mount"] = mount_data(row["mount"], len(items))
    checked = set()
    for index in range(len(result)):
        chain = set()
        while index not in checked and "mount" in result[index]:
            if index in chain:
                raise UiError("자기 자신이나 하위 유닛에 장착할 수 없습니다")
            chain.add(index)
            index = result[index]["mount"]["parent"]
        checked.update(chain)
    return {"name": name.strip(), "items": result}


def add_assembly_routes(app, lib):
    root = lib.root / "assemblies"

    @app.get("/api/assemblies")
    def index():
        with lib.lock:
            return sorted((_read(p) for p in root.glob("a-*.json")), key=lambda row: -row["at"])

    @app.post("/api/assemblies")
    def save(body: dict):
        data = validate(body)
        with lib.lock:
            key = body.get("id") or "a-" + secrets.token_hex(8)
            if not isinstance(key, str) or not re.fullmatch("a-[0-9a-f]{16}", key):
                raise UiError("배치 ID를 확인하세요")
            path = root / (key + ".json")
            if body.get("id"):
                current = _read(path)
                if not current or current["at"] != body.get("at"):
                    raise UiError("다른 곳에서 변경된 배치입니다. 새 이름으로 저장하세요")
            for row in data["items"]:
                uid = row["unit"]
                if uid.startswith("u-"):
                    folder = lib._dir("units", uid)
                    source = _read(folder / "unit.json")
                    if (not source.get("rev") or source["rev"] != row["rev"]
                            or lib._busy(uid) or not (folder / "unit.glb").is_file()):
                        raise UiError("원본 형상이 변경되었거나 생성 중입니다. 다시 열어 주세요")
                else:
                    row["rev"] = 0
            for row in data["items"]:
                mount = row.get("mount")
                if not mount:
                    continue
                uid = data["items"][mount["parent"]]["unit"]
                if uid.startswith("u-"):
                    parts = _read(lib._dir("units", uid) / "parts.json")["parts"]
                    if not any(p["id"] == mount["part"] for p in parts):
                        raise UiError("장착 부품이 현재 설비에 없습니다. 다시 선택하세요")
            root.mkdir(parents=True, exist_ok=True)
            data.update(id=key, at=time.time())
            _write(path, data)
            return data
