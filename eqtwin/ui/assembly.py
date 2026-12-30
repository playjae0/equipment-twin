"""유닛 배치는 원본 설비를 수정하지 않고 위치와 방향만 기록한다."""
import re
import secrets
import time

from .files import UiError
from .library import _read, _write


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
            root.mkdir(exist_ok=True)
            data.update(id=key, at=time.time())
            _write(path, data)
            return data
