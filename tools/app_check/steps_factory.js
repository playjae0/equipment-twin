const f = document.getElementById("f"), R = (k, v) => fetch("/report", { method: "POST", body: JSON.stringify({ k, v }) });
const nap = ms => new Promise(r => setTimeout(r, ms));
let W, D;
const until = async (c, what, s = 40) => { for (let i = 0; i < s * 5; i++) { try { if (c()) return true; } catch {} await nap(200); } await R("FAIL", "기다림 끝: " + what); throw Error("멈춤"); };
const ok = (c, t) => R(c ? "ok" : "FAIL", t);
const q = s => D.querySelector(s), click = s => { const e = typeof s === "string" ? q(s) : s; if (!e) { R("FAIL", "없음 " + s); return; } e.click(); };
const byText = (t, sel = "button") => [...D.querySelectorAll(sel)].find(e => e.offsetParent && e.textContent.trim().includes(t));
const open = async h => { f.src = "about:blank"; await nap(200); f.src = "/t/app" + (h || ""); await until(() => { W = f.contentWindow; D = f.contentDocument; return W.__t; }, "화면 시작", 30); await nap(500); };
(async () => {
  try {
    const act=k=>click('[data-line="'+k+'"]');
    await open("#factory-line/3");
    await until(()=>q("#linePlay"),"factory",10);
    const t=W.__t,stat=()=>q("#lineStats").textContent;
    await nap(900);await R("initial",stat());
    act("play");await nap(400);const paused=stat();await nap(350);await ok(paused===stat(),"pause");
    act("reset");await nap(300);await ok(stat().includes("투입 0개"),"reset");
    act("remove");t.layTap({at:[-22500,3000]});
    await ok(q("#left").textContent.includes("확인하세요"),"disconnected");
    act("draw");t.layTap({at:[-26000,3000]});t.layTap({at:[-19000,3000]});
    await ok(!q("#left").textContent.includes("확인하세요"),"reconnect");
    act("road");t.layTap({at:[24000,-14000]});t.layTap({at:[22000,-14000]});
    act("finish");
    q("#lineText").value="AGV 80대";act("parse");await ok(q("#lineConfirm").hidden,"validation");
    q("#lineText").value="투입 4초, 검사 8초, AGV 5대";act("parse");act("confirm");
    await ok(q("#line_agvs").value==="5"&&q("#line_check").value==="8","commands");
    await ok(q("#pins [data-floor]"),"labels");
    const key="eqtwin.factory.v1",before=W.localStorage.getItem(key);
    try{
      act("store");await open("#factory-line/3");
      await ok(q("#line_agvs").value==="5"&&q("#line_check").value==="8","reload conditions");
      await ok(JSON.parse(W.localStorage.getItem(key)).road[1][0]===22,"saved road");
    }finally{
      if(before===null)W.localStorage.removeItem(key);else W.localStorage.setItem(key,before);
    }
    if(q('#lineUnit option[value="u-5554cbd5"]')){
      const a=q("#lineUnit");a.value="u-5554cbd5";a.dispatchEvent(new W.Event("change",{bubbles:true}));
      await until(()=>!q("#lineLink").textContent.includes("불러오는"),"link",30);
      await R("link",q("#lineLink").textContent);
      await ok(q("#line_check").disabled,"machine");
      act("play");await nap(900);await R("linked",stat());
    }
  }catch(e){await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();