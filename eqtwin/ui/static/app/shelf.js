// 폴더는 정리 위치, 카테고리는 문장의 의미다. 참고 자료는 열 때만 읽는다.
function createShelf({ $, esc, S, U, B, F, DEF, key, ui, toast, ask, dlg, openUnit, onRows }) {
  let data = { rows: [], folders: {}, categories: [], states: [] };
  let kind = "", category = "", state = "", selected = "", query = "", current = "", reply = "";
  let ticket = 0, available = false;
  const options = (values, value) => values.map(x =>
    `<option ${x === value ? "selected" : ""}>${esc(x)}</option>`).join("");
  const within = (path, parent) => !parent || path === parent || path?.startsWith(parent + "/");
  const allDirs = (kind, items) => {
    const dirs = new Set();
    for (const path of [...(data.folders[kind] || []), ...items]) {
      if (!path) continue;
      const names = path.split("/");
      names.forEach((_, i) => dirs.add(names.slice(0, i + 1).join("/")));
    }
    return [...dirs].sort((a,b) => a.localeCompare(b,"ko"));
  };
  function folders(kind, paths, active) {
    const list = allDirs(kind, paths);
    const btn = p => `<button data-folder="${esc(p)}" title="${esc(p || "전체")}" aria-current="${p === active}">
      <b style="padding-left:${Math.min(50, (p.split("/").length - 1)*12)}px">${p.includes("/") ? "└ " : ""}${esc(p.split("/").pop() || "전체")}</b>
      <span>${paths.filter(d => within(d, p)).length}</span></button>`;
    const empty = active && !paths.some(d => within(d,active)) && !list.some(d => d.startsWith(active+"/"));
    return `<div class="sFolders"><h3>폴더</h3>${["", ...list].map(btn).join("")}
      <button class="lk" data-shelf="mkdir">＋ ${active ? "하위 " : "새 "}폴더</button>
      ${empty ? '<button class="lk del" data-shelf="rmdir">빈 폴더 삭제</button>' : ""}</div>`;
  }
  async function sync(body) {
    if (body && !available) throw Error("서버를 다시 시작한 뒤 저장해 주세요.");
    const n = ++ticket;
    const result = await LIVE.call(body ? "POST" : "GET", "/api/knowledge?full=true", body);
    if (n !== ticket) return;
    available = Array.isArray(result.kinds);
    if (!available) {
      onRows(result.rows);
      return;
    }
    data = result;
    onRows(data.rows.filter(r => r.state === "확인됨"));
  }
  const active = () => S.tab === "knowledge" ? current : S.tab === "units" ? S.dir : S.folder || "";
  function navigate(path) {
    if (S.tab === "knowledge") current = path;
    else if (S.tab === "units") S.dir = path;
    else S.folder = path;
    ui();
  }
  const status = r => `<small class="sBadge" data-state="${esc(r.state)}">${esc(r.state)}</small>`;
  function link(r) {
    if (r.id.startsWith("p-")) return `<a href="/api/parts/${r.id}/glb" download>${esc(r.name)} · 보관 형상 GLB</a>`;
    const unit = U.find(u => u.id === r.id);
    const file = F[r.id];
    const label = esc(r.name);
    if (unit) return `<button class="lk" data-sunit="${r.id}">${label} ↗</button>
      <small class="m">형상 ${r.rev}판${r.rev !== unit.rev ? " · 현재 판이 다름" : ""}</small>`;
    if (file) return `<a href="/api/files/${r.id}/view" target="_blank" rel="noopener">${label} ↗</a>`;
    return `<span class="m">${label} · 원본 없음</span>`;
  }
  function matches(r) {
    return within(r.folder,current) && (!category || category === r.category) && (!state || state === r.state)
      && (!kind || kind === r.kind)
      && [r.t,r.category,r.kind,...r.subjects,r.condition,r.folder,r.src,...r.refs.map(x=>x.name)]
        .join(" ").toLowerCase().replace(/\s/g,"").includes(query.toLowerCase().replace(/\s/g,""));
  }
  function details(r) {
    if (!r) return '<h2>지식 추가</h2><p class="m">한 문장으로 기계 원리나 설비 구성을 남기세요. 폴더와 분류는 나중에 바꿀 수 있습니다.</p>';
    return `<h2>${esc(r.category)}</h2>${status(r)}<p class="sText">${esc(r.t)}</p>
      <dl><dt>대상 종류</dt><dd>${esc(r.kind)}</dd>
      <dt>대상</dt><dd>${esc(r.subjects.join(", ") || "미확인")}</dd>
      <dt>적용 조건</dt><dd>${esc(r.condition || "미확인")}</dd>
      <dt>폴더</dt><dd>${esc(r.folder || "최상위")}</dd><dt>출처</dt><dd>${esc(r.src)}</dd></dl>
      ${r.original && r.original !== r.t ? `<details><summary>${r.src==="모델 제안"?"제안 근거 · 원래 대화":"최초 입력 원문"}</summary><p style="white-space:pre-wrap">${esc(r.original)}</p></details>` : ""}
      <h3>참고 자료</h3>${r.refs.map(x=>`<p>${link(x)}</p>`).join("") || '<p class="m">연결된 항목 없음</p>'}
      <p class="m">${r.state === "확인됨" ? "모델이 참고할 수 있는 문장입니다." : "모델에 전달하지 않습니다."} 연결한 사진과 3D는 자동으로 보내지 않습니다.</p>
      ${r.mine ? `<div class="sActions">${r.state === "검토 대기" ? '<button class="btn main" data-shelf="approve">확인 후 사용</button>' : ""}
      <button class="btn" data-shelf="edit">수정·이동</button><button class="lk del" data-shelf="delete">삭제</button></div>` : '<p class="m">외부 파일에서 읽은 지식입니다. 원본에서 수정하세요.</p>'}`;
  }
  function list() {
    const rows = data.rows.filter(matches).reverse();
    const chosen = rows.find(x => x.id === selected) || rows[0];
    selected = chosen?.id || "";
    $("sRows").innerHTML = rows.map(r => `<button data-choose="${r.id}" aria-current="${r.id === selected}">
      <span>${status(r)} ${esc(r.category)} · ${esc(r.folder || "최상위")}</span><strong>${esc(r.t)}</strong>
      <small class="m">${esc(r.subjects.join(" · ") || r.kind)} · ${esc(r.src)} · 참고 ${r.refs.length}건</small></button>`).join("") ||
      '<p class="m">표시할 지식이 없습니다. 조건을 바꾸거나 새 문장을 등록하세요.</p>';
    $("sCount").textContent = rows.length+"건";
    $("prev").innerHTML = details(chosen);
  }
  function render() {
    if (!available) {
      $("lib").innerHTML = '<section id="list"><h1>지식 저장소</h1><p>서버 연결을 확인하고 있습니다. 이 문구가 계속 보이면 실행 중인 서버를 다시 시작해 주세요.</p></section>';
      return;
    }
    $("lib").innerHTML = `<aside id="side">${folders("knowledge",data.rows.map(x=>x.folder),current)}
      <h3>상태</h3>${["", ...data.states].map(s=>`<button data-filter="${s}" aria-current="${state===s}">${s||"전체"}<span>${data.rows.filter(r=>!s||r.state===s).length}</span></button>`).join("")}</aside>
      <section id="list" class="pv sList"><div class="bar"><h1>지식 저장소</h1><span id="sCount" class="m"></span>
      <button class="btn main" data-shelf="new">＋ 지식 추가</button></div>
      <form id="sTalk"><input id="sAsk" aria-label="지식 대화" autocomplete="off" placeholder="기억해: 볼스크류는 회전을 직선 운동으로 바꾼다"><button class="btn">보내기</button></form>
      <p class="m" role="status">${esc(reply || "기억해: 내용 · 롤러 찾아줘 · 선택한 항목은 수정해: 내용 또는 삭제해")}</p>
      <div class="sTools"><input type="search" id="sSearch" aria-label="지식 검색" placeholder="대상·조건·내용 검색" value="${esc(query)}">
      <select id="sCat" aria-label="분류 필터"><option value="">모든 분류</option>${options(data.categories,category)}</select>
      <select id="sKindFilter" aria-label="대상 종류 필터"><option value="">모든 대상</option>${options(data.kinds,kind)}</select>
      <button class="lk" data-shelf="clear">초기화</button></div><div id="sRows"></div></section>
      <aside id="prev" class="sDetails"></aside>`;
    $("sSearch").oninput = e => {query=e.target.value;list();};
    $("sKindFilter").onchange = e => {kind=e.target.value;list();};
    $("sCat").onchange = e => {category=e.target.value;list();};
    $("sTalk").onsubmit = e => {e.preventDefault();e.stopPropagation();talk($("sAsk").value.trim());};
    list();
  }
  const chosen = () => data.rows.find(r => r.id === selected);
  const error = e => { if ($("sError")) $("sError").textContent=e.message; else toast(e.message); };
  async function save(body) {
    await sync(body);
    if ($("dlg").open) $("dlg").close();
    query=kind=category=state="";
    const row=data.rows.find(x=>x.id===body.id || x.t===body.text?.trim());
    current=row?.folder || "";
    selected=row?.id || "";
    reply=body.op==="delete" ? "선택한 지식을 삭제했습니다." : "저장했습니다. 폴더와 분류는 수정·이동에서 변경할 수 있습니다.";
    ui();
  }
  function edit(r, text) {
    if (r && !r.mine) return toast("외부 파일에서 가져온 항목입니다");
    const refs=[...(r?.refs || [])];
    const units=U.filter(u=>u.live), files=Object.values(F).filter(f=>f.live);
    dlg(r ? "지식 수정" : "지식 추가", `<div class="sEdit">
      <label>지식 문장<textarea id="sText" maxlength="200" rows="4" placeholder="한 가지 원리나 구성을 적어 주세요">${esc(text??r?.t??"")}</textarea></label>
      <label>분류<select id="sType"><option value="">내용으로 추천</option>${options(data.categories,r?.category||category)}</select></label>
      <details id="sMeta" ${r?"open":""}><summary>대상과 적용 조건 (선택)</summary>
        <label>대상 종류<select id="sKind"><option value="">내용으로 추천</option>${options(data.kinds,r?.kind||kind)}</select></label>
        <label>대상 이름<input id="sSubjects" value="${esc(r?.subjects.join(", ")||"")}" placeholder="예: 모터, 커플링 (최대 6개)"></label>
        <label>적용 조건<input id="sCondition" maxlength="100" value="${esc(r?.condition||"")}" placeholder="조건을 모르면 비워 두세요"></label>
      </details>
      <label>상태<select id="sState">${options(data.states,r?.state||(category==="도메인 지식"?"보관만":"확인됨"))}</select></label>
      <span class="m">확인된 문장만 생성에 참고합니다. 카테고리와 별개로 보관만 할 수 있습니다.</span>
      <label>폴더<input id="sPath" list="sDirs" placeholder="예: 구동부/직선 이송" value="${esc(r?.folder??current)}"></label>
      <datalist id="sDirs">${options(allDirs("knowledge",data.rows.map(x=>x.folder)))}</datalist>
      <label>참고 연결 (선택)<select id="sSource"><option value="">사진·도면 또는 설비 선택</option>
      <optgroup label="설비와 부품">${units.map(u=>`<option value="${u.id}">${esc(u.name)}</option>`).join("")}</optgroup>
      <optgroup label="자료함">${files.map(f=>`<option value="${f.id}">${esc(f.n)}</option>`).join("")}</optgroup></select></label>
      <div><select hidden id="sPart" aria-label="관련 부품"></select> <button class="btn" id="sAdd">연결</button></div>
      <div id="sRefs"></div><div id="sError" role="alert" class="bad"></div><button class="btn main" id="sSave">저장</button></div>`);
    const select=$("sSource");
    LIVE.call("GET","/api/parts").then(parts=>{
      if(!select.isConnected || !parts.length)return;
      const group=document.createElement("optgroup");
      group.label="부품 보관함";
      for(const p of parts)group.append(new Option(p.name+" · "+p.kind,p.id));
      select.append(group);
    }).catch(error);
    const show = () => {
      $("sRefs").innerHTML=refs.map((v,i)=>`<div>${esc(v.name)} <button class="lk" data-unlink="${i}">연결 해제</button></div>`).join("");
    };
    show();
    $("sRefs").onclick=e=>{if(e.target.hasAttribute("data-unlink")){refs.splice(+e.target.dataset.unlink,1);show();}};
    $("sType").onchange=()=>{
      if(!r && $("sType").value==="도메인 지식")$("sState").value="보관만";
    };
    $("sSource").onchange=()=>{
      const u=units.find(x=>x.id===$("sSource").value);
      $("sPart").hidden=!u;
      $("sPart").innerHTML='<option value="">설비 전체</option>'+(u?.ids?.length?u.ids.map(id=>`<option value="${esc(DEF(id).pid)}">${esc(DEF(id).name)}</option>`).join(""):"");
    };
    $("sAdd").onclick=()=>{
      const id=$("sSource").value, part=$("sPart").value;
      if(!id||refs.some(x=>x.id===id&&(x.part||"")===part)) return;
      refs.push({id,part,name:$("sSource").selectedOptions[0].text+(part?" · "+$("sPart").selectedOptions[0].text:"")});
      show();
    };
    $("sSave").onclick=()=>save({op:"save",id:r?.id,text:$("sText").value,folder:$("sPath").value,
      kind:$("sKind").value||undefined,condition:$("sCondition").value.trim()||null,
      subjects:$("sSubjects").value.trim()||r ? $("sSubjects").value.split(/[,，]/).map(x=>x.trim()).filter(Boolean) : undefined,
      category:$("sType").value,state:$("sState").value,refs}).catch(error);
    $("sText").focus();
  }
  function talk(t) {
    const m=t.match(/^(기억해(?:줘)?|저장해(?:줘)?|수정해(?:줘)?|바꿔줘)\s*[:： ]\s*(.+)$/);
    if(m) {
      if(/수정|바꿔/.test(m[1])) return chosen()?edit(chosen(),m[2]):toast("수정할 지식을 선택하세요");
      return save({op:"save",text:m[2],folder:current,category,kind:kind||undefined,state:category==="도메인 지식"?"보관만":"확인됨"}).catch(error);
    }
    if(/^(삭제해|지워줘|삭제해줘)$/.test(t)) return action("delete");
    query=t.replace(/^(검색|찾아줘)\s*[:： ]\s*/,"").replace(/\s*(찾아줘|보여줘|검색해줘)$/,"");
    if(/^(전체|모두)$/.test(query)) query="";
    current=kind=category=state="";
    reply=query ? "‘"+query+"’ 검색 결과입니다." : "전체 지식을 표시합니다.";
    render();
  }
  function action(op) {
    const r=chosen();
    if(op==="clear"){current=query=kind=category=state=reply="";render();}
    if(op==="new")edit();
    if(op==="edit"&&r)edit(r);
    if(op==="approve"&&r)save({op:"confirm",id:r.id,text:r.t}).catch(error);
    if(op==="delete"&&r&&!r.mine)return toast("외부 파일에서 가져온 항목입니다");
    if(op==="delete"&&r&&r.mine)ask("선택한 지식을 삭제할까요? "+r.t,"삭제",()=>save({op:"delete",id:r.id}).catch(error));
    if(op==="mkdir"){
      const parent=active();
      dlg("새 폴더",`<div class="sEdit"><label>폴더 경로<input id="sDir" maxlength="160" placeholder="구동부/모터" value="${esc(parent?parent+"/":"")}"></label><div class="bad" id="sError"></div><button class="btn main" id="sCreate">만들기</button></div>`);
      $("sCreate").onclick=async()=>{
        const folder=$("sDir").value.split("/").map(x=>x.trim()).join("/");
        try{await sync({op,kind:S.tab,folder});$("dlg").close();navigate(folder);}catch(e){error(e);}
      };
      $("sDir").focus();
    }
    if(op==="rmdir")sync({op,kind:S.tab,folder:active()}).then(()=>navigate("")).catch(error);
  }
  $("lib").addEventListener("click", e=>{
    const d=e.target.closest("button")?.dataset;
    if(!d)return;
    if("folder" in d)navigate(d.folder);
    else if("filter" in d){state=d.filter;render();}
    else if(d.choose){selected=d.choose;list();}
    else if(d.sunit){const u=U.find(x=>x.id===d.sunit);if(u)openUnit(u,3);}
    else if(d.shelf)action(d.shelf);
  });
  function move(kind,id) {
    if(!available)return toast("서버를 다시 시작해 주세요");
    const item=kind==="files"?F[id]:kind==="parts"?B.find(x=>key(x)===id):U.find(x=>x.id===id);
    const items=kind==="files"?Object.values(F):kind==="parts"?B:U;
    const path=item.dir||"";
    dlg("폴더 이동",`<div class="sEdit"><label>${esc(item.name||item.n)}
      <input id="sDest" list="sPaths" value="${esc(path)}" placeholder="최상위"></label>
      <datalist id="sPaths">${options(allDirs(kind,items.map(x=>x.dir)))}</datalist>
      <div class="m">/ 로 하위 폴더를 구분합니다. 비우면 최상위로 이동합니다.${item.live?"":" 예시는 현재 화면에서만 이동합니다."}</div>
      <div class="bad" id="sError"></div><button class="btn main" id="sMove">이동</button></div>`);
    $("sMove").onclick=async()=>{
      const folder=$("sDest").value.trim().split("/").map(x=>x.trim()).join("/");
      try{
        if(folder)await sync({op:"mkdir",kind,folder});
        if(item.live)await LIVE.later(()=>LIVE.call("PATCH","/api/"+kind+"/"+id,{dir:folder}));
        item.dir=folder;
        $("dlg").close();navigate(folder);
      }catch(e){error(e);}
    };
  }
  return {render,sync,within,folders,allDirs,move};
}
