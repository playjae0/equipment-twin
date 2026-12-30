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


def test_optional_references(client, tmp_path):
    import json
    lib = client.app.state.library
    uid = client.post("/api/units", json={"name": "시험"}).json()["id"]
    url = "/api/units/" + uid
    d = tmp_path / "units" / uid
    part = "p-0123456789abcdef"
    folder = tmp_path / "parts" / part
    folder.mkdir(parents=True)
    (folder / "part.json").write_text(json.dumps(dict(id=part, name="서보모터", size=[1,2,3], count=1,
        items=[dict(name="모터", nodes=["motor"], mat="steel")], source="비공개")), "utf8")
    (folder / "excerpt.txt").write_text("비공개", "utf8")
    client.post(API, json=dict(op="save", text="서보모터 축을 맞춘다", subjects=["서보모터"]))
    client.post(API, json=dict(op="save", text="서보모터 보관 전용", state="보관만"))
    note, = client.get(API).json()["rows"]
    job = {"kind": "build"}
    def prompt(lookup, opts):
        (d / "plan.json").write_text(json.dumps(dict(machine="서보모터", lookup=lookup, parts=[])), "utf8")
        u = client.patch(url, json={"references": opts}).json()
        return lib._know(d, job, u, [])
    assert prompt([], {}) == ""
    text = prompt(["서보모터"], {})
    assert note["t"] in text and part in text and "비공개" not in text and "보관 전용" not in text
    assert job["references"][0]["name"] == "서보모터"
    assert prompt(["서보모터"], {"knowledge":"off", "parts":"off"}) == ""
    assert not job["references"] and not job["know"]
    assert part in prompt([], {"knowledge":"off", "parts":[part]}) and not job["know"]
    assert note["t"] in prompt([], {"knowledge":[note["id"]], "parts":"off"}) and not job["references"]
    assert client.patch(url, json={"references":{"parts":[]}}).status_code == 400

    client.post(API, json={"text":"잠수함 해치는 둥글다"})
    unit = client.patch(url, json={"references":{"knowledge":"auto","parts":"auto"}}).json()
    assert not lib._know(d, {"kind":"plan"}, unit, [], planning=True)


def test_experience_after_publish_only(client, tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from eqtwin.ui import library

    lib = client.app.state.library
    uid = client.post("/api/units", json={"name":"시험기"}).json()["id"]
    d = tmp_path / "units" / uid
    job = dict(ask="회전축이에요", pending={"context":"사용자 축을 지지해 줘\n질문 어느 축인가요?"},
               pts=[], marks=[], photos=[], ids=["shaft"], learn="")
    got = dict(note={"text":"회전축은 베어링으로 지지한다", "subjects":["회전축"]},
               reply="수정하겠습니다", runs=[{}], best=None, error="실패", fns=[])
    monkeypatch.setattr(library.fix, "run", lambda *a, **kw: got)
    def run():
        lib._fix(d, job, None, tmp_path, {}, SimpleNamespace(text=""), None, [])
    def all_rows():
        return client.get(API+"?full=true").json()["rows"]

    with pytest.raises(library.UiError):
        run()
    assert not job["learn"] and not all_rows()
    got.update(question={"choices":[]}, targets=[], error=None, runs=[])
    run()
    assert not all_rows()
    got.pop("question")
    got.update(best={"folder":str(tmp_path)}, runs=[{}], changed=["shaft"])
    (tmp_path/"parts.json").write_text(json.dumps({"parts":[dict(id="shaft",name="회전축")]}),"utf8")
    run()
    row, = all_rows()
    assert row["id"] == job["candidate"] and row["state"] == "검토 대기"
    assert "지지해 줘" in row["original"] and job["ask"] in row["original"]
    assert row["refs"][0]["part"] == "shaft" and row["refs"][0]["rev"] == 1
    assert not lib.shelf.pick("회전축", True)
    dup = dict(job,learn="")
    lib._suggest(d, dup, got)
    assert not dup["learn"] and len(all_rows()) == 1
    confirm = dict(op="confirm",id=row["id"],text=row["t"])
    assert client.post(API,json=confirm | {"text":"이전 문장"}).status_code == 400
    saved, = client.post(API,json=confirm).json()["rows"]
    assert saved == row | {"state":"확인됨"}
    assert client.post(API,json=confirm).status_code == 400
    assert lib.shelf.pick("회전축",False) == [row["t"]]
