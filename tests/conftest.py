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
