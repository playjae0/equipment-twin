"""이름 붙은 숫자로 치수 바꾸기. 모델을 부르지 않는다."""
import json

import pytest

from eqtwin.make import dims
from eqtwin.make.build import run_unit

CODE = '''import cadquery as cq
LENGTH = 900.0  # 전체 길이 (mm)
COUNT = 5  # 롤러 개수 (개)
LOW = -30  # 받침 높이 (mm)
UNUSED = 3  # 안 쓰는 값 (mm)
HIDDEN = 7
PITCH = LENGTH / COUNT


def bar(n):
    return cq.Workplane("XY").box(n, 20, 10)


def g_frame():
    return [dict(id="frame", name="프레임", mat="alu", basis="자료", why="-", shape=bar(LENGTH).translate((LENGTH / 2, 0, LOW)))]


def g_roller():
    at = [cq.Location(cq.Vector(PITCH * (i + .5), 0, 0)) for i in range(COUNT)]
    return [dict(id="roller", name="롤러", mat="steel", basis="자료", why="-", shape=cq.Workplane("XZ").circle(10).extrude(HIDDEN), at=at)]


def build():
    return g_frame() + g_roller()
'''


def test_find_named_numbers_and_where_they_are_used():
    d = {x["name"]: x for x in dims.find(CODE)}
    assert list(d) == ["LENGTH", "COUNT", "LOW"]                       # 설명이 없거나 쓰이지 않는 숫자는 뺌
    assert (d["COUNT"]["label"], d["COUNT"]["unit"], d["COUNT"]["value"]) == ("롤러 개수", "개", 5)
    assert d["LENGTH"]["fns"] == ["g_frame", "g_roller"]               # 간격을 거쳐 롤러에도 쓰임
    assert d["COUNT"]["fns"] == ["g_roller"] and d["LOW"]["value"] == -30


def test_put_changes_only_that_number(tmp_path):
    new = dims.put(CODE, {"LENGTH": 1200, "COUNT": 8})
    assert [a for a, b in zip(CODE.splitlines(), new.splitlines()) if a != b] == CODE.splitlines()[1:3]
    assert "LENGTH = 1200.0  # 전체 길이 (mm)" in new and "COUNT = 8  # 롤러 개수 (개)" in new
    assert run_unit(new, tmp_path).ok
    p = {x["id"]: x for x in json.loads((tmp_path / "parts.json").read_text(encoding="utf-8"))["parts"]}
    assert len(p["roller"]["nodes"]) == 8 and p["frame"]["boxes"][0][1][0] == pytest.approx(1200)
    for bad in ({"COUNT": 2.5}, {"COUNT": 0}, {"LENGTH": -1}, {"HIDDEN": 3}, {"LENGTH": "1"}, {"LENGTH": float("nan")}):
        with pytest.raises(ValueError):
            dims.put(CODE, bad)
