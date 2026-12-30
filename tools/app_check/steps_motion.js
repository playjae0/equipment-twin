const f = document.getElementById("f"), R = (k, v) => fetch("/report", { method: "POST", body: JSON.stringify({ k, v }) });
const nap = ms => new Promise(r => setTimeout(r, ms));
let W, D;
const until = async (c, what, s = 40) => { for (let i = 0; i < s * 5; i++) { try { if (c()) return true; } catch {} await nap(200); } await R("FAIL", "기다림 끝: " + what); throw Error("멈춤"); };
const ok = (c, t) => R(c ? "ok" : "FAIL", t);
const q = s => D.querySelector(s), click = s => { const e = typeof s === "string" ? q(s) : s; if (!e) { R("FAIL", "없음 " + s); return; } e.click(); };
const byText = (t, sel = "button") => [...D.querySelectorAll(sel)].find(e => e.offsetParent && e.textContent.trim().includes(t));
const open = async h => { f.src = "about:blank"; await nap(200); f.src = "/t/app" + (h || ""); await until(() => { W = f.contentWindow; D = f.contentDocument; return W.__t; }, "화면 시작", 30); await nap(500); };
const give = async list => { const dt = new DataTransfer(); for (const [k, n, t] of list) dt.items.add(new File([await (await fetch("/t/file?k=" + k)).blob()], n, { type: t })); const p = q("#pick"); p.files = dt.files; p.dispatchEvent(new Event("change", { bubbles: true })); };
(async () => {
  try {
    await open(); const S=()=>W.__t.S,id=await(await fetch("/t/unit")).text();
    await open("#"+id+"/7"); await until(()=>q("#mpPlay")&&S().u.shape,"동작 화면");
    const change=(sel,v,ev="change")=>{const t=q(sel);t.value=v;t.dispatchEvent(new W.Event(ev,{bubbles:true}));};
    const act=k=>click('[data-mp="'+k+'"]');
    const [a,b]=S().parts;
    W.__t.tap(a.id);act("add");change("#mpKind","lin");change("#mpDir",0);
    change('[data-param="min"]',-5000);change('[data-param="max"]',5000);
    act("pick");
    const canvas=q("#cv"),rect=canvas.getBoundingClientRect();
    for (const f of [.38,.59]) for (const type of ["pointerdown","pointerup"])
      canvas.dispatchEvent(new W.PointerEvent(type,{clientX:rect.x+rect.width*f,clientY:rect.y+rect.height*.56,pointerId:1,bubbles:true}));
    await ok(Math.abs(+q("#val0").value)>0,"두 점으로 직선축 이동");act("home");
    change('[data-param="min"]',-100);change('[data-param="max"]',100);
    W.__t.tap(b.id);act("add");change("#mpKind","lin");change("#mpDir",2);change("#mpParent",0);
    act("record"); change("#jog0",40,"input");change("#jog1",25,"input");act("record");
    const mv=p=>W.__t.M3.get(p.id).mv;
    await ok(mv(a).position.x===40&&mv(b).position.x===40&&mv(b).position.z===25,"상위 축 따라가기");
    change("#mpTime",1,"input");await ok(mv(b).position.x===20,"중간 위치");
    change("#mpTime",.5,"input");await ok(mv(b).position.x===6.25,"부드러운 출발");
    change("#mpMode","linear");change("#mpTime",.5,"input");await ok(mv(b).position.x===10,"등속");
    change("#val0",9999);await ok(mv(b).position.x===10,"범위 초과 차단");
    act("save");await until(()=>q('[data-mp="save"]').disabled&&q("#toast").textContent.includes("저장했습니다"),"저장");
    act("home");act("play");await until(()=>mv(a).position.x===40,"끝점",15);
    W.__t.goStep(5);await ok(mv(b).position.length()===0,"원래 형상 복귀");
    await open("#"+id+"/7");await until(()=>q("#jog1")&&S().u.shape,"저장 후 다시 열기");
    await ok(q("#mpTime").max==="2","경로 유지");
  } catch(e){await R("FAIL",String(e.stack||e));}
  await R("DONE","");
})();