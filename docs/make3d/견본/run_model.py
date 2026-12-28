"""사내 모델(OpenAI 형식 Chat Completions, 이미지 입력)로 같은 자료를 돌린다. 도구 호출은 쓰지 않는다.
환경 변수: LLM_BASE_URL(예 https://주소/v1)  LLM_API_KEY  LLM_MODEL
사용: python run_model.py --rounds 3        결과: runs/날짜시각/
      python run_model.py --code 답.py      채팅창에서 받은 코드만 실행·그림 만들기"""
import os,sys,re,json,ast,time,base64,io,subprocess,argparse,urllib.request
from PIL import Image
H=os.path.dirname(os.path.abspath(__file__)); PY=sys.executable
A=argparse.ArgumentParser(); A.add_argument("--rounds",type=int,default=3); A.add_argument("--code"); A.add_argument("--no-dxf",action="store_true",help="그림만 넣고 DXF 값은 빼기"); A.add_argument("--timeout",type=int,default=900); a=A.parse_args()
run=os.path.join(H,"runs",time.strftime("%m%d_%H%M%S")); os.makedirs(run); use=[0,0,0]
def img(im,w=2000):
    im=im.convert("RGB"); im.thumbnail((w,w)); b=io.BytesIO(); im.save(b,"JPEG",quality=88); return {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(b.getvalue()).decode()}}
T=lambda s:{"type":"text","text":s}
def call(ms):
    out=""
    for _ in range(4):                                  # 답이 길어 잘리면 이어 받는다
        rq=urllib.request.Request(os.environ["LLM_BASE_URL"].rstrip("/")+"/chat/completions",json.dumps({"model":os.environ["LLM_MODEL"],"messages":ms+([{"role":"assistant","content":out},{"role":"user","content":"끊긴 글자 바로 다음부터 이어서만 써라. 앞을 반복하지 말고 코드 블록을 새로 열지 마라."}] if out else [])}).encode(),{"Content-Type":"application/json","Authorization":"Bearer "+os.environ.get("LLM_API_KEY","")})
        r=json.load(urllib.request.urlopen(rq,timeout=a.timeout)); u=r.get("usage",{}); use[0]+=1; use[1]+=u.get("prompt_tokens",0); use[2]+=u.get("completion_tokens",0)
        c=r["choices"][0]; out+=c["message"]["content"] or ""
        if c.get("finish_reason")!="length": break
    return out
def code(s):
    b=re.findall(r"```(?:python|py)?\s*\n(.*?)(?:\n```|\Z)",s,re.S); return max(b,key=len) if b else s
def check(src):                                         # 허용 밖의 모듈·파일 접근을 막는다
    for n in ast.walk(ast.parse(src)):
        m=[x.name for x in n.names] if isinstance(n,ast.Import) else [n.module or ""] if isinstance(n,ast.ImportFrom) else []
        for x in m:
            if x.split(".")[0] not in("cadquery","math","functools","itertools"): raise ValueError(f"허용하지 않는 모듈: {x}")
        if isinstance(n,ast.Name) and n.id in("open","exec","eval","__import__","compile"): raise ValueError(f"허용하지 않는 함수: {n.id}")
        if isinstance(n,ast.Attribute) and n.attr in("exporters","importers","export","exportStep","exportStl"): raise ValueError(f"파일 쓰기는 하지 않는다: {n.attr}")
def build(src,o):
    os.makedirs(o,exist_ok=True); f=os.path.join(o,"unit.py"); open(f,"w",encoding="utf-8").write(src)
    try:
        check(src); p=subprocess.run([PY,f"{H}/tools/build.py",f,o],capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=900,env={**os.environ,"PYTHONIOENCODING":"utf-8"})
        if p.returncode: return False,(p.stderr or p.stdout)[-2500:]
        return True,p.stdout
    except subprocess.TimeoutExpired: return False,"실행이 15분을 넘겼다. 불리언 연산과 필렛을 줄여라."
    except Exception as e: return False,f"{type(e).__name__}: {e}"
def render(o):
    for v in(["iso","iso2","뒤=1300,1300,1000:600,250,610:620","푸셔=1000,-1500,1100:720,-320,790:420"],["front","right","top","--line"]):
        p=subprocess.run([PY,f"{H}/tools/render.py",o]+v,capture_output=True,text=True,errors="replace")
        if p.returncode: print("그림 실패:",p.stderr[-500:])
    g=os.path.join(o,"render"); return [(n,Image.open(os.path.join(g,n))) for n in sorted(os.listdir(g))] if os.path.isdir(g) else []
def finish(o):
    print("마지막 결과:",os.path.join(o,"unit.glb"))
if a.code:
    ok,m=build(open(a.code,encoding="utf-8").read(),os.path.join(run,"v1")); print(m)
    if ok: render(os.path.join(run,"v1")); finish(os.path.join(run,"v1"))
    sys.exit(0 if ok else 1)
from dxf_text import all_facts
I=os.path.join(H,"input"); first=[T(open(f"{H}/PROMPT.md",encoding="utf-8").read()+"\n\n답은 unit.py 전체를 ```python 블록 하나로만 준다."+("" if a.no_dxf else "\n\n# DXF 에서 뽑은 값\n"+all_facts(I)))]
for n in sorted(os.listdir(I)):
    if n.endswith(".png"):
        im=Image.open(os.path.join(I,n)); first+=[T("자료 그림: "+n),img(im)]
        if n.startswith("TRU-100"):
            for t,b in(("평면도",(.05,.05,.46,.44)),("정면도",(.04,.40,.46,.96)),("우측면도",(.42,.36,.70,.96)),("상세",(.58,.02,1,.34)),("부품표·주기",(.70,.52,1,1))): first+=[T("조립도 확대: "+t),img(im.crop((int(b[0]*im.width),int(b[1]*im.height),int(b[2]*im.width),int(b[3]*im.height))))]
base=[{"role":"user","content":first}]; src=code(call(base)); best=None; log=[]
for k in range(1,a.rounds+1):
    o=os.path.join(run,f"v{k}")
    for t in range(4):
        ok,m=build(src,o); print(f"v{k} 실행 {t+1}회:", "성공" if ok else "실패", m.strip().splitlines()[-1] if m.strip() else ""); log.append([k,t+1,ok,m[-300:]])
        if ok or t==3: break
        src=code(call(base+[{"role":"assistant","content":"```python\n"+src+"\n```"},{"role":"user","content":"실행 오류다. 원인을 고친 unit.py 전체를 다시 준다.\n"+m}]))
    if not ok: break
    best=o; g=render(o)
    if k<a.rounds:
        src=code(call(base+[{"role":"assistant","content":"```python\n"+src+"\n```"},{"role":"user","content":[T("실행 결과다.\n"+m+"\n아래 그림을 도면과 비교해 빠진 부품, 위치·크기가 다른 부품, 떠 있거나 파고든 부품, 단순해 보이는 부품을 고친 unit.py 전체를 다시 준다.")]+[x for n,im in g for x in(T(n),img(im,1400))]}]))
if best: finish(best)
json.dump({"model":os.environ.get("LLM_MODEL"),"calls":use[0],"prompt_tokens":use[1],"completion_tokens":use[2],"log":log,"final":best and os.path.basename(best)},open(os.path.join(run,"summary.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=1); print("결과 폴더:",run,"호출",use[0],"토큰",use[1],use[2])
