"""지식 저장소와 가상 폴더. 테스트 보관함만 쓴다."""
import pytest
from fastapi.testclient import TestClient

from eqtwin.ui.app import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app({"ui": {"library_dir": str(tmp_path)}})) as c:
        yield c


API = "/api/knowledge"


def test_legacy_files_kept(client, tmp_path):
    d = tmp_path / "knowledge"
    d.mkdir()
    p = d / "기억.md"
    p.write_text("- 직교축에는 가이드를 둔다", "utf8")
    (d / "rules.txt").write_text("검사 위치에 카메라 설치", "utf8")
    rows = client.get(API).json()["rows"]
    own = next(r for r in rows if r["mine"])
    external = next(r for r in rows if not r["mine"])
    assert client.post(API, json={"op": "delete", "id": external["id"]}).status_code == 400
    assert client.post(API, json={"op": "save", "id": own["id"], "text": "직교축에는 직선 가이드를 둔다"}).is_success
    assert len(client.get(API).json()["rows"]) == 2
    assert client.post(API, json={"op": "delete", "id": own["id"]}).is_success
    assert client.get(API).json()["rows"] == [external]
    assert p.read_text("utf8") == "- 직교축에는 가이드를 둔다"


def test_proposal_requires_confirmation(client):
    shelf = client.app.state.library.shelf
    text = "볼스크류는 회전 운동을 직선 운동으로 바꾼다"
    shelf.change({"text": text}, chat=True, suggestion=True)
    assert not client.get(API).json()["rows"]
    assert not shelf.pick("볼스크류", True)
    row, = client.get(API + "?full=true").json()["rows"]
    assert row["state"] == "검토 대기" and row["category"] == "기계 원리"
    assert client.post(API, json={"text": text}).is_success
    assert shelf.pick("볼스크류", False) == [text]
    assert shelf.pick("현미경", True) == []
    assert client.post(API, json={"op": "save", "id": row["id"], "text": text, "state": "보관만"}).is_success
    assert not shelf.pick("볼스크류", True)


def test_folder_and_links(client, tmp_path):
    unit = client.post("/api/units", json={"name": "검사기", "files": []}).json()
    uid = unit["id"]
    body = {"op": "mkdir", "kind": "knowledge", "folder": "검사/광학"}
    assert client.post(API, json=body).is_success
    payload = {"op": "save", "text": "카메라는 검사 유닛에 장착한다", "folder": body["folder"],
               "category": "설비 구성", "refs": [{"id": uid}]}
    row, = client.post(API, json=payload).json()["rows"]
    assert client.delete("/api/units/" + uid).status_code == 400
    assert row["refs"] == [{"id": uid, "rev": 0, "name": "검사기"}]
    assert client.post(API, json=payload).status_code == 400
    assert client.post(API, json=dict(body, op="rmdir")).status_code == 400
    for changes in ({"folder": "../outside"}, {"category": "X"}, {"refs": [{"id": "u-../"}]}):
        assert client.post(API, json=dict(payload, id=row["id"], **changes)).status_code == 400
    assert client.post(API, json=dict(payload, id=row["id"], folder="", category="도메인 지식")).is_success
    assert client.post(API, json=dict(body, op="rmdir")).is_success
    with TestClient(create_app({"ui": {"library_dir": str(tmp_path)}})) as reopened:
        current, = reopened.get(API).json()["rows"]
        assert current["category"] == "도메인 지식" and current["refs"] == row["refs"]
