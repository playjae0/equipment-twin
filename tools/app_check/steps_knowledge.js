const f = document.getElementById("f"), R = (k, v) => fetch("/report", { method: "POST", body: JSON.stringify({ k, v }) });
const nap = ms => new Promise(r => setTimeout(r, ms));
let W, D;
const until = async (c, what, s = 40) => { for (let i = 0; i < s * 5; i++) { try { if (c()) return true; } catch {} await nap(200); } await R("FAIL", "기다림 끝: " + what); throw Error("멈춤"); };
const ok = (c, t) => R(c ? "ok" : "FAIL", t);
const q = s => D.querySelector(s), click = s => { const e = typeof s === "string" ? q(s) : s; if (!e) { R("FAIL", "없음 " + s); return; } e.click(); };
const byText = (t, sel = "button") => [...D.querySelectorAll(sel)].find(e => e.offsetParent && e.textContent.trim().includes(t));
async function data(u) { const b = await (await fetch(u)).blob(); return new Promise(r => { const x = new FileReader(); x.onload = () => r(x.result); x.readAsDataURL(b); }); }
async function shot(name) { // 화면을 SVG에 담아 그림으로 바꾼다
  const c = D.documentElement.cloneNode(true), css = await (await fetch("/static/app/app.css")).text(); c.querySelectorAll("script,link").forEach(e => e.remove());
  const T = W.__t; if (!q("#work").hidden && !q("#stage").hidden) { T.paint(); T.draw(); const cv = q("#cv"), im = document.createElement("img"); im.src = cv.toDataURL(); im.style.cssText = "display:block;width:100%;height:100%"; c.querySelector("#cv").replaceWith(im); }
  for (const im of c.querySelectorAll("img")) { const s = im.getAttribute("src"); if (s && s.startsWith("/")) try { im.setAttribute("src", await data(s)); } catch {} }
  const live = [...D.querySelectorAll("input,textarea,select")], cl = [...c.querySelectorAll("input,textarea,select")]; live.forEach((e, i) => { if (e.tagName === "INPUT") cl[i].setAttribute("value", e.value); else if (e.tagName === "TEXTAREA") cl[i].textContent = e.value; else [...cl[i].options].forEach((o, k) => o.toggleAttribute("selected", k === e.selectedIndex)); });
  const st = document.createElement("style"); st.textContent = css; c.querySelector("head").append(st); c.setAttribute("xmlns", "http://www.w3.org/1999/xhtml");
  const dlg = q("#dlg").open; if (dlg) { const d = c.querySelector("#dlg"); d.style.cssText = "position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:9;display:block"; }
  const xml = new XMLSerializer().serializeToString(c), svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1366" height="768"><foreignObject width="1366" height="768">${xml}</foreignObject></svg>`;
  await new Promise(res => { const i = new Image(); i.onload = async () => { await nap(300); const k = document.createElement("canvas"); k.width = 1366; k.height = 768; const x = k.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, 1366, 768); x.drawImage(i, 0, 0); try { await R("shot", [name, k.toDataURL("image/png")]); } catch (e) { await R("FAIL", "그림 " + name + " " + e); } res(); }; i.onerror = async () => { await R("FAIL", "그림 만들기 " + name); res(); }; i.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg); });
}
const open = async h => { f.src = "about:blank"; await nap(200); f.src = "/t/app" + (h || ""); await until(() => { W = f.contentWindow; D = f.contentDocument; return W.__t; }, "화면 시작", 30); await nap(500); };
const give = async list => { const dt = new DataTransfer(); for (const [k, n, t] of list) dt.items.add(new File([await (await fetch("/t/file?k=" + k)).blob()], n, { type: t })); const p = q("#pick"); p.files = dt.files; p.dispatchEvent(new Event("change", { bubbles: true })); };
(async () => {
  try {
    await open(); const S = () => W.__t.S, id = await (await fetch("/t/unit")).text(); await open("#" + id + "/5"); await until(() => S().parts.length && S().u.shape, "설비", 20); await nap(400);
    const send = async t => { const i = q("#text"); i.value = t; q("#say").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); await nap(1500); await until(() => !S().busy, "답", 60); await nap(400); };
    const n = () => D.querySelectorAll(".know>div").length;
    await ok(n() === 0, "처음에는 비어 있음"); await send("기억해: 롤러 끝에는 베어링 하우징을 둔다"); await ok(n() === 1, "말로 저장"); await send("롤러 위가 비어 보이지 않아?"); await ok(q(".know .on"), "쓴 줄 표시"); await ok(q('[data-do="learn"]'), "기억하기 단추"); await shot("k1_권함");
    const key=q('[data-do="learn"]').dataset.candidate;
    const candidate=async()=> (await (await fetch('/api/knowledge?full=true')).json()).rows.find(r=>r.id===key);
    const pending=await candidate();
    await ok(pending?.state==="검토 대기"&&pending.refs[0].id===id,"원본과 연결된 자동 후보");
    click('[data-do="learn"]'); await nap(700); await ok(n() === 2 && !q('[data-do="learn"]'), "눌러서 저장"); const confirmed=await candidate();
    await ok(confirmed?.state==="확인됨"&&confirmed.original===pending.original,"후보 원문 유지");
    const p = q(".know"); p.scrollIntoView(); await nap(300); await shot("k2_저장"); click('[data-do="kdel"]'); await nap(700); await ok(n() === 1, "지우기");
  } catch (e) { await R("FAIL", String(e && e.stack || e)); }
  await R("DONE", "");
})();
