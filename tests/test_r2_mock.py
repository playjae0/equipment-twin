"""R2 mock 생성기 시험. 완료 기준: 재생성 해시 일치, audit 오류 0, 정답 검사 통과, 종류·난이도별 seed 10개."""
import hashlib
import json
from pathlib import Path

import pytest

from eqtwin.cli import main
from mock import GENERATOR_VERSION
from mock.build import (DIFFICULTIES, GENERATORS, bundle_name, check_bundle, parse_seeds,
                        regen_matches_disk, render_bundle, write_bundle)

GOLDEN = json.loads((Path(__file__).parent / "data" / "r2_golden.json").read_text(encoding="utf-8"))
ALL = [(k, d, s) for k in GENERATORS for d in DIFFICULTIES for s in range(10)]
SITES_LABELED = {f"S{i:02d}" for i in range(1, 22)}


def test_golden_matches_generator_version():
    assert GOLDEN["generator"] == GENERATOR_VERSION
    assert len(GOLDEN["bundles"]) == 40


@pytest.mark.parametrize("kind,diff,seed", ALL, ids=[bundle_name(*a) for a in ALL])
def test_regen_hash_matches_golden(kind, diff, seed):
    """OS·파이썬 버전·PYTHONHASHSEED가 달라도 같은 바이트가 나와야 한다."""
    man = render_bundle(kind, diff, seed)["manifest.json"]
    assert hashlib.sha256(man.encode("utf-8")).hexdigest() == GOLDEN["bundles"][bundle_name(kind, diff, seed)]


@pytest.mark.parametrize("kind,diff", [(k, d) for k in GENERATORS for d in DIFFICULTIES])
def test_bundle_check_passes(tmp_path, kind, diff):
    for seed in (0, 7):
        d = write_bundle(tmp_path, kind, diff, seed)
        r = check_bundle(d)
        assert r["ok"], r["errors"][:5]
        assert r["audit_errors"] == 0
        assert regen_matches_disk(d)
        labels = json.loads((d / "labels.json").read_text(encoding="utf-8"))
        assert set(labels["sites"]) == SITES_LABELED


def test_check_detects_tampering(tmp_path):
    d = write_bundle(tmp_path, "m1", "d0", 1)
    p = d / "spec.json"
    p.write_text(p.read_text(encoding="utf-8").replace("BASE FRAME", "BASE FRAMX"), encoding="utf-8")
    r = check_bundle(d)
    assert not r["ok"] and any("hash" in e for e in r["errors"])
    assert not regen_matches_disk(d)


def test_d1_differs_from_d0_but_same_spec():
    a, b = render_bundle("m2", "d0", 2), render_bundle("m2", "d1", 2)
    assert a["spec.json"] == b["spec.json"]
    assert a["M2-0002-001.dxf"] != b["M2-0002-001.dxf"]


def test_parse_seeds():
    assert parse_seeds("0-3") == [0, 1, 2, 3]
    assert parse_seeds("1,4,6-7") == [1, 4, 6, 7]


def test_cli_mock_gen_and_check(tmp_path, capsys):
    assert main(["mock", "gen", "--kind", "m2", "--difficulty", "d1", "--seeds", "5", "--out", str(tmp_path)]) == 0
    assert main(["mock", "check", "--out", str(tmp_path)]) == 0
    assert "통과 1" in capsys.readouterr().out


def test_eqtwin_does_not_import_mock():
    """정답 생성 코드가 판단 경로에 섞이지 않게: eqtwin 안에서 mock import는 진입점 cli.py·selftest.py만 허용."""
    root = Path(__file__).resolve().parent.parent / "eqtwin"
    bad = []
    for p in root.rglob("*.py"):
        if p.name in ("cli.py", "selftest.py"):
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith(("from mock", "import mock")):
                bad.append(f"{p.relative_to(root)}: {s}")
    assert not bad, bad
