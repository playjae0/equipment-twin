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
    await open(); const S = () => W.__t.S, id = await (await fetch("/t/unit")).text(); await open("#" + id + "/3"); await until(() => S().parts.length && S().u.shape, "설비", 20); await nap(600);
    await ok(q('[data-do="dname"]'), "이름 붙이기 단추"); await shot("r1_처음"); click('[data-do="dname"]'); await until(() => S().u.dims.length === 3 && !S().busy, "이름 붙이기", 60); await nap(500); await ok(S().parts.length === 49, "모양 그대로"); await shot("r2_치수");
    const i = q("[data-dv]"), was = +i.value; await R("치수", S().u.dims.map(d => d.label + "=" + d.value + " 부품 " + d.parts.length).join(", ")); i.value = String(was + 20); i.dispatchEvent(new Event("change", { bubbles: true })); await nap(300); await ok(q('[data-do="dset"]'), "바꾸기 단추"); await shot("r3_바꿈"); const v = S().u.rev; click('[data-do="dset"]'); await until(() => !S().busy, "다시 만들기", 60); await nap(600);
    await ok(S().u.rev === v + 1, "새 판"); await R("대화", S().msgs.slice(-2).map(m => m.t).join(" / ")); await R("오류", S().err || "없음"); click('[data-st="5"]'); await nap(700); await shot("r4_뒤");
  } catch (e) { await R("FAIL", String(e && e.stack || e)); }
  await R("DONE", "");
})();