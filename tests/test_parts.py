"""선택 보관은 생성 모델 없이 현재 설비의 형상에서만 추출한다."""
import json
import struct

from fastapi.testclient import TestClient

from eqtwin.make.build import run_unit
from eqtwin.ui.app import create_app
from test_ih_make3d import CODE


def test_saved_parts(tmp_path):
    cfg = {"ui": {"library_dir": str(tmp_path)}}
    app = create_app(cfg)
    with TestClient(app) as c:
        uid = c.post("/api/units", json={"name": "시험 장비"}).json()["id"]
        d = tmp_path / "units" / uid
        assert run_unit(CODE, d).ok
        meta = d / "unit.json"
        meta.write_text(json.dumps(dict(json.loads(meta.read_text("utf8")), rev=1)), "utf8")
        (d / "code").mkdir(exist_ok=True)
        (d / "code/unit.py").write_text("R = 4  # 반지름 (mm)\n" + CODE.replace("circle(4)", "circle(R)"), "utf8")
        raw = (d / "unit.glb").read_bytes()
        body = dict(name="지지대", unit=uid, rev=1, selection={"post": 2}, dir="검사/지지")
        for changes in [{"rev": 2}, {"selection": {"post": 4}}, {"selection": {"missing": "all"}}, {"dir": "../x"}]:
            assert c.post("/api/parts", json=body | changes).status_code == 400
        part = c.post("/api/parts", json=body).json()
        assert part["kind"] == "부품" and part["count"] == 1 and part["items"][0]["nodes"] == ["post__03"]
        pid = part["id"]
        path = "/api/parts/" + pid
        assert part["hasCode"] and part["dimCount"] == 1 and "code" not in part
        info = c.get(path + "/reference").json()
        assert info["shared"] == ["g_frame"] and "code" not in info
        assert info["items"][0]["instance"] == 2 and info["dimensions"][0]["value"] == 4
        binary = c.get(path + "/glb").content
        assert len(binary) < len(raw)
        n = struct.unpack_from("<I", binary, 12)[0]
        doc = json.loads(binary[20:20+n])
        assert [m["name"] for m in doc["meshes"]] == ["post"]
        assert doc["nodes"][1]["mesh"] == 0 and doc["nodes"][1]["name"] == "post__03"
        assert doc["buffers"][0]["byteLength"] == len(binary)-28-n
        assert all(v["byteLength"] + v["byteOffset"] <= len(binary)-28-n for v in doc["bufferViews"])
        group = c.post("/api/parts", json=body | {"selection": {"base": "all", "post": "all"}}).json()
        assert group["kind"] == "유닛" and group["count"] == 5
        assert c.patch(path, json={"dir": "공용", "name": "기둥"}).json()["name"] == "기둥"
        assert (d / "unit.glb").read_bytes() == raw
        assert c.delete("/api/units/" + uid).is_success
    with TestClient(create_app(cfg)) as c:
        assert len(c.get("/api/parts").json()) == 2
        assert c.post(path + "/preview", json={"values": {"R": -2}}).status_code == 400
        assert c.post(path + "/preview", json={"values": {"unknown": 1}}).status_code == 400
        result = c.post(path + "/preview", json={"shift": [10, 0, 0], "values": {"R": 6}})
        assert result.is_success, result.text
        preview = "/api/part-preview/" + result.json()["token"]
        assert result.json()["count"] == 1
        glb = c.get(preview).content
        assert glb.startswith(b"glTF")
        saved = c.post(preview + "/save", json={"name": "단독"}).json()["id"]
        assert c.post(preview + "/save", json={}).status_code == 400
        first = tmp_path / "units" / saved
        assert (first / "unit.glb").read_bytes() == glb
        single = json.loads((first / "parts.json").read_text("utf8"))["parts"]
        assert len(single) == 1 and single[0]["boxes"] == [[[94, -26, 10], [106, -14, 40]]]
        group_path = "/api/parts/" + group["id"]
        trial = c.post(group_path + "/preview", json={"shift": [0, 30, 10]})
        assert trial.is_success and trial.json()["count"] == 5, trial.text
        result = c.post(path + "/preview", json={"unit": saved})
        assert result.is_success, result.text
        preview = "/api/part-preview/" + result.json()["token"]
        copy = c.post(preview + "/save", json={}).json()["id"]
        assert copy != saved and (first / "unit.glb").read_bytes() == glb
        combined = json.loads((tmp_path / "units" / copy / "parts.json").read_text("utf8"))["parts"]
        assert len(combined) == 2 and combined[0] == single[0]
        assert combined[1]["boxes"] == [[[86, -24, 10], [94, -16, 40]]]
        ref = c.get(path + "/reference?code=true").json()
        assert "def g_frame" in ref["code"] and "R = 4" in ref["code"]
        assert "g_drive" not in ref["code"] and "def build" not in ref["code"]
        assert c.get("/api/parts/" + group["id"] + "/reference").json()["shared"] == []
        assert c.get(path + "/glb").content == binary
        data = {"op": "save", "text": "지지 기둥 연결 예시", "refs": [{"id": pid}]}
        row, = c.post("/api/knowledge", json=data).json()["rows"]
        assert row["refs"][0]["name"] == "기둥"
        assert c.delete(path).status_code == 400
        assert c.post("/api/knowledge", json={"op": "delete", "id": row["id"]}).is_success
        assert c.delete(path).is_success
        assert c.get(path + "/glb").status_code == 404
