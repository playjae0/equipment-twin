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
    const id=await(await fetch('/t/unit')).text(), url='/api/units/'+id;
    const get=async()=> (await (await fetch(url)).json()).plan.parts;
    const plan=(await (await fetch(url)).json()).plan;
    for(const p of plan.parts){delete p.ask;delete p.pass;delete p.mode;}
    const [a,b,c]=plan.parts;
    Object.assign(a,{mode:"유닛형",group:true,ask:{kind:"mode",q:"따로 선택해야 하나요?"}});
    Object.assign(b,{mode:"일체형",ask:{kind:"mode",q:"구조를 나눌까요?"}});
    await fetch(url+'/plan',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(plan)});
    await open('#'+id+'/2');
    const fields=()=>D.querySelectorAll('[data-fk="mode"]');
    await until(()=>fields().length>=3,'분리 수준',8);
    await ok(fields()[0].value==='유닛형'&&fields()[2].value==='','추천 및 기존 계획');
    click('[data-av="부품형"]');await nap(700);
    click('[data-ans][data-av=""]');await nap(700);
    const el=fields()[2];el.value='유닛형';el.dispatchEvent(new W.Event('change',{bubbles:true}));await nap(800);
    click('#refSetup');await until(()=>q('#saveRefs'),'참고 설정',8);
    q('#opt_knowledge').value='off';q('#opt_parts').value='off';click('#saveRefs');
    await until(()=>!q('#dlg').open,'참고 설정 저장',8);
    const size=q('[data-sz="realY"]');
    size.value='777';size.dispatchEvent(new W.Event('change',{bubbles:true}));
    await until(()=>W.__t.S.u.want?.[1]===777,'폭 변경',8);
    const [x,y,z]=await get();
    await ok(x.mode==='부품형'&&!x.group&&!x.ask&&x.why===a.why,'선택 및 근거 보존');
    await ok(y.mode==='일체형'&&y.pass,'모름은 추천 유지');
    await ok(z.mode==='유닛형'&&z.group,'기존 계획 직접 변경');
    await open('#'+id+'/2');
    await ok(q('[data-sz="realY"]').value==='777'&&q('#refSetup').textContent.includes('지식 끄기 / 부품 끄기'),'폭·참고 설정 유지');
    click('[data-do="nosize"]');await until(()=>!W.__t.S.u.realY,'크기 지우기',6);
    await ok(fields()[0].value==='부품형'&&!q('[data-ans]'),'다시 열기');
  }catch(e){await R('FAIL',String(e.stack||e))}
  await R('DONE','');
})();
