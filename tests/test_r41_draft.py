"""R41 (계획서 11 P5): E8 LLM 초안(그림·PPT·설명 글 → 장면)과 스캔·PPT 입구의 편집기 연결(실험).

기준(실측, tools/draft_eval/run_eval.py로 실험 v1 입력 28건): 형상 종류 맞음 ≥ 실험 v1, 기준값 1개 뒤 부피 IoU 중앙 ≥ 0.95,
초안 실패 시에도 빈 장면이 아니라 경고. 이 파일은 그 경로가 고장 나지 않았는지(가짜 LLM)만 본다.
"""
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from eqtwin.llm.base import LLMResponse
from eqtwin.llm.calls import CallLog, Caller
from eqtwin.scene import draft as D, pptread, schema as SC

HERE = Path(__file__).resolve().parent
NODE = shutil.which("node")

ANS = """```json
{"name": "베이스와 탱크", "units": "ratio", "assumed": ["탱크 높이"], "parts": [
 {"name": "베이스", "shape": {"type": "box", "w": 100, "d": 50, "h": 8}, "pos": [50, 25, 0], "rot": [0, 0, 0]},
 {"name": "탱크", "shape": {"type": "cylinder", "d": 30, "h": 40, "axis": "z"}, "pos": [70, 25, 8]},
 {"name": "링", "shape": {"type": "extrude", "plane": "XZ", "points": [[30, 20.04, 1], [-30, 20, 1], [30, 19.96], [20, 19.96, -1], [-20, 20, -1], [20, 20.04]], "h": 10}, "pos": [30, 0, 0]},
 {"name": "깨진 것", "shape": {"type": "sphere", "d": 3}}
]}
```"""


class Fake:
    name = "fake"

    def __init__(self, answers):
        self.answers, self.reqs = list(answers), []

    def complete(self, req):
        self.reqs.append(req)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return LLMResponse(a)


def _caller(tmp_path, answers):
    f = Fake(answers)
    return Caller(f, CallLog(tmp_path / "log", "fake")), f


def _pptx() -> bytes:
    """사각형·타원·글상자·선·그룹(자식 좌표 변환) 하나씩. 1 mm = 36000 EMU."""
    A, P = "http://schemas.openxmlformats.org/drawingml/2006/main", "http://schemas.openxmlformats.org/presentationml/2006/main"
    mm = lambda v: str(int(v * 36000))
    def sp(i, x, y, w, h, prst="rect", tx=None, box=False):
        tb = ' txBox="1"' if box else ""
        t = f'<p:txBody><a:bodyPr/><a:p><a:r><a:t>{tx}</a:t></a:r></a:p></p:txBody>' if tx else ""
        return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="s{i}"/><p:cNvSpPr{tb}/><p:nvPr/></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="{mm(x)}" y="{mm(y)}"/><a:ext cx="{mm(w)}" cy="{mm(h)}"/></a:xfrm><a:prstGeom prst="{prst}"/></p:spPr>{t}</p:sp>')
    grp = (f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="9" name="g"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm>'
           f'<a:off x="{mm(100)}" y="{mm(100)}"/><a:ext cx="{mm(20)}" cy="{mm(20)}"/><a:chOff x="0" y="0"/><a:chExt cx="{mm(10)}" cy="{mm(10)}"/>'
           f'</a:xfrm></p:grpSpPr>{sp(10, 0, 0, 5, 5)}</p:grpSp>')
    line = (f'<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="5" name="l"/><p:cNvCxnSpPr/><p:nvPr/></p:nvCxnSpPr><p:spPr><a:xfrm flipV="1">'
            f'<a:off x="{mm(10)}" y="{mm(10)}"/><a:ext cx="{mm(30)}" cy="{mm(20)}"/></a:xfrm><a:prstGeom prst="line"/></p:spPr></p:cxnSp>')
    slide = (f'<p:sld xmlns:a="{A}" xmlns:p="{P}"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
             + sp(2, 20, 30, 80, 40) + sp(3, 120, 30, 40, 40, "ellipse") + sp(4, 25, 35, 30, 8, tx="모터", box=True) + line + grp
             + '</p:spTree></p:cSld></p:sld>')
    pres = f'<p:presentation xmlns:p="{P}"><p:sldSz cx="{mm(254)}" cy="{mm(190.5)}"/></p:presentation>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ppt/presentation.xml", pres)
        z.writestr("ppt/slides/slide1.xml", slide)
    return buf.getvalue()


def test_pptread_stdlib():
    d = pptread.read_pptx(_pptx())
    assert d["slide_mm"] == [254.0, 190.5] and d["warnings"] == []
    by = {s["id"]: s for s in d["shapes"]}
    assert by[2]["type"] == "rect" and [by[2][k] for k in ("x", "y", "w", "h")] == [20, 30, 80, 40]
    assert by[3]["type"] == "ellipse"
    assert by[4]["type"] == "text" and by[4]["text"] == "모터"
    assert by[5]["type"] == "line" and by[5]["p0"] == [10, 30] and by[5]["p1"] == [40, 10]    # flipV
    assert [by[10][k] for k in ("x", "y", "w", "h")] == [100, 100, 10, 10]                    # 그룹 배율 2
    assert pptread.render_png(d)[:8] == b"\x89PNG\r\n\x1a\n"
    with pytest.raises(pptread.PptError):
        pptread.read_pptx(b"not a zip")


def test_profile_area_with_arcs():
    R, r, g = 30, 20, 0.04
    ring = [[R, g, 1], [-R, 0, 1], [R, -g, 0], [r, -g, -1], [-r, 0, -1], [r, g, 0]]
    assert abs(SC.profile_area(ring) - 3.14159265 * (R * R - r * r)) < 1.0      # 직선만 보면 0이라 예전에는 형식 오류
    err = []
    SC._check_shape({"type": "extrude", "plane": "XZ", "points": ring, "h": 5}, "s", err)
    assert err == []


def test_run_draft_paths(tmp_path):
    c, f = _caller(tmp_path, [ANS, "변경 없음"])
    r = D.run_draft(c, "nodims", image=b"png", name="t")
    assert r["calls"] == 2 and r["check"] == "no_change"
    assert SC.check(r["scene"])["errors"] == []
    ps = [n for n in r["scene"]["nodes"] if n["kind"] == "part"]
    assert len(ps) == 3 and {n["grade"] for n in ps} == {"inferred"} and {n["scale_source"] for n in ps} == {"ratio_only"}
    assert "bad_part" in r["warnings"] and "ratio_only" in r["warnings"]
    assert len(f.reqs[1].messages[1].images) == 2            # 입력 그림 + 초안 삼면도
    # 비교에서 고친 답을 주면 고친 장면
    c, _ = _caller(tmp_path, [ANS, ANS.replace('"w": 100', '"w": 140')])
    r = D.run_draft(c, "dims", image=b"png")
    assert r["check"] == "changed" and any(n.get("shape", {}).get("w") == 140 for n in r["scene"]["nodes"])
    # 실패해도 빈 장면이 아님
    for answers, code in (([" 모르겠음 "], "draft_failed"), ([RuntimeError("timeout")], "llm_error")):
        c, _ = _caller(tmp_path, answers)
        r = D.run_draft(c, "nodims", image=b"png")
        assert code in r["warnings"] and len([n for n in r["scene"]["nodes"] if n["kind"] == "part"]) == 1
        assert SC.check(r["scene"])["errors"] == []
    r = D.run_draft(None, "text", text="폭 1200 베이스")
    assert r["warnings"][0] == "no_llm" and len(r["scene"]["nodes"]) == 2
    with pytest.raises(ValueError):
        D.run_draft(None, "text", text=" ")


def test_reference_value(tmp_path):
    c, _ = _caller(tmp_path, [ANS, "변경 없음"])
    sc = D.run_draft(c, "ppt", image=b"png", shapes={"slide_mm": [254, 190.5], "shapes": [], "warnings": []})["scene"]
    s2 = D.apply_reference(sc, 1200.0, "x")
    bb = D.extent(s2)
    assert abs((bb[3] - bb[0]) - 1200.0) < 1e-3
    assert {n["scale_source"] for n in s2["nodes"]} == {"user_input"}
    k = 1200.0 / (D.extent(sc)[3] - D.extent(sc)[0])
    assert abs(D.fused(s2).Volume() - D.fused(sc).Volume() * k ** 3) / D.fused(s2).Volume() < 1e-6


@pytest.mark.skipif(NODE is None, reason="node 없음")
def test_editor_merge_and_reference(tmp_path):
    c, _ = _caller(tmp_path, [ANS, "변경 없음"])
    sc = D.run_draft(c, "nodims", image=b"png")["scene"]
    p = subprocess.run([NODE, str(HERE / "js" / "editor_check.js"), "draft", json.dumps(sc, ensure_ascii=False)],
                       capture_output=True, text=True, timeout=120, encoding="utf-8")
    out = json.loads([x for x in p.stdout.splitlines() if x.startswith("{")][-1])
    assert out["empty_roots"] == 1 and out["empty_parts"] == 3            # 빈 장면: 첫 설비 자리에
    assert out["full_roots"] == 2 and out["full_parts"] == out["before"] + 3 and out["unique"]   # 부품 있는 장면: 새 설비
    assert out["tags"] == ["", "", ""]
    for row in out["rows"]:
        assert row["ok"] and abs(row["got"] - row["length"]) / row["length"] < 1e-3 and row["sources"] == ["user_input"]
    assert out["noshape"]["ok"] is False


def test_draft_api(tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.config import load_config
    from eqtwin.ui.app import create_app
    from PIL import Image
    cfg = load_config()
    cfg["ui"].update({"work_dir": str(tmp_path / "work"), "upload_dir": str(tmp_path / "up"), "drawings_root": str(tmp_path / "dw")})
    cfg.setdefault("llm", {})["client"] = "none"
    app = create_app(cfg)
    c = TestClient(app)
    j = c.post("/api/scene/draft-input?file=a.pptx", content=_pptx()).json()
    assert j["kind"] == "ppt" and j["shapes"] == 5 and j["path"].endswith(".pptx")
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, "PNG")
    im = c.post("/api/scene/draft-input?file=s.png", content=buf.getvalue()).json()
    assert im["kind"] == "image" and im["px"] == [40, 30]
    assert c.post("/api/scene/draft-input?file=x.pptx", content=b"zz").status_code == 400
    # LLM 없음: 자리 상자 + 경고(오류 아님)
    r = c.post("/api/scene/draft", json={"kind": "ppt", "path": j["path"]})
    assert r.status_code == 200 and r.json()["warnings"][0] == "no_llm" and r.json()["unit"] == "ppt"
    # 가짜 LLM
    fake = Fake([ANS, "변경 없음"])
    app.state.session.client_factory = lambda: fake
    r = c.post("/api/scene/draft", json={"kind": "image", "path": im["path"], "dims": False})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["calls"] == 2 and b["unit"] == "nodims" and len([n for n in b["scene"]["nodes"] if n["kind"] == "part"]) == 3
    assert c.post("/api/scene/draft", json={"kind": "image", "path": "../etc/passwd"}).status_code == 400
    assert c.post("/api/scene/draft", json={"kind": "text", "text": ""}).status_code == 400
