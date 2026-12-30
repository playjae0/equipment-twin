"""3D 만들기(명세 v2 10.1의 1·2번). 가짜 응답으로 부품 목록 → 코드 → 실행 → 목록 확인까지. 임의의 작은 장치를 쓴다."""
import copy
import json

import pytest

from eqtwin.llm.base import LLMRequest, LLMResponse, Message
from eqtwin.llm.calls import Caller, CallLog
from eqtwin.llm.clients import OpenAIClient, ScriptClient
from eqtwin.make import check, facts, loop, plan, prompt
from eqtwin.make.build import run_unit

PLAN = {"machine": "받침 위의 판이 미끄러지는 시험 장치", "parts": [
    {"id": "base", "name": "받침", "qty": 1, "seen": True, "conf": "높음", "why": "그림에 보임", "links": ["post"]},
    {"id": "post", "name": "기둥", "qty": 4, "seen": True, "conf": "높음", "why": "그림에 보임", "links": ["base", "table"]},
    {"id": "table", "name": "판", "qty": 1, "seen": True, "conf": "높음", "why": "그림에 보임", "links": ["post", "drive"]},
    {"id": "drive", "name": "구동부", "qty": 1, "seen": False, "conf": "낮음", "group": True, "why": "판이 움직이려면 필요함",
     "links": ["table"]}]}
CODE = '''import cadquery as cq


def g_frame():
    at = [cq.Location(cq.Vector(x, y, 10)) for x in (10, 90) for y in (-20, 20)]
    return [dict(id="base", no=1, name="받침", mat="alu", basis="자료", why="그림",
                 shape=cq.Workplane("XY").box(100, 60, 10, centered=(False, True, False))),
            dict(id="post", no=2, name="기둥", mat="steel", basis="자료", why="그림", at=at,
                 shape=cq.Workplane("XY").circle(4).extrude(30))]


def g_table():
    return [dict(id="table", no=3, name="판", mat="machined", basis="자료", why="그림",
                 shape=cq.Workplane("XY").box(100, 60, 8, centered=(False, True, False)).translate((0, 0, 40)))]


def g_drive():
    return [dict(id="drive", no=0, name="구동부", mat="cast", basis="추론", why="판을 움직임",
                 shape=cq.Workplane("XY").box(30, 20, 20, centered=(False, True, False)).translate((35, 0, 20)))]


def build():
    return g_frame() + g_table() + g_drive()
'''
NO_DRIVE = CODE.replace("g_table() + g_drive()", "g_table()")
SRC = facts.Sources("- a.png: 그림(첨부 1번)\n실제 길이를 모름", [])


def answer(obj):
    return "```json\n" + json.dumps(obj, ensure_ascii=False) + "\n```"


def code(src):
    return f"```python\n{src}```"


def test_whole_flow_with_error_fix_and_missing_part(tmp_path):
    """실행 오류를 고치고, 빠진 부품을 찾아 알려 준 뒤 고친 판을 결과로 낸다. 호출마다 토큰이 남는다."""
    seen = []
    replies = [answer(PLAN), code(NO_DRIVE.replace('mat="alu"', 'mat="gold"')), code(NO_DRIVE), code(CODE)]

    def reply(req):
        seen.append(req)
        return replies[len(seen) - 1]
    r = loop.run(ScriptClient(fn=reply), SRC, tmp_path, rounds=1, echo=None)
    assert [(x["version"], x["ok"]) for x in r["runs"]] == [(1, False), (1, True), (2, True)]
    assert "gold" in r["runs"][0]["error"]                                    # 틀린 재질 이름을 알려 줌
    first = json.loads((tmp_path / "v1" / "plan_match.json").read_text(encoding="utf-8"))
    assert first["missing"] == ["drive"]
    assert "빠진 부품: drive" in seen[3].messages[-1].text                      # 모델에게도 알려 줌
    assert len(seen[3].messages[-1].images) == 5                               # 입체 2장, 앞·옆·위
    assert r["best"]["version"] == 2 and r["best"]["match"]["missing"] == []
    assert r["best"]["match"]["counts"]["ok"] == 4
    assert r["best"]["stats"]["placed"] == 7 and r["best"]["stats"]["bbox"][1][2] == pytest.approx(48)
    for n in ("unit.step", "unit.glb", "parts.json", "unit.py"):
        assert (tmp_path / "v2" / n).stat().st_size > 0
    rows = [json.loads(x) for x in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [x["stage"] for x in rows] == ["plan", "code", "exec_fix", "look_fix"]
    assert all(x["prompt_tokens"] and x["completion_tokens"] for x in rows)


def built(*rows):
    return [{"id": i, "nodes": [f"{i}__{k}" for k in range(n)]} for i, n in rows]


def test_removed_part_is_found_and_nothing_else():
    ids = [("base", 1), ("post", 4), ("table", 1), ("drive", 1)]
    assert check.compare(PLAN, built(*ids))["missing"] == []
    for gone, _ in ids:
        assert check.compare(PLAN, built(*[x for x in ids if x[0] != gone]))["missing"] == [gone]


def test_matching_rules():
    def one(want, *rows, other=()):
        parts = [{"id": "roller", "qty": want}] + [{"id": o, "qty": None} for o in other]
        return check.compare({"parts": parts}, built(*rows))
    assert one(3, ("roller_01", 1), ("roller_02", 1), ("roller_03", 1))["rows"][0]["state"] == "ok"
    assert one(3, ("roller", 2))["rows"][0]["state"] == "qty"
    assert one(None, ("roller", 2))["rows"][0]["state"] == "unmeasured"
    assert one(1, ("roller_shaft", 1))["rows"][0]["state"] == "unmeasured"           # 나눈 부품만으로는 맞다고 하지 않음
    r = one(1, ("roller_guard", 1), ("bolt", 9), other=["roller_guard"])             # 더 길게 맞는 ID에 붙음
    assert r["missing"] == ["roller"] and r["extra"] == ["bolt"]


def test_numbered_plan_ids():
    """모델은 목록의 ID를 roller_1처럼 쓰고 코드에서는 roller_2, roller_3으로 나누기도 한다."""
    p = {"parts": [{"id": "roller_1", "qty": 3}, {"id": "rail_1", "qty": 1}, {"id": "rail_2", "qty": 1}]}
    r = check.compare(p, built(("roller_1", 1), ("roller_2", 1), ("roller_3", 1), ("rail_1", 1)))
    assert r["rows"][0]["state"] == "ok" and r["extra"] == []
    assert r["missing"] == ["rail_2"]                    # 목록이 번호로 나눈 부품은 서로 대신하지 않음


def test_plan_problems_and_retry(tmp_path):
    assert plan.problems(PLAN) == []
    broken = copy.deepcopy(PLAN)
    broken["parts"][3].update(links=["motor"], conf="확실", qty=0, ask="벨트인가요?")
    assert len(plan.problems(broken)) == 4
    client = ScriptClient([answer(broken), answer(PLAN)])
    p, bad = plan.make_plan(Caller(client, CallLog(tmp_path / "a")), SRC)
    assert p == PLAN and bad == [] and client.n == 2
    once = ScriptClient([answer(broken), answer(PLAN)])
    p, bad = plan.make_plan(Caller(once, CallLog(tmp_path / "b")), SRC, retry=0)
    assert p == broken and len(bad) == 4 and once.n == 1                              # 답을 고치지 않고 그대로 둠


def test_prompts_are_filled():
    on, off = prompt.plan_prompt("자료 글", True)[1], prompt.plan_prompt("자료 글", False)[1]
    assert "표에 없는 짝" in on and "표에 없는 짝" not in off and len(on) > len(off)
    text = on + off + prompt.code_prompt("자료 글", PLAN)[1]
    assert "{{" not in text and "자료 글" in on and "machined(" in text
    assert "| drive | 구동부 [묶음] | 1 | 추론 | 낮음 |" in plan.table(PLAN)


def test_cut_answer_is_continued(tmp_path):
    whole = answer(PLAN)

    class Cut:
        name, n = "cut", 0

        def complete(self, req):
            self.n += 1
            return LLMResponse(whole[:200], finish="length") if self.n == 1 else LLMResponse(whole[200:], finish="stop")
    c = Cut()
    assert plan.make_plan(Caller(c, CallLog(tmp_path)), SRC)[0] == PLAN and c.n == 2


def test_openai_client_reports_finish_reason():
    import httpx
    tr = httpx.MockTransport(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": "a"}, "finish_reason": "length"}]}))
    assert OpenAIClient("http://x/v1", "m", transport=tr).complete(LLMRequest([Message("user", "q")])).finish == "length"


@pytest.mark.parametrize("src,word", [
    ("import os\ndef build():\n    return []\n", "os"),
    ("def build():\n    return open('a')\n", "open"),
    ("def f():\n    return []\n", "build()"),
])
def test_forbidden_code_is_not_run(tmp_path, src, word):
    r = run_unit(src, tmp_path)
    assert not r.ok and r.error["kind"] == "check" and word in r.error["message"]


def test_dxf_and_image_sources(tmp_path):
    import ezdxf
    from PIL import Image
    d = ezdxf.new(setup=True)
    m = d.modelspace()
    m.add_line((0, 0), (120, 0), dxfattribs={"layer": "외형선"})
    m.add_circle((10, 10), 4, dxfattribs={"layer": "외형선"})
    m.add_linear_dim(base=(0, -10), p1=(0, 0), p2=(120, 0)).render()
    m.add_diameter_dim(center=(10, 10), radius=4, angle=45).render()
    m.add_text("비고").set_placement((5, 5))
    d.saveas(tmp_path / "a.dxf")
    Image.new("RGB", (3000, 1500)).save(tmp_path / "b.png")
    s = facts.load([tmp_path / "a.dxf", tmp_path / "b.png"], note="시험", width_mm=120)
    assert len(s.images) == 1
    for w in ("120 [0,0 → 120,0]", "R4 @ 10,10", "비고 @5,5", "전체 폭 120 mm", "시험"):
        assert w in s.text
    with pytest.raises(ValueError):
        facts.load([tmp_path / "c.pdf"])


def test_plan_command(tmp_path, monkeypatch):
    from PIL import Image

    from eqtwin.make import __main__ as cmd
    Image.new("RGB", (40, 30)).save(tmp_path / "a.png")
    args = ["plan", str(tmp_path / "a.png"), "--out", str(tmp_path / "o"), "--once"]
    assert cmd.main(args) == 1                                                        # 모델 설정이 없으면 멈춤
    client = ScriptClient([answer(PLAN)])
    monkeypatch.setattr(cmd, "make_client", lambda cfg: client)
    assert cmd.main(args) == 0 and client.n == 1
    assert "구동부 [묶음]" in (tmp_path / "o" / "plan.md").read_text(encoding="utf-8")
    assert cmd.main(args) == 1 and client.n == 1                                      # 있는 결과를 덮어쓰지 않음


def test_unit_command_uses_given_plan(tmp_path, monkeypatch):
    """정한 목록을 주면 목록을 다시 묻지 않고, 호출 상한을 넘으면 모델을 부르지 않는다."""
    from PIL import Image

    from eqtwin.make import __main__ as cmd
    Image.new("RGB", (40, 30)).save(tmp_path / "a.png")
    (tmp_path / "plan.json").write_text(json.dumps(PLAN), encoding="utf-8")
    calls = []
    client = ScriptClient(fn=lambda req: calls.append(req) or code(CODE))
    monkeypatch.setattr(cmd, "make_client", lambda cfg: client)
    monkeypatch.setattr(loop, "render", lambda folder: [])
    args = ["unit", str(tmp_path / "a.png"), "--plan", str(tmp_path / "plan.json"), "--out", str(tmp_path / "o")]
    assert cmd.main(args) == 0 and len(calls) == 1
    assert (tmp_path / "o" / "v1" / "unit.step").exists()
    with pytest.raises(cmd.LLMError):
        cmd.Limited(client, 0).complete(None)
    assert len(calls) == 1


def test_true_axis_of_round_parts(tmp_path):
    """한쪽으로 치우친 원통의 중심선을 상자의 가운데가 아니라 진짜 자리에서 찾는다. 놓은 자리마다 옮긴다."""
    src = '''import cadquery as cq
def g_arm():
    s = cq.Workplane("XY").box(200, 40, 40, centered=(False, True, True)).union(
        cq.Workplane("XZ").center(20, 0).circle(35).extrude(30, both=True))
    return [dict(id="arm", name="팔", mat="alu", shape=s, basis="자료", why="-",
                 at=[cq.Location(cq.Vector(0, 0, 100)), cq.Location(cq.Vector(500, 0, 100), cq.Vector(0, 0, 1), 90)])]
def build():
    return g_arm()
'''
    assert run_unit(src, tmp_path).ok
    p = json.loads((tmp_path / "parts.json").read_text(encoding="utf-8"))["parts"][0]
    assert p["fn"] == "g_arm" and [c["r"] for c in p["cyl"]] == [35, 35]
    assert p["cyl"][0]["p"] == pytest.approx([20, 0, 100], abs=.2) and p["cyl"][0]["d"] == pytest.approx([0, 1, 0])
    assert p["cyl"][1]["p"] == pytest.approx([500, 20, 100], abs=.2) and [abs(v) for v in p["cyl"][1]["d"]] == pytest.approx([1, 0, 0])


def test_writing_style_is_tidied_without_the_model(tmp_path):
    """겹친 id, basis의 다른 말, 숫자로 적은 자리는 모델에게 되묻지 않고 맞춘다. 모양의 잘못은 그대로 알린다."""
    src = '''import cadquery as cq
def one(i, basis, at=None):
    return dict(id=i, name="핀", mat="steel", shape=cq.Workplane("XY").circle(3).extrude(9), basis=basis, why="-", at=at)
def g_pin():
    return [one("pin", "사진에 보임", [(0, 0, 0), (20, 0, 5)]), one("pin", "기계 지식", (40, 0, 0)), one("pin__02", "자료", [cq.Location(), cq.Vector(0, 50, 0)])]
def build():
    return g_pin()
'''
    r = run_unit(src, tmp_path)
    assert r.ok and r.stats["tidied"] == 6
    p = json.loads((tmp_path / "parts.json").read_text(encoding="utf-8"))["parts"]
    assert [(x["id"], x["basis"]) for x in p] == [("pin", "자료"), ("pin_part_2", "추론"), ("pin__02", "자료")]
    assert p[0]["boxes"][1] == [[17, -3, 5], [23, 3, 14]] and p[1]["boxes"][0][0][0] == 37
    names = [n for x in p for n in x["nodes"]]
    assert len(set(names)) == len(names) == 5
    bad = run_unit(src.replace('mat="steel"', 'mat="gold"'), tmp_path)                 # 틀린 것은 한 번에 모두 알림
    assert not bad.ok and bad.error["message"].count("gold") == 3
    assert "at은 cq.Location" in run_unit(src.replace("(40, 0, 0)", '"왼쪽"'), tmp_path).error["message"]


def test_mode_question_and_generation():
    row = dict(PLAN["parts"][0], links=[], mode="유닛형", group=True,
               ask={"kind": "mode", "q": "개별 선택이 필요한가요?"})
    data = {"machine": "시험", "parts": [row]}
    assert not plan.problems(data)
    assert "[유닛형]" in plan.table(data)
    row.update(mode="일체형", group=False, ask=None)
    for text in (prompt.code_prompt("", data)[1], prompt.exec_fix_prompt("", data, "", "오류")[1]):
        assert '"mode": "일체형"' in text and "현재 mode" in text
    row.update(ask={"kind": "mode", "q": "분리할까요?"}, mode=None)
    assert plan.problems(data)

def test_list_is_a_draft_but_people_decide():
    """목록은 초안이다. 사용자가 정한 항목만 지키게 하고, 분리 수준은 정한 항목이 있을 때만 설명한다."""
    data = copy.deepcopy(PLAN)
    text = prompt.code_prompt("", data)[1]
    assert "초안" in text and "하나도 빼지 않는다" not in text
    assert "me가 true" not in text and "일체형" not in text and "{{" not in text
    data["parts"][0]["me"] = True
    assert "me가 true인 항목은" in prompt.code_prompt("", data)[1]
    old = copy.deepcopy(PLAN)
    old["parts"][3]["why"] = "알려 주신 내용: 무엇으로 움직이나요? 벨트"       # me를 쓰기 전에 답한 목록
    assert "me가 true인 항목은" in prompt.code_prompt("", old)[1] and "me" not in old["parts"][3]
    ask = prompt.plan_prompt("")[1]
    assert "일체형" not in ask and '"mode"' not in ask
