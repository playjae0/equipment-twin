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


def test_structured_knowledge_search_and_legacy(client):
    from eqtwin.make.fix import note
    shelf = client.app.state.library.shelf
    assert note({"note": "회전축의 간섭을 점검한다"}) == "회전축의 간섭을 점검한다"
    assert not note({"note": {"condition": "미상"}})
    assert note({"note": {"text": "설치 상태를 확인한다", "kind": "unknown", "category": None,
                          "subjects": None, "condition": "모름", "id": "forged"}}) == {
        "text": "설치 상태를 확인한다", "kind": "미분류", "category": "미분류", "subjects": [], "condition": None}
    data = note({"note": {"id": "other", "state": "확인됨", "category": "설비 구성", "kind": "부품",
                         "subjects": ["LM 가이드", "LM가이드", "모름"], "condition": "수직 장착 시",
                         "text": "이동체의 하중 지지를 점검한다"}})
    shelf.change(dict(data, original="수직 장착 시 하중 지지도 확인해 줘"), chat=True, suggestion=True)
    row, = client.get(API + "?full=true").json()["rows"]
    assert row["state"] == "검토 대기" and row["id"].startswith("k-")
    assert row["subjects"] == ["LM 가이드"] and row["original"].startswith("수직")
    assert not shelf.pick("LM가이드", True)
    r = client.post(API, json=dict(row, op="save", text=row["t"], state="확인됨"))
    assert r.is_success
    assert shelf.pick("LM가이드", False) == [data["text"]]
    assert not shelf.pick("벨트", True)
    job = {"kind": "plan"}
    lib = client.app.state.library
    prompt = lib._know(lib.root, job, {"name": "LM가이드"}, [])
    assert "수직 장착 시" in prompt and row["original"] not in prompt and row["id"] not in prompt
    assert job["know"] == [row["t"]]


def test_direct_subjects(client):
    row, = client.post(API, json={"op": "save", "text": "서보 모터와 커플링을 연결한다"}).json()["rows"]
    assert row["kind"] == "부품" and set(row["subjects"]) == {"서보모터", "커플링"}
    unknown, = [r for r in client.post(API, json={"op": "save", "text": "새 기준을 확인한다"}).json()["rows"]
                if r["t"].startswith("새 기준")]
    assert unknown["subjects"] == [] and unknown["kind"] == "미분류"
    for bad in ({"subjects": "잘못된 형식"}, {"subjects": ["가" * 41]}, {"condition": "가" * 101}, {"kind": "잘못된 형식"}):
        assert client.post(API, json=dict(op="save", text="새로운 시험 문장", **bad)).status_code == 400
