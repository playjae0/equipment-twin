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
    await open("#tray-flow/3");await until(()=>q("#flowPlay"),"flow",8);
    await ok(q("#empty").hidden&&W.__t.S.lay.flow,"layout open");
    q("#flowSpeed").value="10";q("#flowSpeed").dispatchEvent(new W.Event("change",{bubbles:true}));
    await nap(3200);click("#flowPlay");await nap(250);
    const label=q("#flowCount").textContent;
    await R("passed",label);await ok(parseInt(label)>0,"gate");
    await nap(400);await ok(q("#flowCount").textContent===label,"pause");
    click("[data-flow=reset]");await ok(parseInt(q("#flowCount").textContent)===0,"reset");
  }catch(e){await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();