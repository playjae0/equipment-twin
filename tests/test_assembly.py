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


def test_attachment_graph(tmp_path):
    config = {"ui":{"library_dir":str(tmp_path)}}
    url = "/api/assemblies"
    item = dict(unit="u3",pose=[0,0,0,0,0,0,1])
    mount = dict(parent=1,part="table",point=[1,2,3],normal=[1,0,0],basePoint=[0,0,0],
                 baseNormal=[0,0,-1],scale=1)
    child = item | {"mount":mount}
    with TestClient(create_app(config)) as c:
        def save(items):
            return c.post(url,json=dict(name="장착",items=items))
        assert save([child,item]).json()["items"][0]["mount"] == mount
        for bad in ({"parent":0},{"parent":-1},{"parent":2},{"part":""},{"scale":0},
                    {"normal":[0,0,0]},{"basePoint":[0,False,0]}):
            assert save([item | {"mount":mount | bad},item]).status_code == 400
        assert save([child,item | {"mount":mount | {"parent":0}}]).status_code == 400
        assert len(c.get(url).json()) == 1
