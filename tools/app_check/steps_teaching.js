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
    const id=await(await fetch("/t/unit")).text();
    await open("#"+id+"/5");
    const T=W.__t,S=T.S;
    await until(()=>S.u.shape&&q("#teachSend"),"고치기");
    const a=S.parts[0],b=S.parts[1];
    function role(part,v){
      T.tap(part.id);const el=q("#teachRole");el.value=v;el.dispatchEvent(new W.Event("change",{bubbles:true}));
    }
    for(const p of S.parts)S.u.mo[p.id]={role:"fixed",ax:"x",k:""};
    role(a,"x");role(b,"z");
    S.g3=[{k:"pt",a:[0,0,0]},{k:"pt",a:[45,0,30]}];
    T.tap(b.id);click("#teachSend");
    await until(()=>q("#mpPlay"),"동작 제안");
    click('[data-row="1"] button');
    await ok(T.M3.get(b.id).mv.position.distanceTo(new W.THREE.Vector3(45,0,30))<.01,"직교축 종속 이동");
    click('[data-mp="cancelProposal"]');
    await ok(!q("#jog0"),"제안 취소");
    T.goStep(5);
    role(a,"j1");role(b,"j2");
    S.u.mo[a.id].at=[0,0,0];S.u.mo[b.id].at=[100,0,0];
    const m=T.teaching.infer();
    const path=T.teaching.propose(m,[[100,100,0],[-100,100,0]]);
    await ok(path.points[1].values[0]===90&&path.points[1].values[1]===0,"두 팔 역기구학");
    let blocked=false;
    try{T.teaching.propose(m,[[100,100,0],[240,0,0]])}catch(e){blocked=e.message.includes("범위")}
    await ok(blocked,"도달 범위 차단");
    S.g3=[];T.tap(a.id);click("#teachSend");
    await until(()=>q("#mpPlay"),"시험 경로");
    click('[data-mp="save"]');await until(()=>!q('[data-mp="cancelProposal"]'),"저장");
    await open("#"+id+"/7");await until(()=>q("#jog1"),"다시 열기");
    await ok(q("#mpTime").max==="6","시험 경로 저장");
  }catch(e){await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();