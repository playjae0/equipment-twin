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
    const id=await (await fetch('/t/unit')).text();
    const rows=()=>D.querySelectorAll('[data-row-index]');
    const change=(sel,v,ev="change")=>{const el=q(sel);el.value=v;el.dispatchEvent(new W.Event(ev,{bubbles:true}));};
    const path='/api/units/'+id,unit=await(await fetch(path)).json();
    const program={rev:unit.rev,mode:"linear",axes:[{name:"상승",kind:"lin",dir:[0,0,1],pivot:[0,0,0],min:0,max:300,parent:-1,members:[unit.parts[0].id]}],
      points:[{seconds:1,values:[0]},{seconds:3,values:[260]}]};
    const response=await fetch(path+"/motion",{method:'PUT',headers:{"Content-Type":"application/json"},body:JSON.stringify(program)});
    await ok(response.ok,"테스트용 축 경로 저장");
    await open("#assemblies");
    await until(()=>rows().length>=3,"예시 배치",12);
    const snap=()=>{click("#asFit");return q("#asCanvas").toDataURL();};
    const first=snap();await R("shot",["assembly",first]);
    change('#asTime',500,'input');
    const second=snap();
    await ok(first!==second&&q("#asClock").textContent.includes('2.0'),'동작 재생에 따른 3D 변화');
    click('#asNew');await until(()=>!q('#assembly').inert&&!rows().length,'새 배치',5);change('#asSource',id);click('#asAdd');
    await until(()=>rows().length===1,"실제 설비 형상 연결",12);
    click('#asAdd');await until(()=>rows().length===2,"같은 설비 반복",12);
    await ok([...rows()].every(r=>r.textContent.includes('동작')),'두 유닛의 경로 연결');
    const before=snap();change('#asTime',900,'input');await ok(before!==snap(),'저장된 축 경로 재생');
    change('[data-axis-index="5"]',90);change('[data-axis-index="6"]',.75);
    click('[data-align-unit="top"]');
    const z=+q('[data-axis-index="2"]').value;
    await ok(z>0,'다른 유닛 상단 맞춤');
    click('#asSave');await until(()=>q('#asState').textContent==='저장됨','저장',8);
    await open("#assemblies");await until(()=>rows().length===2,'다시 열기',10);
    await ok(+q('[data-axis-index="2"]').value===z&&+q('[data-axis-index="5"]').value===90&&+q('[data-axis-index="6"]').value===.75,'높이 회전 배율 유지');
    change('#asSource','u3');click('#asAdd');await until(()=>rows().length===3,'서로 다른 유닛',12);
    await ok(q('#asClock').textContent.includes('4.0'),'서로 다른 동작 시간 합성');
    click('#asRemove');click('#asRemove');click('#asSave');await until(()=>q('#asState').textContent==='저장됨','수정 저장',8);
    const [doc]=await(await fetch('/api/assemblies')).json();
    await ok(doc.items.length===1&&doc.items[0].unit===id,'원본 연결 유지');
  }catch(e){await R("state",q("#asState")?.innerText);await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();
