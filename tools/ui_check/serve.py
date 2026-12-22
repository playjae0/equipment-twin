"""UI 점검용 서버: 작업대 + (선택) 가짜 LLM(부품 외곽 상자 코드). python serve.py <port> <work> [llm]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import uvicorn  # noqa: E402

from eqtwin.config import load_config  # noqa: E402
from eqtwin.llm.clients import ScriptClient  # noqa: E402
from eqtwin.ui.app import create_app  # noqa: E402

CODE = ("```python\nimport cadquery as cq\n\n\ndef build(dwg):\n    w, d, h = dwg.size\n"
        "    return cq.Workplane('XY').box(max(w, 1), max(d, 1), max(h, 1), centered=False)\n```")
cfg = load_config(None)
cfg.setdefault("ui", {})["work_dir"] = sys.argv[2]
app = create_app(cfg)
if len(sys.argv) > 3 and sys.argv[3] == "llm":
    app.state.session.client_factory = lambda: ScriptClient(fn=lambda req: CODE)
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
