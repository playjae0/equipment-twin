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
    const act=k=>click('[data-age="'+k+'"]');
    await open("#aging-cell/3");await until(()=>q("#ageTime"),"aging",10);
    await ok(!q("#empty").hidden===false&&W.__t.S.lay.aging,"assembly");
    act("reset");
    const seek=v=>{q("#ageTime").value=v;q("#ageTime").dispatchEvent(new W.Event("input",{bubbles:true}));};
    seek(22);await ok(q("#ageStatus").textContent.includes("디버팅"),"divert");
    seek(24);await ok(q("#ageStatus").textContent.includes("OCV"),"inspection");
    act("cover");act("shoot");
    const shots=()=>[...D.querySelectorAll("#ageImages img")];
    await until(()=>shots().length===3,"photos",10);
    await ok(new Set(shots().map(i=>i.src)).size===3&&shots().every(i=>i.src.length>50000),"assembly views");
    if(W.__t.U.some(x=>x.id==="u-5554cbd5")){
      act("view5");const select=q("#ageUnit");select.value="u-5554cbd5";select.dispatchEvent(new W.Event("change",{bubbles:true}));
      await until(()=>q("[data-offset]"),"unit replacement",25);
      q("[data-offset]").value=150;act("align");await ok(q("#left").textContent.includes("대체"),"replace and align");
    }
    act("view4");act("shoot");
    await until(()=>shots().length===3,"isolated");
    await R("length",shots().map(i=>i.src.length).join(","));
    await ok(new Set(shots().map(i=>i.src)).size===3,"unit views");
    act("send");await until(()=>W.__t.S.u&&W.__t.S.u.files.length===3,"3 photos",20);
    await ok(W.__t.S.step===1&&!W.__t.S.busy,"photo input only");
  }catch(e){await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();