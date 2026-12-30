import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
# 시험은 이 PC의 config/inhouse.yaml(실제 API)을 읽지 않는다. 결과가 PC마다 달라지거나 API를 부르는 것을 막는다.
os.environ["EQTWIN_CONFIG"] = str(_ROOT / "config" / "default.yaml")
os.environ.pop("EQTWIN_LLM_KEY", None)
