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

    const id=await(await fetch('/t/unit')).text();
    await open('#'+id+'/5');
    await until(()=>W.__t.S.u?.shape&&W.__t.S.parts.length>=2,'설비');
    const [a,b]=W.__t.S.parts;
    async function save(name){
      q('#partName').value=name;
      q('#partDir').value='이송/축';
      click('#partSave');
      await until(()=>!q('#dlg').open,'저장',10);
    }
    W.__t.tap(a.id);await nap(300);click('[data-part="store"]');await save('단독');
    W.__t.tap(b.id,true);await nap(300);click('[data-part="store"]');await save('묶음');
    click(byText("부품 참고"));
    await until(()=>q('#findPart'),'참고 검색',6);
    await ok(q('#foundParts button').textContent.includes('같은 이름'),'선택한 부품과 같은 이름 우선');
    q('#findPart').value='단독';q('#findPart').dispatchEvent(new W.Event('input'));
    click('#foundParts button');await until(()=>q('#appendSummary'),'요약',6);
    click('#readExcerpt');await until(()=>q('#excerpt')?.textContent.includes('def '),'코드 발췌',6);
    click('#appendSummary');
    await ok(q('#text').value.includes('단독')&&!q('#text').value.includes('def '),'요약만 입력');
    await open('#'+id+'/2');click('#refSetup');
    await until(()=>q('#saveRefs'),'참고 설정',8);
    q('#opt_knowledge').value='off';q('#opt_parts').value='manual';q('#opt_parts').onchange();
    click('#list_parts input[type="checkbox"]');click('#saveRefs');
    await until(()=>!q('#dlg').open,'저장',8);
    await open('#'+id+'/1');
    await ok(q('#refSetup').textContent.includes('지식 끄기 / 부품 지정 1'),'설비별 참고 저장');
    await open('#parts');
    await until(()=>q('#partView')?.dataset.loaded,'보관 형상',15);
    await ok(D.querySelectorAll('[data-asset]').length===2,'새로 열면 두 항목');
    click(byText('단독','[data-asset]'));click('[data-part="reuse"]');
    await until(()=>q('#tryReuse'),'배치',8);
    click('#tryReuse');
    await until(()=>!q('#keepReuse').disabled,'배치 미리보기',45);
    const x=q('[data-offset="X"]');x.value='50';x.dispatchEvent(new W.Event('input',{bubbles:true}));
    await ok(q('#keepReuse').disabled,'좌표 변경 후 이전 미리보기 저장 차단');
    click('#tryReuse');await until(()=>!q('#keepReuse').disabled,'좌표 변경 미리보기',45);
    click('#keepReuse');await until(()=>W.__t.S.u?.shape&&W.__t.S.u.id!==id,'새 설비 열기',20);
    await ok(W.__t.S.parts.length===1,'선택한 부품만 독립 재현');
    await open('#parts');await until(()=>q('#partView')?.dataset.loaded,'다시 보관함',15);
    click('[data-part="edit"]');await save('변경');
    await until(()=>q('#lib').textContent.includes('변경'),'이름 수정',8);
    click('[data-part="examples"]');await nap(400);
    await ok(!q('[data-asset]'),'예시 분리');
    await open('#knowledge');click('[data-shelf="new"]');
    await until(()=>q('#sSource option[value^="p-"]'),'보관 부품 연결',8);
    await ok(D.querySelectorAll('#sSource option[value^="p-"]').length===2,'지식 연결 후보');
  }catch(e){await R("FAIL",String(e.stack||e))}
  await R("DONE","");
})();
