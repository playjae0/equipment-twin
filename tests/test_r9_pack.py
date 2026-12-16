"""R9 반입 패키지: DWG 래퍼, 일괄 실행, 자리별 채점, 반출 요약 누출 검사, selftest, zip 무결성, 설정 자동 읽기."""
from __future__ import annotations

import copy
import json
import re
import shutil
import sys
import warnings
import zipfile
from pathlib import Path

import pytest

from eqtwin.batch import codes as C
from eqtwin.batch import export as X
from eqtwin.batch import run as B
from eqtwin.cli import main
from eqtwin.config import load_config
from eqtwin.io import dwg as D
from eqtwin.pipeline.session import RunOptions, run_bundle

ROOT = Path(__file__).resolve().parents[1]
warnings.filterwarnings("ignore", category=DeprecationWarning)

FAKE = '''import shutil, sys, time
src, dst = sys.argv[1], sys.argv[2]
mode = open(src, "rb").read()[:5]
if mode == b"FAIL!":
    sys.exit(3)
if mode == b"NOOUT":
    sys.exit(0)
if mode == b"SLEEP":
    time.sleep(30)
shutil.copyfile(src, dst)
'''


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    from mock.build import write_bundle
    r = tmp_path_factory.mktemp("b9")
    return [write_bundle(r, k, "d0", s) for k in ("m1", "m2") for s in (0, 1)]


@pytest.fixture()
def fake_cfg(tmp_path):
    f = tmp_path / "fake_conv.py"
    f.write_text(FAKE, encoding="utf-8")
    return {"converter": "command", "command": [sys.executable, str(f), "{in}", "{out}"], "timeout_s": 20}


def _sheets(b: Path):
    return sorted(b.glob("*.dxf"))


# ---------- DWG 래퍼 ----------

def test_build_command_forms(tmp_path):
    src, dst, scr = tmp_path / "a.dwg", tmp_path / "o" / "a.dxf", tmp_path / "s.scr"
    acc = D.build_command({"converter": "accoreconsole", "accoreconsole_path": "C:/AC/accoreconsole.exe"}, src, dst, scr)
    assert acc[0].endswith("accoreconsole.exe") and acc[1:5] == ["/i", str(src), "/s", str(scr)] and "/l" in acc
    oda = D.build_command({"converter": "oda", "oda_path": "ODA", "out_version": "ACAD2013"}, src, dst)
    assert oda == ["ODA", str(src.parent), str(dst.parent), "ACAD2013", "DXF", "0", "1", "a.dwg"]
    cmd = D.build_command({"converter": "command", "command": ["x", "{in}", "{out}", "{out_dir}"]}, src, dst)
    assert cmd == ["x", str(src), str(dst), str(dst.parent)]
    assert D.build_command({"converter": "none"}, src, dst) == []
    assert "DXFOUT" in D.ACCORE_SCRIPT and "{out}" in D.ACCORE_SCRIPT


def test_tool_status_and_missing(tmp_path):
    assert D.tool_status({"converter": "none"})[0] == "WARN"
    assert D.tool_status({"converter": "oda", "oda_path": str(tmp_path / "nope.exe")})[0] == "WARN"
    it = D.convert_file(tmp_path / "a.dwg", tmp_path / "o" / "a.dxf",
                        {"converter": "accoreconsole", "accoreconsole_path": str(tmp_path / "nope.exe")})
    assert it.code == "DWG_TOOL_MISSING"


@pytest.mark.parametrize("content,code", [(b"0\nSECTION", "DWG_OK"), (b"FAIL!", "DWG_FAILED"),
                                          (b"NOOUT", "DWG_NO_OUTPUT")])
def test_convert_codes(tmp_path, fake_cfg, content, code):
    src = tmp_path / "x.dwg"
    src.write_bytes(content)
    assert D.convert_file(src, tmp_path / "o" / "x.dxf", fake_cfg).code == code


def test_convert_timeout(tmp_path, fake_cfg):
    src = tmp_path / "x.dwg"
    src.write_bytes(b"SLEEP")
    it = D.convert_file(src, tmp_path / "o" / "x.dxf", dict(fake_cfg, timeout_s=1))
    assert it.code == "DWG_TIMEOUT"


def test_dwg_folder_same_result_as_dxf(bundles, tmp_path, fake_cfg):
    """DXF를 DWG 이름으로 바꾼 폴더 → 변환 래퍼 → 같은 결과(시트 수·대조·유닛)."""
    b = bundles[0]
    dw = tmp_path / b.name
    dw.mkdir()
    for p in _sheets(b):
        shutil.copyfile(p, dw / f"{p.stem}.dwg")
    shutil.copyfile(b / "labels.json", dw / "labels.json")
    cfg = load_config()
    o = RunOptions(llm="none", fixture=str(b / "labels.json"))
    ref = run_bundle(b, cfg, o).result.summary()
    cfg2 = copy.deepcopy(cfg)
    cfg2["dwg"] = fake_cfg
    ses = run_bundle(dw, cfg2, o, out=tmp_path / "out")
    got = ses.result.summary()
    assert ses.convert["ok"] == len(_sheets(b)) and ses.convert["codes"] == {"DWG_OK": len(_sheets(b))}
    for k in ("units", "verify_ok", "verify_sheets", "accepted", "human_queue"):
        assert got[k] == ref[k], k
    assert (tmp_path / "out" / "dxf" / "convert.json").exists()


def test_dwg_folder_without_tool(bundles, tmp_path):
    dw = tmp_path / "eq"
    dw.mkdir()
    shutil.copyfile(_sheets(bundles[0])[0], dw / "a.dwg")
    cfg = load_config()
    cfg["dwg"] = {"converter": "oda", "oda_path": str(tmp_path / "nope.exe")}
    with pytest.raises(FileNotFoundError, match="DWG_TOOL_MISSING"):
        run_bundle(dw, cfg, RunOptions(llm="none"), out=tmp_path / "o")


def test_cli_dwg(tmp_path, fake_cfg, capsys):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.dwg").write_bytes(b"0\nSECTION")
    (tmp_path / "in" / "b.dwg").write_bytes(b"FAIL!")
    cfgp = tmp_path / "c.yaml"
    import yaml
    cfgp.write_text(yaml.safe_dump({"dwg": fake_cfg}), encoding="utf-8")
    rc = main(["--config", str(cfgp), "dwg", str(tmp_path / "in"), "--out", str(tmp_path / "out")])
    assert (tmp_path / "out" / "a.dxf").exists() and not (tmp_path / "out" / "b.dxf").exists()
    assert rc == 1   # 실패 1건 → 종료 코드 1


# ---------- 일괄 실행 ----------

@pytest.fixture(scope="module")
def batch_dir(bundles, tmp_path_factory):
    root = tmp_path_factory.mktemp("root")
    for b in bundles:
        shutil.copytree(b, root / b.name)
    (root / "zz_empty").mkdir()
    (root / "zz_broken").mkdir()
    (root / "zz_broken" / "bad.dxf").write_text("not a dxf", encoding="utf-8")
    out = tmp_path_factory.mktemp("bout")
    cfg = load_config()
    cfg["llm"]["mock"]["error_rate"] = 0.3
    rep = B.run_batch(root, out, cfg, RunOptions(llm="mock"), fixture_auto=True, log=lambda s: None)
    return root, out, rep


def test_batch_counts(batch_dir, bundles):
    root, out, rep = batch_dir
    by = {it["name"]: it for it in rep["items"]}
    assert rep["counts"]["equipment"] == len(bundles) + 2
    assert all("OK" in by[b.name]["codes"] for b in bundles)
    assert by["zz_empty"]["codes"] == ["NO_DRAWINGS"]
    assert "PIPELINE_ERROR" in by["zz_broken"]["codes"]
    assert rep["counts"]["completed"] == len(bundles)
    assert [it["alias"] for it in rep["items"]] == [f"E{i:03d}" for i in range(1, len(bundles) + 3)]
    assert (out / B.BATCH_FILE).exists() and all((out / it["name"] / B.ITEM_FILE).exists() for it in rep["items"])
    for it in rep["items"]:
        assert set(it["codes"]) <= set(C.EQUIPMENT_CODES), it["codes"]


def test_batch_site_stats_and_scores(batch_dir):
    _, _, rep = batch_dir
    it = next(i for i in rep["items"] if "OK" in i["codes"])
    assert set(it["sites"]) <= {f"S{n:02d}" for n in range(1, 31)}
    s08 = it["sites"]["S08"]
    assert s08["calls"] >= 1 and sum(s08["llm"].values()) >= 1
    assert set(s08["llm"]) <= set(C.SITE_CODES)
    sc = it["score"]
    assert sc and all(v["n"] == v["correct"] + v["wrong"] + v["missing"] for v in sc.values())
    tot_wrong = sum(v["wrong"] for i in rep["items"] if i.get("score") for v in i["score"].values())
    assert tot_wrong >= 1    # mock LLM 오류율 0.3 → 틀린 자리가 잡혀야 한다


def test_batch_exception_isolated(bundles, tmp_path, monkeypatch):
    """설비 1대에서 예외가 나도 나머지는 끝까지 돈다."""
    root = tmp_path / "r"
    for b in bundles[:3]:
        shutil.copytree(b, root / b.name)
    real = B.run_bundle
    bad = bundles[1].name

    def boom(src, *a, **k):
        if Path(src).name == bad:
            raise KeyError("boom")
        return real(src, *a, **k)

    monkeypatch.setattr(B, "run_bundle", boom)
    rep = B.run_batch(root, tmp_path / "o", load_config(), RunOptions(llm="none"), fixture_auto=True,
                      log=lambda s: None)
    by = {it["name"]: it for it in rep["items"]}
    assert by[bad]["codes"] == ["EXCEPTION"] and by[bad]["exception"] == "KeyError"
    assert (tmp_path / "o" / bad / "error.txt").exists()
    assert sum("OK" in it["codes"] for it in rep["items"]) == 2
    # resume: 예외 난 설비만 다시 돈다
    monkeypatch.setattr(B, "run_bundle", real)
    rep2 = B.run_batch(root, tmp_path / "o", load_config(), RunOptions(llm="none"), fixture_auto=True, resume=True,
                       log=lambda s: None)
    assert all("OK" in it["codes"] for it in rep2["items"])


def test_find_equipment(tmp_path, bundles):
    shutil.copytree(bundles[0], tmp_path / "one")
    assert B.find_equipment(tmp_path / "one") == [tmp_path / "one"]
    (tmp_path / ".hidden").mkdir()
    assert B.find_equipment(tmp_path) == [tmp_path / "one"]


# ---------- 반출 요약 ----------

def _forbidden(bundles) -> set:
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import package_smoke
    finally:
        sys.path.pop(0)
    out = package_smoke.forbidden_strings(bundles)
    import ezdxf
    for b in bundles:                      # 도면 안 글자(TEXT/MTEXT/ATTRIB)도 금지 목록에
        for p in _sheets(b):
            doc = ezdxf.readfile(p)
            for e in doc.modelspace().query("TEXT MTEXT"):
                t = e.dxf.text if e.dxftype() == "TEXT" else e.text
                if t and len(t.strip()) >= 4 and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", t.strip()):
                    out.add(t.strip())     # 날짜는 요약의 작성 시각과 겹칠 수 있어 제외(도면 고유 글자가 아님)
    return out


def test_export_no_drawing_content(batch_dir, bundles, tmp_path):
    _, out, _ = batch_dir
    s, bad = X.export_summary(out, tmp_path / "ex")
    assert bad == []
    js = (tmp_path / "ex" / X.EXPORT_JSON).read_text(encoding="utf-8")
    md = (tmp_path / "ex" / X.EXPORT_MD).read_text(encoding="utf-8")
    forb = _forbidden(bundles)
    assert len(forb) > 50
    leaks = sorted(f for f in forb if f in js or f in md)
    assert leaks == []
    assert X.check_export(json.loads(js)) == []
    assert s["counts"]["equipment"] == len(bundles) + 2
    assert any(w["site"] == "S08" for w in s["wrong_sites"]) or s["wrong_sites"]


def test_export_checker_rejects(batch_dir):
    _, out, _ = batch_dir
    s = X.build_summary(json.loads((out / B.BATCH_FILE).read_text(encoding="utf-8")))
    assert X.check_export(s) == []
    for mut in (lambda d: d["equipment"][0].__setitem__("codes", ["OK", "DRW-1234 MAIN FRAME"]),
                lambda d: d.__setitem__("root", "D:/drawings"),
                lambda d: d["equipment"][0].__setitem__("units", [120.5, 40.0, 33.0]),
                lambda d: d["run"].__setitem__("llm_client", "http://10.0.0.1/v1")):
        d = copy.deepcopy(s)
        mut(d)
        assert X.check_export(d), mut


def test_export_strips_batch_text(batch_dir, tmp_path):
    """batch.json에 원문이 들어 있어도(경로·오류 메시지·이름) 요약에는 옮겨지지 않는다."""
    _, out, _ = batch_dir
    batch = json.loads((out / B.BATCH_FILE).read_text(encoding="utf-8"))
    batch["root"] = "D:/secret/LINE-7"
    batch["run"]["llm_client"] = "secret-gateway"
    for it in batch["items"]:
        it["error"] = "Traceback ... SECRET-DRAWING-0042"
        it["exception"] = "SecretPlantError"
    s = X.build_summary(batch)
    txt = json.dumps(s, ensure_ascii=False)
    assert "secret" not in txt.lower() and "LINE-7" not in txt and X.check_export(s) == []


def test_cli_batch_export(bundles, tmp_path):
    root = tmp_path / "r"
    shutil.copytree(bundles[0], root / bundles[0].name)
    rc = main(["batch", str(root), "--out", str(tmp_path / "b"), "--llm", "none", "--fixture", "auto",
               "--export", str(tmp_path / "ex")])
    assert rc == 0 and (tmp_path / "ex" / X.EXPORT_JSON).exists()
    rc = main(["export-summary", str(tmp_path / "b"), "--out", str(tmp_path / "ex2")])
    assert rc == 0 and (tmp_path / "ex2" / X.EXPORT_MD).exists()


# ---------- selftest · zip · 설정 ----------

def test_selftest_e2e(tmp_path):
    from eqtwin import selftest
    lines = []
    rc = selftest.run(report=str(tmp_path / "st.json"), echo=lines.append)
    rep = json.loads((tmp_path / "st.json").read_text(encoding="utf-8"))
    assert rc == 0, lines
    assert any("end-to-end" in r["item"] and r["status"] == "OK" for r in rep)
    assert not any(r["status"] == "FAIL" for r in rep)


def test_package_manifest(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import make_package
    finally:
        sys.path.pop(0)
    zp = make_package.build(tmp_path / "dist")
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
        z.extractall(tmp_path / "x")
    top = tmp_path / "x" / names[0].split("/")[0]
    man = json.loads((top / "MANIFEST.json").read_text(encoding="utf-8"))
    for must in ("run.py", "requirements-lock.txt", "eqtwin/selftest.py", "config/default.yaml",
                 "docs/handoff/06_사내_안내서.md"):
        assert must in man["files"], must
    assert not any("__pycache__" in n or n.endswith(".pyc") or "/out/" in n for n in names)
    assert not any(n.endswith("config/inhouse.yaml") for n in names)
    from eqtwin import selftest
    assert selftest._manifest(top)[0] == "OK"
    (top / "run.py").write_text("# 바뀜\n", encoding="utf-8")
    st = selftest._manifest(top)
    assert st[0] == "FAIL" and "run.py" in st[2]


def test_config_autoload(tmp_path, monkeypatch):
    p = tmp_path / "x.yaml"
    p.write_text("llm:\n  model: abc-test\n", encoding="utf-8")
    monkeypatch.setenv("EQTWIN_CONFIG", str(p))
    assert load_config()["llm"]["model"] == "abc-test"
    monkeypatch.delenv("EQTWIN_CONFIG")
    import eqtwin.config as cmod
    monkeypatch.setattr(cmod, "INHOUSE", p)
    assert load_config()["llm"]["model"] == "abc-test"
    monkeypatch.setattr(cmod, "INHOUSE", tmp_path / "none.yaml")
    assert load_config()["llm"].get("model") != "abc-test"


def test_lock_file_pins_requirements():
    req = {l.split(">=")[0].split("==")[0].strip().lower() for l in (ROOT / "requirements.txt").read_text().splitlines()
           if l.strip() and not l.startswith("#")}
    lock = {l.split("==")[0].strip().lower().replace("_", "-") for l in
            (ROOT / "requirements-lock.txt").read_text(encoding="utf-8").splitlines() if "==" in l}
    assert {r.replace("_", "-").split("[")[0] for r in req} <= lock


def test_requirements_ascii():
    """Windows pip은 requirements 파일을 로캘 인코딩(cp1252·cp949)으로 읽으므로 ASCII만 허용."""
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-lock.txt"):
        (ROOT / name).read_bytes().decode("ascii")
