import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import pytest  # noqa: E402


@pytest.fixture(scope="session")
def testset(tmp_path_factory):
    """합성 시험 세트(27장)를 한 번만 만든다."""
    from eqtwin.testset.gen import generate
    out = tmp_path_factory.mktemp("testset")
    rep = generate(out)
    return out, rep


@pytest.fixture(scope="session")
def assyset(tmp_path_factory):
    """조립 시험 세트(4장) + 부품도 정답 STEP(model 결과 대신)."""
    from eqtwin.testset import assy as TA
    out = tmp_path_factory.mktemp("assy")
    work = out / "_work"
    cache: dict = {}
    ans = {a["name"]: a for a in TA.generate(out, work)}
    models = out / "_models"
    for n in TA.ASSEMBLIES:
        TA.write_part_models(n, models, work, cache)
    return out, ans, models
