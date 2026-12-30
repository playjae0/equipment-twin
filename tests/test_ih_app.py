"""새 화면(/app)의 보관함과 만들기. 가짜 응답과 임의의 작은 장치를 쓴다."""
import io
import json
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from eqtwin.config import load_config  # noqa: E402
from eqtwin.llm.clients import ScriptClient  # noqa: E402
from eqtwin.make import facts, fix, loop  # noqa: E402
from eqtwin.ui.app import create_app  # noqa: E402

from test_ih_make3d import CODE, PLAN, answer, code  # noqa: E402


def png(w=40, h=30):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def app(tmp_path, monkeypatch):
    cfg = load_config()
    cfg["ui"] = dict(cfg.get("ui") or {}, library_dir=str(tmp_path / "library"))
    cfg["make"] = {"rounds": 0}
    monkeypatch.setattr(loop, "render", lambda folder: [])
    a = create_app(cfg)
    a.state.library.client_factory = lambda: ScriptClient(fn=lambda r: code(CODE) if "CadQuery 2.x" in r.messages[-1].text else answer(PLAN))
    with TestClient(a) as c:
        c.lib = a.state.library
        yield c


def unit(c, **more):
    f = c.post("/api/files?name=a.png", content=png()).json()
    return c.post("/api/units", json={"name": "시험", "files": [f["id"]], **more}).json(), f


def finish(c, u, kind="build"):
    assert c.post(f"/api/units/{u['id']}/{kind}").status_code == 200
    for _ in range(600):
        s = c.get(f"/api/units/{u['id']}/state").json()
        if not s["busy"]:
            return s
        time.sleep(.1)
    raise AssertionError("끝나지 않음")


def test_page_and_files(app):
    r = app.get("/app")
    assert r.status_code == 200 and "app/live.js" in r.text and "http" not in r.text.replace("http-equiv", "")   # 외부 주소 없음
    for p in ("vendor/three-r159/three.min.js", "app/app.js", "app/example.js", "app/live.js", "app/app.css"):
        assert app.get("/static/" + p).status_code == 200
    f = app.post("/api/files?name=" + "../../x.png", content=png(80, 60)).json()
    assert f["n"] == "x.png" and (f["w"], f["h"]) == (80, 60) and app.get(f"/api/files/{f['id']}/view").status_code == 200
    for name, body in (("a.pdf", b"%PDF"), ("a.txt", b"x"), ("a.png", b"not a picture"), ("a.dxf", b"broken"), ("a.png", b"")):
        r = app.post("/api/files?name=" + name, content=body)
        assert r.status_code == 400 and r.json()["error"]
    assert len(app.get("/api/library").json()["files"]) == 1                           # 못 읽은 파일은 남기지 않음
    for bad in ("f-1", "..", "u-00000000"):
        assert app.get(f"/api/units/{bad}").status_code == 404


def test_build_edit_and_go_back(app):
    u, f = unit(app)
    s = finish(app, u)                                                                 # 처음에는 부품 목록에서 멈춰 사람이 보게 한다
    assert s["hold"] and s["calls"] == 1 and s["rev"] == 0
    s = finish(app, u)
    assert not s["error"] and not s["hold"] and s["calls"] == 1 and min(s["tok"]) > 0
    assert s["tok"] == [sum(r[k] for r in s["log"]) for k in (2, 3)]                   # 단계마다 쓴 토큰의 합
    u = app.get(f"/api/units/{u['id']}").json()
    assert [p["id"] for p in u["parts"]] == ["base", "post", "table", "drive"] and u["rev"] == 1 and not u["miss"]
    assert [v["t"] for v in u["vers"]] == ["처음 만듦"] and not u["stale"] and not u["old_plan"]
    assert app.get(f"/api/units/{u['id']}/glb").content[:4] == b"glTF"
    assert app.get(f"/api/units/{u['id']}/export?kind=step").status_code == 200
    assert app.get(f"/api/units/{u['id']}/export?kind=json").status_code == 404
    rec = app.get(f"/api/units/{u['id']}/record").json()
    assert rec["total"]["calls"] == 2 and "def build" in rec["code"]
    assert u["tok"] == [rec["total"]["in_tokens"], rec["total"]["out_tokens"], 2]
    # 보기 설정을 바꾸면 새 판, 되돌리면 또 새 판
    st = {"base": {"col": 1}}
    u = app.patch(f"/api/units/{u['id']}", json={"st": st, "ver": "색을 바꿈"}).json()
    u = app.post(f"/api/units/{u['id']}/restore", json={"n": 1}).json()
    assert u["st"] is None and [v["n"] for v in u["vers"]] == [3, 2, 1] and u["rev"] == 1
    # 목록을 고치면 3D가 옛것이 되고, 다시 만들 때 목록은 다시 묻지 않는다
    plan = u["plan"]
    plan["parts"][0]["len"] = "100"
    assert app.put(f"/api/units/{u['id']}/plan", json=plan).json()["stale"]
    assert finish(app, u)["calls"] == 1
    u = app.get(f"/api/units/{u['id']}").json()
    assert not u["stale"] and u["vers"][0]["t"] == "다시 만듦" and u["rev"] == 2
    # 자료의 설명을 고치면 목록부터 다시 만든다
    app.patch(f"/api/files/{f['id']}", json={"note": "롤러 컨베이어"})
    assert app.get(f"/api/units/{u['id']}").json()["old_plan"]
    s = finish(app, u)
    assert s["hold"] and s["calls"] == 1


DRIVE = CODE[CODE.index("def g_drive"):CODE.index("def build")]


def talk(do, ids=(), **more):
    return answer({"do": do, "reply": "답입니다", "ids": list(ids), "work": "", **more})


def test_talk_changes_only_that_part(app, monkeypatch):
    """말한 부품의 함수만 바뀌고, 다른 부품을 건드린 답은 받지 않는다."""
    monkeypatch.setattr(fix, "closeup", lambda folder, parts: [])
    u, f = unit(app)
    finish(app, u), finish(app, u)
    url = f"/api/units/{u['id']}"
    app.patch(url, json={"st": {"base": {"col": 1}}})
    old = {p["id"]: p for p in app.get(url).json()["parts"]}
    seen, replies = [], []

    def reply(r):
        seen.append(r.messages[-1])
        return replies.pop(0)
    app.lib.client_factory = lambda: ScriptClient(fn=reply)

    def say(text, *answers, **more):
        seen.clear()
        replies[:] = answers
        assert app.post(url + "/fix", json={"text": text, **more}).status_code == 200
        app.lib.jobs[u["id"]]["thread"].join(60)
        return app.get(url + "/state").json(), app.get(url).json()
    # 묻는 말: 3D는 그대로
    app.patch(url, json={"mo": {u["id"] + ":drive": {"k": "rot", "ax": "y", "at": [1, 2, 3], "me": True}, "x:post": {"k": "rot", "ax": "x"}}})
    s, now = say("어디가 어색해?", talk("답"), marks=[{"n": 1, "kind": "화살표", "from": [0, 0, 7], "to": [9, 0, 7]}])
    assert '"part": "drive", "type": "회전", "axis": "Y", "at": [1, 2, 3]' in seen[0].text and '"part": "post"' not in seen[0].text
    assert '"to": [9, 0, 7]' in seen[0].text                                            # 3D에 놓은 화살표
    assert s["did"] == "답입니다" and now["rev"] == 1 and len(now["vers"]) == 1
    # 고치는 말: 첫 답은 있던 부품을 없애서 받지 않음. 답에 섞인 다른 함수는 쓰지 않음
    lost = code(DRIVE.replace('id="drive"', 'id="motor"'))
    good = code(CODE.replace("box(30, 20, 20", "box(30, 20, 12").replace("circle(4)", "circle(9)"))
    s, now = say("구동부를 낮춰 줘", talk("고침", ["drive"]), lost, good, pts=[[f["id"], .5, .5]])
    new = {p["id"]: p for p in now["parts"]}
    assert not s["error"] and s["ids"] == ["drive"] and "다른 부품 3개는 그대로" in s["did"]
    assert "drive" in seen[2].text.split("[문제]")[1] and len(seen[0].images) == 2 and "짚은 곳" in seen[0].text
    assert "def g_table" not in seen[1].text                                            # 고칠 함수만 보냄
    assert new["drive"]["boxes"] != old["drive"]["boxes"] and all(new[i] == old[i] for i in ("base", "post", "table"))
    assert now["st"] == {"base": {"col": 1}} and now["rev"] == 2 and now["vers"][0]["t"] == "말로 고침: 구동부를 낮춰 줘"
    # 새 부품 더하기
    cover = DRIVE.replace("g_drive", "g_cover").replace('id="drive"', 'id="cover"').replace("(35, 0, 20)", "(35, 0, 60)")
    s, now = say("덮개를 더해 줘", talk("고침"), code(cover))
    assert not s["error"] and s["ids"] == ["cover"] and [p["id"] for p in now["parts"]] == [*old, "cover"]
    # 끝내 못 고치면 앞의 3D가 남음
    s, now = say("덮개를 키워 줘", talk("고침", ["cover"]), *[code("def g_cover():\n    return 1 / 0\n")] * 4)
    assert "ZeroDivisionError" in s["error"] and now["rev"] == 3 and len(now["parts"]) == 5
    assert app.post(url + "/fix", json={"text": "x", "ids": ["없는 부품"]}).status_code == 400


NAMED = CODE.replace("\n\n\ndef g_frame", "\nWIDTH = 100  # 전체 길이 (mm)\nRISE = 30  # 기둥 높이 (mm)\nTHICK = 8  # 판 두께 (mm)\n\n\ndef g_frame", 1) \
    .replace("extrude(30)", "extrude(RISE)").replace("box(100,", "box(WIDTH,").replace("(10, 90)", "(10, WIDTH - 10)") \
    .replace("60, 8,", "60, THICK,").replace("(0, 0, 40)", "(0, 0, RISE + 10)")


def test_numbers_change_without_the_model(app, monkeypatch):
    """치수에 이름을 붙일 때는 모양이 같아야 하고, 숫자를 바꿀 때는 모델을 부르지 않는다."""
    monkeypatch.setattr(fix, "closeup", lambda folder, parts: [])
    u, _ = unit(app)
    finish(app, u), finish(app, u)
    url = f"/api/units/{u['id']}"
    before = app.get(url).json()
    assert before["dims"] == []
    replies = [code(NAMED.replace("RISE = 30", "RISE = 31")), code(NAMED)]
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: replies.pop(0))
    s = finish(app, u, "name")
    now = app.get(url).json()
    assert not s["error"] and s["calls"] == 2 and now["parts"] == before["parts"]     # 1 mm 달라진 첫 답은 받지 않음
    assert {d["name"]: d["parts"] for d in now["dims"]} == {"WIDTH": ["base", "post", "table"], "RISE": ["base", "post", "table"], "THICK": ["table"]}   # 같은 함수의 부품까지

    def no_model():
        raise AssertionError("모델을 부르면 안 됨")
    app.lib.client_factory = no_model

    def put(**v):
        assert app.post(url + "/dims", json={"values": v}).status_code == 200
        app.lib.jobs[u["id"]]["thread"].join(60)
        return app.get(url + "/state").json(), app.get(url).json()
    s, now = put(RISE=50)
    assert not s["error"] and s["calls"] == 0 and s["tok"] == [0, 0] and s["ids"] == ["post", "table"]
    assert now["bbox"][1][2] == pytest.approx(68) and now["vers"][0]["t"] == "치수: 기둥 높이 30 → 50" and now["tok"][2] == 4
    s, now = put(RISE=-5)
    assert "0보다" in s["error"] and now["bbox"][1][2] == pytest.approx(68)
    assert app.post(url + "/dims", json={}).status_code == 400
    # 말로 해도 숫자만 바꾸면 되는 것은 코드를 다시 쓰지 않는다
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: answer({"do": "치수", "reply": "길이를 늘립니다", "dims": {"WIDTH": 140}}))
    app.post(url + "/fix", json={"text": "전체 길이를 140으로"})
    app.lib.jobs[u["id"]]["thread"].join(60)
    s, now = app.get(url + "/state").json(), app.get(url).json()
    assert s["calls"] == 1 and now["bbox"][1][0] == pytest.approx(140) and s["did"].startswith("길이를 늘립니다")


def test_knowledge_goes_only_where_it_fits(app, monkeypatch):
    """사람이 저장한 줄 가운데 관련된 것만 모델에 가고, 모델이 권한 것은 누르기 전에는 저장하지 않는다."""
    monkeypatch.setattr(fix, "closeup", lambda folder, parts: [])
    seen = []

    def reply(r):
        seen.append(r.messages[-1].text)
        return code(CODE) if "CadQuery 2.x" in seen[-1] else answer(PLAN)
    app.lib.client_factory = lambda: ScriptClient(fn=reply)
    u, _ = unit(app)
    finish(app, u)
    first = finish(app, u)
    assert first["know"] == [] and not any("[설비 지식]" in t for t in seen)            # 비어 있으면 전과 같다
    name = PLAN["parts"][0]["name"]
    for t in (f"{name}에는 보강재를 댄다", "잠수함 해치는 둥글다"):
        r = app.post("/api/knowledge", json={"text": t})
    assert [x["t"] for x in r.json()["rows"]] == [f"{name}에는 보강재를 댄다", "잠수함 해치는 둥글다"]
    seen.clear()
    s = finish(app, u)
    assert s["know"] == [f"{name}에는 보강재를 댄다"] and "보강재" in seen[0] and "잠수함" not in seen[0]
    new, _ = unit(app)                                                                  # 사진만 있는 첫 단계에는 견줄 말이 없어 최근 것까지 준다
    assert len(finish(app, new, "plan")["know"]) == 2 and "잠수함" in seen[-1]
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: answer({"do": "답", "reply": "네", "note": "모터 위에는 덮개를 둔다"}))
    app.post(f"/api/units/{u['id']}/fix", json={"text": "우리 설비는 모터 위에 늘 덮개가 있어"})
    app.lib.jobs[u["id"]]["thread"].join(60)
    s = app.get(f"/api/units/{u['id']}/state").json()
    assert s["learn"] == "모터 위에는 덮개를 둔다" and len(app.get("/api/knowledge").json()["rows"]) == 2
    assert len(app.post("/api/knowledge", json={"text": "잠수함 해치는 둥글다", "drop": True}).json()["rows"]) == 1
    assert app.post("/api/knowledge", json={"text": ""}).status_code == 400


def test_failures_keep_last_good(app):
    u, _ = unit(app)
    finish(app, u), finish(app, u)
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: code("def build():\n    return 1 / 0\n"))
    s = finish(app, u)
    assert "ZeroDivisionError" in s["error"] and s["calls"] == 4
    after = app.get(f"/api/units/{u['id']}").json()
    assert after["rev"] == 1 and len(after["vers"]) == 1 and len(after["parts"]) == 4
    app.lib.cfg["make"]["max_calls"] = 2
    assert "2번" in finish(app, u)["error"]                                            # 호출 상한
    app.lib.client_factory = lambda: None
    assert app.post(f"/api/units/{u['id']}/build").status_code == 400
    e = app.post("/api/units", json={"name": "빈 설비"}).json()
    assert app.post(f"/api/units/{e['id']}/plan").status_code == 400                   # 자료가 없음


def test_request_can_lower_call_limit(app):
    u, _ = unit(app)
    prefix = f"/api/units/{u['id']}"
    assert app.post(prefix + "/plan?max_calls=0").status_code == 400
    finish(app, u, "plan?max_calls=1")
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: code("def build():\n    return 1 / 0\n"))
    app.lib.cfg["make"]["max_calls"] = 2
    assert finish(app, u, "build?max_calls=1")["calls"] == 1
    assert finish(app, u, "build?max_calls=3")["calls"] == 2


def test_stop_and_one_at_a_time(app):
    u, _ = unit(app)
    v, _ = unit(app)
    go = []

    def slow(r):
        while not go:
            time.sleep(.02)
        return code("def build():\n    return 1 / 0\n")
    finish(app, u)
    app.lib.client_factory = lambda: ScriptClient(fn=slow)
    app.post(f"/api/units/{u['id']}/build")
    assert app.post(f"/api/units/{v['id']}/build").status_code == 400
    assert app.delete(f"/api/units/{u['id']}").status_code == 400
    j = app.get("/api/jobs").json()                                                    # 목록 화면이 보는 진행
    assert list(j) == [u["id"]] and j[u["id"]]["log"][0][0] == "자료를 읽는 중" and j[u["id"]]["text"] == j[u["id"]]["log"][-1][0]
    app.post(f"/api/units/{u['id']}/stop")
    go.append(1)
    app.lib.jobs[u["id"]]["thread"].join(20)
    s = app.get(f"/api/units/{u['id']}/state").json()
    assert app.get("/api/jobs").json() == {}
    assert not s["busy"] and s["note"] == "멈췄습니다" and s["calls"] == 1             # 오류를 고치는 호출은 하지 않음
    assert app.get(f"/api/units/{u['id']}").json()["plan"]


def test_copy_trash_and_restore(app):
    u, f = unit(app, dir="1라인")
    finish(app, u), finish(app, u)
    c = app.post(f"/api/units/{u['id']}/copy", json={"name": "시험 사본"}).json()
    assert c["id"] != u["id"] and len(c["parts"]) == 4
    app.delete(f"/api/units/{u['id']}")
    assert [x["name"] for x in app.get("/api/units").json()] == ["시험 사본"]
    app.post(f"/api/trash/{u['id']}/restore")
    assert len(app.get("/api/units").json()) == 2
    app.delete(f"/api/files/{f['id']}")
    assert all(x["files"] == [] for x in app.get("/api/units").json())


def test_marks_reach_the_model(tmp_path):
    (tmp_path / "p.png").write_bytes(png(400, 300))
    mk = {"b": [.1, .1, .5, .5], "s": [{"k": "drv", "a": [.2, .2], "o": "모터", "t": ""}, {"k": "rot", "a": [.5, .5], "z": [.8, .5], "t": "이 롤러만 구동"},
                                       {"k": "lnk", "a": [.21, .2], "z": [.5, .52], "o": "벨트", "t": ""}]}
    s = facts.load([tmp_path / "p.png"], info=[{"name": "사진.png", "note": "앞쪽", "marks": mk}])
    assert len(s.images) == 2 and s.images[0] != s.images[1] and "설명: 앞쪽" in s.text
    got = json.loads(s.text.split("번): ", 1)[1].split("\n")[0])
    assert got["target"] == [.1, .1, .6, .6] and got["marks"][2]["link"] == [1, 2] and got["marks"][1]["memo"] == "이 롤러만 구동"
    assert len(facts.load([tmp_path / "p.png"], info=[{"name": "a", "marks": None}]).images) == 1


def test_question_photo_followup(app, monkeypatch):
    monkeypatch.setattr(fix, "closeup", lambda folder, parts: [])
    u, f = unit(app)
    finish(app, u)
    finish(app, u)
    url = f"/api/units/{u['id']}"
    extra = app.post("/api/files?name=detail.png", content=png(90, 65)).json()["id"]
    seen = []
    replies = [talk("물음", ["drive"], reply="몇 mm 올릴까요?", choices=["10", "20", "20"], photo=True),
               talk("답", reply="확인했습니다"), talk("물음")]
    def reply(r):
        seen.append(r.messages[-1])
        return replies.pop(0)
    app.lib.client_factory = lambda: ScriptClient(fn=reply)

    def send(text, **extra):
        assert app.post(url + "/fix", json={"text": text, **extra}).status_code == 200
        app.lib.jobs[u["id"]]["thread"].join(30)
        state = app.get(url + "/state").json()
        assert not state["busy"] and not state["error"]
        return app.get(url).json()

    assert app.post(url + "/fix", json={"text": "x", "photos": [extra]*4}).status_code == 400
    first = send("조금 올려줘", photos=[extra])
    q = first["question"]
    assert q["choices"] == ["10", "20"] and q["photo"] and q["ids"] == ["drive"]
    assert q["photos"] == [extra] and first["files"] == [f["id"]] and first["rev"] == 1
    second = send("20")
    assert not second["question"] and not second["stale"] and second["rev"] == 1
    assert "조금 올려줘" in seen[1].text and "몇 mm 올릴까요?" in seen[1].text
    assert len(seen[1].images) == len(seen[0].images) == 2
    assert send("다시")["question"] and len(seen[2].images) == 1
    assert app.delete(url + "/question").status_code == 200
    assert not app.get(url).json()["question"]


def test_motion_program(app):
    u, _ = unit(app)
    finish(app, u)
    finish(app, u)
    url = f"/api/units/{u['id']}/motion"
    a = dict(name="이동", kind="lin", members=["table"], parent=-1, min=-20, max=50,
             dir=[1, 0, 0], pivot=[0, 0, 0])
    b = dict(a, name="회전", kind="rot", members=["drive"], parent=0)
    points = [dict(values=[0, 0], seconds=1), dict(values=[50, -20], seconds=2)]
    data = dict(axes=[a, b], points=points, mode="smooth")
    assert app.get(url).json()["program"] is None
    assert app.put(url, json=dict(data, rev=1)).status_code == 200
    for patch in [dict(rev=2), dict(axes=[a, a]), dict(axes=[a, dict(b, parent=1)]),
                  dict(axes=[a, dict(b, members=["unknown"])]), dict(axes=[a, dict(b, dir=[0,0,0])]),
                  dict(points=[dict(values=[51, 0], seconds=1)]), dict(points=[dict(values=[0, 0], seconds=0)])]:
        assert app.put(url, json=dict(data, rev=1) | patch).status_code == 400
    assert app.get(url).json() == dict(rev=1, program=data)
    product = dict(kind="tray", size=[350, 250, 35], at=[0, 0, 0], angle=0)
    transfer = dict(data, products=[product], gripper="jaw",
                    points=[dict(points[0], grip=0), dict(points[1], grip=-1)])
    assert app.put(url, json=dict(transfer, rev=1)).status_code == 200
    for patch in [dict(products=[]), dict(products=[dict(product, size=[1, 0, 1])]),
                  dict(points=[dict(points[0], grip=-1)]), dict(gripper="unknown"),
                  dict(points=[dict(row, grip=0) for row in points])]:
        assert app.put(url, json=dict(transfer, rev=1) | patch).status_code == 400
    assert app.get(url).json()["program"] == transfer


def test_model_knowledge_schema(app, monkeypatch):
    monkeypatch.setattr(fix, "closeup", lambda folder, parts: [])
    u, _ = unit(app)
    finish(app, u)
    finish(app, u)
    text = "수직 장착 시 LM 가이드의 하중을 확인해 줘"
    note = {"text": "하중을 확인한다", "category": "기계 원리", "kind": "부품", "subjects": ["LM 가이드"],
            "condition": "수직 장착 시", "id": "ignore", "state": "확인됨"}
    seen = []

    def reply(req):
        seen.append(req.messages[-1].text)
        return answer({"do": "답", "reply": "알겠습니다.", "note": note})

    app.lib.client_factory = lambda: ScriptClient(fn=reply)
    url = f"/api/units/{u['id']}"
    assert app.post(url + "/fix", json={"text": text}).is_success
    app.lib.jobs[u["id"]]["thread"].join(60)
    assert app.get(url + "/state").json()["learn"] == note["text"]
    assert len(seen) == 1 and '"subjects"' in seen[0]
    assert app.get("/api/knowledge").json()["rows"] == []
    row, = app.get("/api/knowledge?full=true").json()["rows"]
    assert row["original"] == text and row["state"] == "검토 대기" and row["id"].startswith("k-")
    assert row["refs"][0]["id"] == u["id"] and row["subjects"] == ["LM 가이드"]


def test_read_while_writing(tmp_path):
    """저장하는 순간에 읽어도 오류가 나지 않고 온전한 내용이 온다."""
    import threading

    from eqtwin.ui import library
    p, stop = tmp_path / "unit.json", time.time() + 3
    library._write(p, {"rev": 0})

    def write():
        while time.time() < stop:
            library._write(p, {"rev": 1})
    t = threading.Thread(target=write)
    t.start()
    n = 0
    while time.time() < stop:
        assert library._read(p)["rev"] in (0, 1)
        n += 1
    t.join()
    assert n > 100 and library._read(tmp_path / "no.json", 7) == 7


def test_size_guide(app):
    """전체 크기는 선택이다. 넣으면 부품 목록을 다시 받지 않고, 빠진 값은 지금 3D의 비율로 채워 모델에 준다."""
    seen = []

    def reply(r):
        seen.append(r.messages[-1].text)
        return code(CODE) if "CadQuery 2.x" in seen[-1] else answer(PLAN)
    app.lib.client_factory = lambda: ScriptClient(fn=reply)
    u, _ = unit(app)
    url = f"/api/units/{u['id']}"
    assert u["want"] == [0, 0, 0]
    finish(app, u)
    s = app.patch(url, json={"real_z": 500}).json()                                     # 3D가 없으면 아는 값만 준다
    assert s["want"] == [0, 0, 500] and not s["old_plan"]
    app.patch(url, json={"real_z": 0})
    finish(app, u)
    assert "실제 길이를 모름" in seen[-1] and len(seen) == 2
    s = app.get(url).json()
    now = [b - a for a, b in zip(*s["bbox"])]
    assert s["want"] == [round(n) for n in now] and not s["stale"]                       # 추천값은 지금 3D의 크기
    s = app.patch(url, json={"real": now[0] * 2}).json()
    assert s["want"][1:] == [round(n * 2) for n in now[1:]] and s["stale"] and not s["old_plan"]
    assert finish(app, u)["calls"] == 1 and len(seen) == 3
    assert f"설비 전체의 크기: 가로(X) {now[0] * 2:g} mm, 폭(Y) {round(now[1] * 2)} mm, 높이(Z) {round(now[2] * 2)} mm" in seen[-1]
    s = app.patch(url, json={"real_y": 77, "real": "이상한 값"}).json()
    assert s["want"][1] == 77 and all(type(v) in (int, float) for v in s["want"])

def test_look_once_when_asked(app):
    """사진과 비교해 고치기는 누를 때만 한 번 부른다. 실패하면 앞의 3D를 둔다. 되돌릴 수 있다."""
    u, _ = unit(app)
    assert app.post(f"/api/units/{u['id']}/look").status_code == 400            # 아직 3D가 없음
    finish(app, u)
    plan = app.get(f"/api/units/{u['id']}").json()["plan"]
    plan["parts"].append({"id": "lamp", "name": "표시등", "qty": 1, "seen": True, "conf": "보통", "why": "시험", "links": []})
    plan["parts"].append({"id": "door", "name": "문", "qty": 1, "seen": True, "conf": "보통", "why": "시험", "links": [], "me": True})
    assert app.put(f"/api/units/{u['id']}/plan", json=plan).status_code == 200
    finish(app, u)
    v = app.get(f"/api/units/{u['id']}").json()
    assert v["miss"] == ["표시등", "문"] and v["lost"] == ["문"] and v["added"] == []
    seen = []

    def better(req):
        seen.append(req.messages[-1].text)
        return code(CODE.replace(".box(100, 60, 8,", ".box(100, 60, 12,").replace("def build():", """def g_lamp():
    return [dict(id="buzzer", no=0, name="부저", mat="red", basis="자료", why="그림", shape=cq.Workplane("XY").circle(5).extrude(20).translate((20, 0, 60)))]


def build():""").replace("g_table() + g_drive()", "g_table() + g_drive() + g_lamp()"))
    app.lib.client_factory = lambda: ScriptClient(fn=better)
    s = finish(app, u, "look")
    assert not s["error"] and s["calls"] == 1 and len(seen) == 1 and "[네가 쓴 코드]" in seen[0]
    assert set(s["ids"]) == {"table", "buzzer"} and f"출력 {s['tok'][1]:,}" in s["did"]
    n = app.get(f"/api/units/{u['id']}").json()
    assert n["rev"] == v["rev"] + 1 and n["added"] == ["부저"] and n["vers"][0]["t"] == "사진과 비교해 고침"
    app.lib.client_factory = lambda: ScriptClient(fn=lambda r: "코드가 없는 답")
    assert finish(app, u, "look")["error"]
    assert app.get(f"/api/units/{u['id']}").json()["rev"] == n["rev"]
    back = app.post(f"/api/units/{u['id']}/restore", json={"n": n["vers"][1]["n"]}).json()
    assert back["bbox"] == v["bbox"] and back["added"] == []
