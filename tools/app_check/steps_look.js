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
    const id = await (await fetch("/t/unit")).text(), S = () => W.__t.S;
    await open("#" + id + "/3"); await until(() => S().parts.length && S().u.shape, "설비", 20);
    await until(() => q('[data-do="look"]'), "단추", 8);
    const rev = S().u.rev, n = S().u.vers.length;
    await ok(q("#right, body").textContent.includes("사진과 비교해 한 번 고치기"), "단추 이름");
    click('[data-do="look"]');
    await until(() => S().busy, "시작", 8); await until(() => !S().busy && S().u.rev === rev + 1, "새 판", 90);
    await ok(S().u.vers.length === n + 1 && S().u.vers[0].t === "사진과 비교해 고침", "새 판 기록");
    await ok(S().msgs.at(-1).t.includes("출력") && !S().err, "토큰 안내");
    await ok(S().parts.length > 0 && !S().parts.some(p => p.todo), "3D 표시");
    W.__t.goStep(5); q("#text").value = "되돌리기"; q("#say").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await until(() => S().u.vers[0].t.includes("되돌림"), "되돌리기", 20);
    await ok(S().u.rev > rev, "되돌리기");
  } catch (e) { await R("FAIL", String(e.stack || e)); }
  await R("DONE", "");
})();
