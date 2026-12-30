"""사진의 자리에서 비율을 구한다. 정답을 아는 상자를 여러 카메라로 찍은 자리로 확인한다."""
import json

import numpy as np
import pytest

from eqtwin.make import measure

SIZE = [(1500, 1100), (1400, 1000), (1440, 960)]


def shots(D, H, extra, noise, focal=1.3, views=3):
    """상자 1000×D×H와 점 extra를 찍은 답."""
    rng, box, pts = np.random.default_rng(3), [], [{"name": n, "on": on, "at": []} for n, _, on in extra]
    for i, (az, el, far) in enumerate([(-1.9, .35, 2.6), (.6, .5, 2.9), (-1.2, .9, 2.8)][:views]):
        w, h = SIZE[i]
        back = np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
        x = np.cross(-back, [0, 0, 1])
        x /= np.linalg.norm(x)
        R = np.array([x, np.cross(-back, x), -back])

        def px(p):
            q = R @ ((np.array(p, float) - [500, D / 2, H / 2]) / 1000) + [0, 0, far]
            return (focal * q[:2] / q[2] * max(w, h) + [w / 2, h / 2] + rng.normal(0, noise, 2)).tolist()
        names = [n for n in measure._CORNERS if n != "010"]
        box.append({"img": i + 1, "pts": {n: px(measure._CORNERS[n] * [1000, D, H]) for n in names}})
        for q, (_, p, _on) in zip(pts, extra):
            q["at"].append({"img": i + 1, "px": px(p)})
    return {"what": "몸체", "box": box, "points": pts, "rows": [{"name": "롤러", "img": 1, "px": [[10, 10 + k] for k in range(11)]}]}


@pytest.mark.parametrize("D,H", [(620, 230), (95, 450), (1040, 780)])
def test_ratio_and_points(D, H):
    got = shots(D, H, [("꼭대기", [100, D * .8, H * 1.3], []), ("앞면의 점", [300, 0, H * .5], ["y0"])], noise=3)
    box, pts, rows = measure.clean(got, SIZE)
    r = measure.solve(box, pts, SIZE)
    assert r and abs(r["size"][1] - D) < 40 and abs(r["size"][2] - H) < 40
    at = {p["name"]: p["at"] for p in r["points"]}
    assert np.allclose(at["꼭대기"], [100, D * .8, H * 1.3], atol=60) and np.allclose(at["앞면의 점"], [300, 0, H * .5], atol=40)
    said = measure.text("몸체", r, rows)
    assert "롤러 11개(1번 그림)" in said and f"1000:{r['size'][1]}:{r['size'][2]}" in said


def test_one_picture():
    got = shots(600, 400, [("앞면의 점", [300, 0, 200], ["y0"])], noise=1, views=1)
    r = measure.solve(*measure.clean(got, SIZE[:1])[:2], SIZE[:1])
    assert r and abs(r["size"][1] - 600) < 60 and abs(r["size"][2] - 400) < 40


def test_bad_marks_are_not_used():
    """이름을 뒤섞어 찍으면 맞지 않으므로 쓰지 않는다. 모양이 틀린 답은 버린다."""
    got = shots(620, 230, [], noise=3)
    for m in got["box"]:
        names = list(m["pts"])
        m["pts"] = dict(zip(names, [m["pts"][n] for n in names[3:] + names[:3]]))
    assert measure.solve(*measure.clean(got, SIZE)[:2], SIZE) is None
    for odd in (None, [], {"box": 3, "points": "x", "rows": [{"name": "a", "img": 9, "px": []}]},
                {"box": [{"img": 1, "pts": {"001": [1], "abc": [2, 3], "111": ["a", 2], "000": [99999, 0]}}]}):
        box, pts, rows = measure.clean(odd, SIZE)
        assert not any(box.values()) and pts == rows == []
        assert measure.solve(box, pts, SIZE) is None
    assert measure.text("", None, []) == ""


def test_real_length():
    """비율을 mm로 바꾸는 계산은 프로그램이 한다."""
    got = {"size": [1000, 100, 440], "sure": [5, 6], "points": [{"name": "꼭대기", "at": [900, -120, 500]}]}
    real = measure.scale({"x_mm": 12000, "x_from": "추정", "x_why": "롤러"})
    said = measure.text("랙", got, [], real)
    assert "12000:1200:5280" in said and "[10800, -1440, 6000]" in said and "12000 mm로 보았다(추정)" in said
    assert "비율이고 mm가 아니다" in measure.text("랙", got, [], None)
    for odd in (None, [], {}, {"x_mm": 0}, {"x_mm": "10"}, {"x_mm": True}, {"x_mm": float("nan")}):
        assert measure.scale(odd) is None


def test_base_prompt_is_kept():
    """재지 않으면 지시문에 재기, 색, 크기의 말이 없다. 재었으면 있다."""
    from eqtwin.make import prompt
    row = {"machine": "m", "parts": []}
    off = prompt.plan_prompt("자료")[1] + prompt.code_prompt("자료", row)[1]
    on = prompt.plan_prompt("자료", measured=True)[1] + prompt.code_prompt("자료", row | {"measured": "잰 글", "measured_by": {"what": "랙"}})[1]
    assert "[개수와 크기를 재는 법]" in on and "잰 글" in on and '"measured_by"' not in on
    assert "[개수와 크기를 재는 법]" not in off and "#rrggbb" not in off and "그림에서 잰 것" not in off
    assert "@측정" not in on + off and "@기본" not in on + off


def test_rescale():
    """전체 가로 길이를 정하면 모든 크기가 같은 비율로 바뀌고, 지우면 추천값으로 돌아온다."""
    by = {"what": "랙", "found": {"size": [1000, 100, 440], "sure": [5, 6], "points": []}, "rows": [],
          "real": {"mm": 6000, "from": "추정", "why": "칸 간격"}}
    plan = {"size": [11000, 3300, 3000], "scale": "칸 간격으로 추정", "measured_by": by, "measured": measure.text("랙", by["found"], [], by["real"]).strip(),
            "parts": [{"id": "a", "size": [1100, None, 50]}, {"id": "b", "size": None}]}
    got = measure.rescale(plan, 22000)
    assert got["size"] == [22000, 6600, 6000] and got["parts"][0]["size"] == [2200, None, 100] and got["parts"][1]["size"] is None
    assert "12000:1200:5280" in got["measured"] and "칸 간격" not in got["measured"] and got["guess"]["mm"] == 11000
    back = measure.rescale(measure.rescale(got, 5000), 0)
    assert back["size"] == plan["size"] and back["measured"] == plan["measured"] and back["scale"] == plan["scale"]
    for bad in (None, {}, plan | {"measured_by": None}, plan | {"size": None}, plan | {"size": [0, 1, 1]}):
        assert measure.rescale(bad, 100) is None
    assert measure.rescale(plan, 3) is None and measure.rescale(plan, "10") is None
