"""시험 전용 서버(8011): 화면을 iframe에 넣고 눌러 본 결과와 그림을 받아 적는다. terra의 지난 답을 다시 틀어 준다."""
import base64
import json
import shutil
import sys
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, Response

REPO = Path(sys.argv[1])
OUT = Path(sys.argv[2])
STEPS = Path(sys.argv[3]).read_text(encoding="utf-8")
sys.path.insert(0, str(REPO))
from eqtwin.config import load_config  # noqa: E402
from eqtwin.llm.clients import ScriptClient  # noqa: E402
from eqtwin.ui.app import create_app  # noqa: E402

shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
cfg = load_config()
cfg.setdefault("ui", {})["library_dir"] = str(OUT / "library")
cfg["make"] = {"rounds": 0}
import re
app = create_app(cfg)
old = REPO / "runs/make_unit/on2_1"
PLAN, CODE = (REPO / "runs/make_plan/on2/plan.json").read_text(encoding="utf-8"), (old / "v1/unit.py").read_text(encoding="utf-8")


def NAME(c):
    """시험용: 코드에 실제로 쓰인 숫자 세 개에 이름을 붙인다."""
    import re as _re
    k = c.index("def ")
    head, body, top = c[:k], c[k:], []
    for n in list(dict.fromkeys(_re.findall(r"(?<![\w.\-])\d{3,4}(?![\w.])", body)))[:3]:
        name = f"SIZE_{n}"
        body = _re.sub(rf"(?<![\w.\-]){n}(?![\w.])", name, body)
        top.append(f"{name} = {n}  # 시험 치수 {n} (mm)")
    return head + "\n".join(top) + "\n\n\n" + body


def answer(req):
    time.sleep(.5)
    t = req.messages[-1].text
    if "사람이 숫자만 고쳐 쓸 수 있게 정리한다" in t:
        c = t.split("```python\n")[1].split("\n```")[0]
        return "```python\n" + NAME(c) + "\n```"
    if '"do": "고침", "reply"' in t:
        said = t.split("[사용자의 말]\n")[1].split("\n")[0]
        if said == "시험용 모호한 요청":
            return json.dumps({"do": "물음", "reply": "어느 쪽인지 구분하기 어렵습니다. 어느 방향인가요?", "choices": ["왼쪽", "오른쪽"]})
        if "?" in said or said in ("왼쪽", "오른쪽"):
            return '{"do":"답","reply":"그림에는 파란 상자가 있는데 3D에는 없습니다.","ids":[],"note":"이송 롤러 위에는 물건을 받는 상자를 둔다"}'
        pid = t.split("[사용자가 고른 부품]\n")[1].split("\n")[0].split(", ")[0]
        return json.dumps({"do": "고침", "reply": "고른 부품을 20 mm 올리겠습니다.", "ids": [pid], "work": "20 mm 위로"}, ensure_ascii=False)
    if "[고칠 함수]" in t:
        f = t.split("[고칠 함수]\n```python\n")[1].split("\n```")[0]
        return "```python\n" + f + "\n```"
    return f"```python\n{CODE}\n```" if "CadQuery 2.x" in req.messages[-1].text else PLAN


app.state.library.client_factory = lambda: ScriptClient(fn=answer)
IMG = next((REPO / "docs/make3d/시험자료_v1/2_캡처만").glob("01*.png"))
DXF = REPO / "runs/sets/base5/Heat block.dxf"

HOOK = """<script>Object.defineProperty(document,'hidden',{get:()=>false});const R=(k,v)=>fetch('/report',{method:'POST',body:JSON.stringify({k,v})});
addEventListener('error',e=>R('ERROR',(e.message||'load '+(e.target.src||e.target.href))+' @'+(e.filename||'').split('/').pop()+':'+e.lineno+':'+e.colno),true);
addEventListener('unhandledrejection',e=>R('ERROR','promise '+(e.reason&&e.reason.stack||e.reason)));</script>"""


@app.get("/t/app")
def tapp():
    h = (REPO / "eqtwin/ui/static/app/index.html").read_text(encoding="utf-8")
    return HTMLResponse(h.replace("<head>", "<head>" + HOOK))


def ready():
    """지난번 terra 코드로 설비 하나를 바로 만들어 둔다."""
    lib = app.state.library
    f = lib.add_file("앞왼쪽.png", IMG.read_bytes())
    u = lib.new_unit("시험 설비", "", [f["id"]])
    for _ in range(2):
        lib.start(u["id"], "build")
        lib.jobs[u["id"]]["thread"].join()
    return u["id"]


UID = ready()


@app.get("/t/unit")
def tunit():
    return Response(UID)


@app.get("/t/file")
def tfile(k: str):
    return Response((IMG if k == "img" else DXF).read_bytes())


@app.get("/t")
def page():
    return HTMLResponse("<!DOCTYPE html><meta charset=utf-8><title>화면 시험 중</title><p>화면 시험 중입니다. 끝나면 닫아도 됩니다. <b id=s></b></p>"
                        "<iframe id=f style='width:1366px;height:768px;border:1px solid #999'></iframe><script>" + STEPS + "</script>")


@app.post("/report")
async def report(req: Request):
    b = json.loads(await req.body())
    if b["k"] == "shot":
        n, d = b["v"]
        (OUT / f"{n}.png").write_bytes(base64.b64decode(d.split(",", 1)[1]))
        b["v"] = n
    with (OUT / "log.txt").open("a", encoding="utf-8") as f:
        f.write(f"{b['k']}: {b['v']}\n")
    print(b["k"], str(b["v"])[:400], flush=True)
    if b["k"] == "DONE":
        threading.Timer(.5, lambda: setattr(server, "should_exit", True)).start()
    return {}

server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8011, log_level="warning"))
late = threading.Timer(280, lambda: setattr(server, "should_exit", True))
late.daemon = True          # 다 끝났으면 기다리지 않고 꺼진다
late.start()
import webbrowser  # noqa: E402

threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:8011/t")).start()
server.run()
