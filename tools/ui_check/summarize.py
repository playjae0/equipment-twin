"""바퀴 폴더의 flow.json·metrics.json → summary.json(재렌더 뒤 다시 모을 때). python summarize.py <바퀴 폴더>"""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
old = json.loads((root / "summary.json").read_text(encoding="utf-8")) if (root / "summary.json").exists() else {}
out = {}
for d in sorted(p for p in root.iterdir() if (p / "flow.json").exists()):
    flow = json.loads((d / "flow.json").read_text(encoding="utf-8"))
    met = json.loads((d / "metrics.json").read_text(encoding="utf-8")) if (d / "metrics.json").exists() else {}
    out[d.name] = {"completed": flow["completed"], "steps": flow["steps"], "http_errors": flow["http_errors"],
                   "exceptions": flow["exceptions"], "server_errors": old.get(d.name, {}).get("server_errors", []),
                   "internal_terms": sorted({t for v in met.values() for t in v["internal_terms"]}),
                   "low_contrast": sorted({(x["text"], x["ratio"]) for v in met.values() for x in v["low_contrast"]})[:15]}
(root / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: [v["completed"], len(v["internal_terms"]), len(v["low_contrast"]), len(v["http_errors"])] for k, v in out.items()}))
