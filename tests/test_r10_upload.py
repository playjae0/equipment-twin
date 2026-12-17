"""R10 사내 피드백: 조용한 실패 제거(경로 없음·도면 0개·하위 폴더 안내), 작업대 끌어다 놓기·파일 올리기."""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
import warnings
from pathlib import Path
from typing import Optional

import pytest

from eqtwin.batch import export as X
from eqtwin.batch import run as B
from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.io import dwg as D
from eqtwin.pipeline.session import NoDrawingsError, RunOptions, run_bundle

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "eqtwin" / "ui" / "static"
warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    from mock.build import write_bundle
    r = tmp_path_factory.mktemp("b10")
    return write_bundle(r, "m1", "d0", 0), write_bundle(r, "m2", "d0", 0)


@pytest.fixture()
def tree(tmp_path, bundles):
    """root/line1/eqA/*.dxf (도면이 두 단계 아래), root/empty, root/notes.txt"""
    root = tmp_path / "root"
    shutil.copytree(bundles[0], root / "line1" / "eqA")
    (root / "empty").mkdir()
    (root / "notes.txt").write_text("x", encoding="utf-8")
    return root


# ---------- 입력 점검 ----------

def test_scan_reasons(tree, bundles):
    cases = {
        tree / "nope": "PATH_MISSING",
        tree / "notes.txt": "NOT_DRAWING_FILE",
        tree / "empty": "NO_DRAWINGS",
        tree: "DRAWINGS_IN_SUBFOLDERS",
        tree / "line1": "DRAWINGS_IN_SUBFOLDERS",
        tree / "line1" / "eqA": None,
        next(bundles[0].glob("*.dxf")): None,
    }
    for p, want in cases.items():
        s = D.scan_input(p)
        assert s["reason"] == want, (p, s)
        assert bool(D.explain(s)) == (want is not None)
    s = D.scan_input(tree)
    assert s["subfolders"] == ["line1/eqA"] and "line1/eqA" in D.explain(s)
    assert "따옴표" in D.explain(D.scan_input(tree / "없는 폴더 1"))


def test_cli_dwg_explains(tree, bundles, tmp_path, capsys):
    out = str(tmp_path / "o")
    for p, rc, text in [(tree / "nope", 1, "경로 없음"), (tree, 1, "line1/eqA"), (tree / "empty", 1, "도면 없음"),
                        (tree / "notes.txt", 1, "도면 파일이 아님"), (tree / "line1" / "eqA", 0, "변환할 DWG 없음")]:
        capsys.readouterr()
        assert main(["dwg", str(p), "--out", out]) == rc, p
        o = capsys.readouterr().out
        assert text in o, o
        assert "합계 0" not in o


def test_pipeline_and_bundle_explain(tree, tmp_path, capsys):
    with pytest.raises(NoDrawingsError) as e:
        run_bundle(tree, load_config(), RunOptions(llm="none"), out=tmp_path / "o")
    assert e.value.code == "DRAWINGS_IN_SUBFOLDERS" and "line1/eqA" in str(e.value)
    assert isinstance(e.value, FileNotFoundError)            # 예전 호출부(except FileNotFoundError) 그대로 동작
    capsys.readouterr()
    assert main(["pipeline", str(tree / "nope"), "--out", str(tmp_path / "p")]) == 1
    assert "경로 없음" in capsys.readouterr().out


def test_batch_explains(tree, tmp_path, capsys):
    capsys.readouterr()
    assert main(["batch", str(tree / "nope"), "--out", str(tmp_path / "b0")]) == 1
    assert "경로 없음" in capsys.readouterr().out
    # 설비 폴더가 한 단계 더 아래: 코드 DRAWINGS_IN_SUBFOLDERS + 하위 폴더 이름 안내, 모두 실패면 종료 코드 1
    assert main(["batch", str(tree), "--out", str(tmp_path / "b1"), "--llm", "none"]) == 1
    o = capsys.readouterr().out
    assert "DRAWINGS_IN_SUBFOLDERS" in o and "eqA" in o and "모든 설비 폴더에 도면 없음" in o
    rep = json.loads((tmp_path / "b1" / B.BATCH_FILE).read_text(encoding="utf-8"))
    codes = {it["name"]: it["codes"] for it in rep["items"]}
    assert codes == {"line1": ["DRAWINGS_IN_SUBFOLDERS"], "empty": ["NO_DRAWINGS"]}
    # 반출 요약에는 코드만, 하위 폴더 이름은 들어가지 않음
    s, bad = X.export_summary(tmp_path / "b1", tmp_path / "ex")
    assert not bad
    text = (tmp_path / "ex" / X.EXPORT_JSON).read_text(encoding="utf-8")
    assert "DRAWINGS_IN_SUBFOLDERS" in text and "eqA" not in text and "line1" not in text
    # 상위 폴더를 주면 정상
    assert main(["batch", str(tree / "line1"), "--out", str(tmp_path / "b2"), "--llm", "none"]) == 0


# ---------- 작업대 올리기 API ----------

@pytest.fixture()
def ucfg(tmp_path, bundles):
    c = load_config()
    c.setdefault("ui", {}).update(drawings_root=str(bundles[0].parent), upload_dir=str(tmp_path / "up"))
    return c


@pytest.fixture()
def client(ucfg, tmp_path):
    from fastapi.testclient import TestClient
    from eqtwin.ui.app import create_app
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return TestClient(create_app({**ucfg, "agent": {**(ucfg.get("agent") or {}), "mode": "sites"}}, tmp_path / "ui"))


def _put(c, folder, name, data):
    return c.post("/api/upload/file", params={"folder": folder, "name": name}, content=data,
                  headers={"Content-Type": "application/octet-stream"})


def test_upload_api_flow(client, bundles, tmp_path):
    a = client.post("/api/upload/new", json={"name": "설비 A"}).json()
    b = client.post("/api/upload/new", json={"name": "설비 A"}).json()
    assert a["folder"] == "설비 A" and b["folder"] == "설비 A_2"
    files = sorted(bundles[0].glob("*.dxf"))
    for f in files:
        r = _put(client, a["folder"], f.name, f.read_bytes())
        assert r.status_code == 200 and r.json()["bytes"] == f.stat().st_size
    up = Path(a["path"])
    assert sorted(p.name for p in up.iterdir()) == [f.name for f in files]   # .part 남지 않음
    d = client.get("/api/folders").json()
    rows = [f for f in d["folders"] if f["source"] == "upload"]
    assert [r["name"] for r in rows] == ["설비 A"] and rows[0]["dxf"] == len(files)
    st = client.post("/api/open", json={"path": a["path"], "llm": "none"}).json()
    assert st["opened"] and st["summary"]["units"] > 0


def test_upload_rejects(client, ucfg, tmp_path):
    a = client.post("/api/upload/new", json={"name": "../../evil"}).json()
    assert Path(a["path"]).parent == tmp_path / "up" and a["folder"] == "evil"
    assert _put(client, a["folder"], "readme.txt", b"x").status_code == 400            # 도면 아님
    assert _put(client, a["folder"], "a.dxf", b"").status_code == 400                  # 빈 파일
    assert _put(client, "../ui", "a.dxf", b"0").status_code == 400                     # 업로드 폴더 밖
    assert _put(client, "nope", "a.dxf", b"0").status_code == 400                      # 없는 폴더
    r = _put(client, a["folder"], "..\\..\\x.dxf", b"0\nSECTION")                      # 경로 이동 → 이름만
    assert r.status_code == 200 and (Path(a["path"]) / "x.dxf").exists()
    assert not (tmp_path / "x.dxf").exists() and not (tmp_path / "up" / "x.dxf").exists()
    ucfg["ui"]["upload_max_mb"] = 0.001
    r = _put(client, a["folder"], "big.dxf", b"0" * 5000)
    assert r.status_code == 400 and "upload_max_mb" in r.json()["error"]
    assert not list(Path(a["path"]).glob("big.dxf*"))


def test_open_and_folders_explain(client, ucfg, tmp_path, tree):
    r = client.post("/api/open", json={"path": str(tree / "nope")})
    assert r.status_code == 400 and "경로 없음" in r.json()["error"]
    r = client.post("/api/open", json={"path": str(tree)})
    assert r.status_code == 400 and "line1/eqA" in r.json()["error"]
    d = client.get("/api/folders", params={"root": str(tree)}).json()
    assert d["folders"] == [] or all(f["source"] == "upload" for f in d["folders"])
    assert "한 단계 더 아래" in d["note"]
    d = client.get("/api/folders", params={"root": str(tree / "line1" / "eqA")}).json()
    assert any(f["path"] == str(tree / "line1" / "eqA") for f in d["folders"])   # 기준 폴더 자체도 한 줄
    assert "기준 폴더 없음" in client.get("/api/folders", params={"root": str(tmp_path / "zz")}).json()["note"]


def test_upload_dir_not_packaged():
    from tools import make_package as M
    assert "runs" not in M.INCLUDE_DIRS and (ROOT / ".gitignore").read_text(encoding="utf-8").count("runs/") >= 1


def test_index_has_upload_controls():
    h = (STATIC / "index.html").read_text(encoding="utf-8")
    for i in ("btnPickFiles", "btnPickDir", "fileInput", "dirInput", "dropOverlay"):
        assert f'id="{i}"' in h
    assert "webkitdirectory" in h


# ---------- 화면 로직(app.js) 끌어다 놓기 시나리오 ----------

def upload_smoke(cfg: dict, a: Path, b: Path, work: Path, nounit: Optional[Path] = None) -> dict:
    """작업대 서버를 띄우고 app.js 올리기 흐름을 node로 돌린다(브라우저 drop 이벤트 자료를 흉내)."""
    import uvicorn
    from eqtwin.ui.app import create_app
    node = shutil.which("node")
    srv = uvicorn.Server(uvicorn.Config(create_app({**cfg, "agent": {**(cfg.get("agent") or {}), "mode": "sites"}}, work), host="127.0.0.1", port=_free_port(),
                                       log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started and time.time() - t0 < 30:
        time.sleep(0.05)
    try:
        r = subprocess.run([node, str(ROOT / "tests" / "js" / "smoke_upload.js"),
                            f"http://127.0.0.1:{srv.config.port}", str(a), str(b), str(STATIC / "index.html")]
                           + ([str(nounit)] if nounit else []),
                           capture_output=True, text=True, timeout=300, encoding="utf-8")
    finally:
        srv.should_exit = True
        t.join(timeout=10)
    line = (r.stdout.strip().splitlines() or ["{}"])[-1]
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return {"fatal": r.stdout[-2000:] + r.stderr[-2000:]}


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


UPLOAD_CHECKS = {
    # 점검표 번호: (설명, 판정 함수)
    "F15": ("파일 여러 개 끌어다 놓기 → 설비 1대 올림·바로 실행, 도면 아닌 파일 제외",
            lambda r: r.get("files_ok") and r.get("files_up") == r.get("files_expected") and r.get("files_groups") == 1
            and r.get("files_skipped") == 1 and r.get("files_units", 0) > 0 and r.get("files_opened_upload")),
    "F16": ("폴더 끌어다 놓기 → 도면이 든 폴더마다 설비 1대, 첫 설비 실행, 목록 표시",
            lambda r: r.get("dir_ok") and r.get("dir_groups") == 2 and r.get("dir_paths") == ["eqA", "eqB"]
            and r.get("dir_opened_first") and r.get("list_upload_rows", 0) >= 3 and r.get("status_rest")),
    "F17": ("같은 이름 다시 올림 → 새 폴더(_2), 기존 폴더에 섞지 않음", lambda r: r.get("rename_ok")),
    "F18": ("도면 아닌 파일만 놓음 → 올리지 않고 이유 표시", lambda r: r.get("reject_nodraw")),
    "F19": ("[파일 올리기]·[폴더 올리기] 선택창 → 같은 흐름",
            lambda r: r.get("picker_ok") and r.get("files_only_ok")),
    "F20": ("유닛 0개 도면 → 예외 없이 열림, 3D 비움, 막힌 단계·다음 할 일 표시(NO_UNITS)",
            lambda r: r.get("nounit_opened") and r.get("nounit_status") and r.get("nounit_empty3d") and r.get("nounit_pick_hl") is not False
            # R13: 단계 막대가 막힌 이유(멈춘 단계)와 다음에 누를 것을 보여 준다
            and (r.get("nounit_flow") or {}).get("blocked") and "막힌 이유" in (r.get("nounit_flow") or {}).get("why", "")),
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")
def test_js_upload_smoke(ucfg, bundles, tmp_path):
    r = upload_smoke(ucfg, bundles[0], bundles[1], tmp_path / "ui", nounit_dxf(tmp_path / "nu"))
    assert "fatal" not in r, r.get("fatal")
    bad = [k for k, (_d, fn) in UPLOAD_CHECKS.items() if not fn(r)]
    assert not bad, (bad, r)


def nounit_dxf(d: Path) -> Path:
    """풍선·부품표 없이 도형 몇 개만 있는 도면(사내 첫 실도면처럼 유닛 0개로 끝남)."""
    import ezdxf
    d.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0), (100, 0), (100, 50), (0, 50)], close=True)
    m.add_line((10, 10), (90, 40))
    m.add_text("NOTE").set_placement((5, 60))
    p = d / "NU1.dxf"
    doc.saveas(p)
    return p


def test_no_units(tmp_path, capsys):
    """유닛 0개: glb 예외 대신 NO_UNITS·막힌 단계 출력, 일괄은 같은 코드·반출 검사 통과, 작업대는 빈 3D."""
    from eqtwin.batch.export import build_summary, check_export
    from eqtwin.cli import main
    from eqtwin.pipeline.session import RunOptions
    from eqtwin.ui.workbench import Workbench
    src = nounit_dxf(tmp_path / "root" / "eq1").parent
    out = tmp_path / "out"
    assert main(["pipeline", str(src), "--out", str(out), "--llm", "none"]) == 1
    o = capsys.readouterr().out
    assert "NO_UNITS" in o and "막힌 단계" in o and "Can't export" not in o
    assert not (out / "model.glb").exists() and (out / "spec.json").exists()
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    nu = rep["summary"]["no_units"]
    assert nu["sheets"][0]["entities"] > 0 and nu["stage"] and nu["human_queue"] >= 0
    # 일괄: 결과 폴더가 기준 폴더 안에 있어도 설비로 세지 않음, 코드 NO_UNITS, llm none(신뢰도 없음)에서도 반출 검사 통과
    rc = main(["batch", str(tmp_path / "root"), "--out", str(tmp_path / "root" / "zz_out"), "--llm", "none"])
    o = capsys.readouterr().out
    assert rc == 0 and "[WARN] 유닛 0개" in o and "zz_out" not in o.split("[WARN]")[0].split("→")[0]
    b = json.loads((tmp_path / "root" / "zz_out" / "batch.json").read_text(encoding="utf-8"))
    assert [it["name"] for it in b["items"]] == ["eq1"]
    assert "NO_UNITS" in b["items"][0]["codes"] and "GLB_FAIL" not in b["items"][0]["codes"]
    assert "OK" not in b["items"][0]["codes"] and "PIPELINE_ERROR" not in b["items"][0]["codes"]
    ex = build_summary(b)
    assert check_export(ex) == [] and ex["counts"]["by_code"].get("NO_UNITS") == 1 and ex["counts"]["completed"] == 0
    # 작업대
    from eqtwin.config import load_config
    wb = Workbench(load_config(), tmp_path / "wb")
    st = wb.open(src, RunOptions(llm="none"))
    assert st["summary"]["no_units"] and "NO_UNITS" in st["summary"]["error"]
    assert wb.model()["instances"] == []
