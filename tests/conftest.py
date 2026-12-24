import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
# 시험은 이 PC의 config/inhouse.yaml(실제 API)을 읽지 않는다. 결과가 PC마다 달라지거나 API를 부르는 것을 막는다.
os.environ["EQTWIN_CONFIG"] = str(_ROOT / "config" / "default.yaml")
os.environ.pop("EQTWIN_LLM_KEY", None)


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
