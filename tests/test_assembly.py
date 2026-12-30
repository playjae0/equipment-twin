"""배치 좌표와 원본 보호 검증."""
from fastapi.testclient import TestClient

from eqtwin.ui.app import create_app


def test_assemblies(tmp_path):
    config = {"ui":{"library_dir": str(tmp_path)}}
    url = "/api/assemblies"
    row = {"unit":"u1","pose":[10,-100,5,20,30,120,0.7]}
    body = {"name":"반복 배치", "items":[row, row | {"pose":[0,0,0,0,0,0,1]}]}
    with TestClient(create_app(config)) as c:
        assert c.get(url).json() == []
        for invalid in ({"items":[]}, {"id":"../unit"}, {"name":" "},
                        {"items":[row | {"unit":"../files"}]}, {"items":[row | {"pose":[0]*7}]}):
            assert c.post(url, json=body | invalid).status_code == 400
        doc = c.post(url, json=body).json()
        assert doc["items"] == [r | {"rev":0} for r in body["items"]]
        assert c.post(url, json=doc | {"name":"바꾼 배치"}).is_success
        assert c.post(url, json=doc).status_code == 400
    with TestClient(create_app(config)) as c:
        saved, = c.get(url).json()
        assert saved["name"] == "바꾼 배치" and saved["items"] == doc["items"]
