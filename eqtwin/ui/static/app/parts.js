// 실제 보관한 부품은 선택한 항목의 GLB만 읽는다.
function createParts({$,S,esc,U,dlg,ask,toast,ui,picked,P,shelf,openUnit}) {
  const T=THREE, api="/api/parts";
  let rows=[], selected="", filter="", preview, serial=0, error="";
  const source=id=>U.find(x=>x.id===id);
  const current=()=>rows.find(x=>x.id===selected);
  const visible=()=>S.tab==="parts"&&!S.u&&!S.lay&&!S.examples;
  const path=id=>api+"/"+id;
  const dims=a=>a.size.join(" × ")+" mm";
  const fail=e=>{if($("partError"))$("partError").textContent=e.message;else toast(e.message);};

  async function load() {
    const n=++serial;
    try {
      const list=await LIVE.call("GET",api);
      if(n!==serial)return;
      rows=list;error="";
    } catch(e){error=e.message;}
    if(visible())render();
  }
  function form(item) {
    const unit=S.u, parts=item?[]:picked().map(id=>P(id).def);
    if(!item&&(!unit?.live||!parts.length||S.busy))return toast("만들기가 끝난 뒤 부품을 선택하세요.");
    const rev=unit?.rev;
    const name=item?.name||(parts.length===1?parts[0].name:parts[0].name+" 외 "+(parts.length-1)+"종");
    const dirs=shelf.allDirs("parts",rows.map(x=>x.dir));
    dlg(item?"이름과 폴더 변경":parts.length>1?"유닛 보관":"부품 보관",`<div class="sEdit">
      <label>이름<input id="partName" maxlength="80" value="${esc(name)}"></label>
      <label>폴더<input id="partDir" list="partPaths" value="${esc(item?.dir||"")}" placeholder="예: 이송/구동부"></label>
      <datalist id="partPaths">${dirs.map(d=>`<option>${esc(d)}</option>`).join("")}</datalist>
      ${parts.map((p,i)=>`<label>${esc(p.name)}${p.nodes.length>1?`<select data-place="${i}"><option value="all">전체 ${p.nodes.length}개</option>
        ${p.nodes.map((n,j)=>`<option value="${j}">${j+1}번 · 중심 ${p.boxes[j][0].map((v,k)=>Math.round((v+p.boxes[j][1][k])/2)).join(", ")} mm</option>`).join("")}</select>`:""}</label>`).join("")}
      ${item?"":'<p class="m">현재 판의 3D 형상을 보관합니다. 반복 위치는 설비 화면 좌표 기준입니다. 조작 중인 자세와 동작 경로는 포함하지 않습니다.</p>'}
      <div id="partError" class="bad" role="alert"></div><button class="btn main" id="partSave">저장</button></div>`);
    $("partSave").onclick=async()=>{
      const btn=$("partSave");btn.disabled=true;
      const body={name:$("partName").value.trim(),dir:$("partDir").value};
      if(!item) {
        body.unit=unit.id;body.rev=rev;
        body.selection=Object.fromEntries(parts.map((p,i)=>{
          const v=document.querySelector(`[data-place="${i}"]`)?.value||"all";
          return [p.pid,v==="all"?v:Number(v)];
        }));
      }
      try {
        const saved=await LIVE.call(item?"PATCH":"POST",item?path(item.id):api,body);
        rows=[saved,...rows.filter(x=>x.id!==saved.id)];selected=saved.id;
        filter="";
        if(visible()){S.folder=saved.dir;S.q="";render();}
        if(btn.isConnected)$("dlg").close();
        toast(saved.name+" · 부품 보관함에 저장했습니다");
      } catch(e){btn.disabled=false;fail(e);}
    };
    $("partName").select();
  }
  function clear() {
    preview?.();
    preview=null;
  }
  async function show(canvas,id,token) {
    const res=await fetch(token?"/api/part-preview/"+token:path(id)+"/glb");
    if(!res.ok)throw Error("보관 형상을 열 수 없습니다");
    const raw=await res.arrayBuffer();
    if(!canvas.isConnected)return;
    const len=new DataView(raw).getUint32(12,true);
    const gl=JSON.parse(new TextDecoder().decode(new Uint8Array(raw,20,len)));
    const array=i=>{
      const a=gl.accessors[i],v=gl.bufferViews[a.bufferView];
      const Type={5123:Uint16Array,5125:Uint32Array,5126:Float32Array}[a.componentType];
      return new Type(raw,28+len+(v.byteOffset||0)+(a.byteOffset||0),a.count*(a.type==="VEC3"?3:1));
    };
    const scene=new T.Scene(),group=new T.Group();
    const meshes=gl.meshes.map(m=>{
      const p=m.primitives[0],g=new T.BufferGeometry();
      g.setAttribute("position",new T.BufferAttribute(array(p.attributes.POSITION),3));
      g.setAttribute("normal",new T.BufferAttribute(array(p.attributes.NORMAL),3));
      g.setIndex(new T.BufferAttribute(array(p.indices),1));
      const [r,b,c,opacity]=gl.materials[p.material].pbrMetallicRoughness.baseColorFactor;
      return new T.Mesh(g,new T.MeshStandardMaterial({color:new T.Color(r,b,c),opacity,transparent:opacity<1}));
    });
    for(const node of gl.nodes.slice(1)){
      const obj=meshes[node.mesh].clone();
      if(node.matrix)obj.applyMatrix4(new T.Matrix4().fromArray(node.matrix));
      group.add(obj);
    }
    scene.add(group,new T.HemisphereLight(0xffffff,0xb8beca,1.9));
    const sun=new T.DirectionalLight(0xffffff,2);sun.position.set(-2,-3,4);scene.add(sun);
    const box=new T.Box3().setFromObject(group),center=box.getCenter(new T.Vector3());
    const radius=Math.max(.01,box.getSize(new T.Vector3()).length()/2);
    const cam=new T.PerspectiveCamera(35,1.25,radius*.01,radius*30);cam.up.set(0,0,1);
    const renderer=new T.WebGLRenderer({canvas,antialias:true});
    renderer.setSize(600,480,false);renderer.setClearColor(0xe6e9eb);
    let az=-1,el=.56,zoom=1;
    function draw(){
      const d=radius*3.5*zoom;
      cam.position.set(d*Math.cos(el)*Math.cos(az),d*Math.cos(el)*Math.sin(az),d*Math.sin(el)).add(center);
      cam.lookAt(center);renderer.render(scene,cam);
    }
    canvas.onpointerdown=e=>canvas.setPointerCapture(e.pointerId);
    canvas.onpointermove=e=>{
      if(!canvas.hasPointerCapture(e.pointerId))return;
      az-=e.movementX*.012;el=Math.max(-1.54,Math.min(1.54,el+e.movementY*.012));draw();
    };
    canvas.onwheel=e=>{e.preventDefault();zoom=Math.max(.38,Math.min(4,zoom*Math.exp(e.deltaY*.001)));draw();};
    draw();canvas.dataset.loaded=id;
    const dispose=()=>{
      for(const m of meshes){m.geometry.dispose();m.material.dispose();}
      renderer.dispose();renderer.forceContextLoss();
    };
    if(token)return dispose;
    preview=dispose;
  }
  const searchable=r=>[r.name,r.source,r.dir,...r.items.flatMap(p=>[p.name,p.mat])].join(" ").toLowerCase();
  async function inspect(row, unit=null) {
    try {
      const ref=await LIVE.call("GET",path(row.id)+"/reference");
      if(unit && unit!==S.u)return;
      const summary=[row.name+" · "+dims(row), ...row.items.map(p=>{
        const info=ref.items?.find(r=>r.id===p.id);
        return [p.name+" × "+p.nodes.length,p.mat,p.basis,info?.why,
          info?.motion && JSON.stringify(info.motion)].filter(Boolean).join(" · ");
      }),...(ref.dimensions||[]).map(d=>d.label+" "+d.value+" "+d.unit)].join("\n");
      dlg("부품 참고 · "+row.name,`<div class="sEdit">
        <pre style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(summary)}</pre>
        <p class="m">크기는 저장 당시 배치 기준입니다. 치수는 생성 함수에서 쓰는 값이며 다른 부품과 공유할 수 있습니다.</p>
        ${ref.shared?.length?'<p class="guess">공유 함수가 선택하지 않은 다른 부품도 만듭니다.</p>':""}
        ${ref.missing?.length?`<p>생성 함수 없음 · ${esc(ref.missing.join(", "))}</p>`:""}
        ${row.hasCode?'<button class="btn" id="readExcerpt">생성 코드 발췌 보기</button><pre id="excerpt" style="max-height:35vh;overflow:auto" hidden></pre><small>원본 함수에는 반복 배치가 포함될 수 있습니다. 독립 실행용 코드가 아닙니다.</small>':'<p>저장된 생성 코드가 없습니다.</p>'}
        ${unit?'<button class="btn main" id="appendSummary">요약만 대화에 넣기</button><small>코드와 파일은 첨부되지 않습니다. 내용을 확인하고 직접 보내세요.</small>':""}
      </div>`,true);
      const button=$("readExcerpt"), out=$("excerpt");
      if(button)button.onclick=async()=>{
        try{
          button.disabled=true;
          out.textContent=(await LIVE.call("GET",path(row.id)+"/reference?code=true")).code;
          out.hidden=false;button.hidden=true;
        }catch(e){button.disabled=false;fail(e);}
      };
      if(unit)$("appendSummary").onclick=()=>{
        if(S.u!==unit||S.busy)return;
        const input=$("text");
        input.value+=(input.value?" ":"")+"[참고 부품 정보] "+summary.replaceAll("\n"," / ");
        $("dlg").close();input.focus();
      };
    }catch(e){fail(e);}
  }
  async function choose(unit) {
    try {
      const options=await LIVE.call("GET",api);
      if(unit!==S.u)return;
      dlg("참고 부품 선택",'<input id="findPart" type="search" aria-label="참고 부품 검색" placeholder="이름·구성·재질·출처 검색"><div id="foundParts" class="sEdit"></div>');
      const input=$("findPart"), list=$("foundParts");
      const names=new Set(picked().map(id=>P(id)?.def.name).filter(Boolean));
      const similar=r=>r.items.some(p=>names.has(p.name));
      if(options.some(similar)){
        const hint=document.createElement("p");
        hint.className="m";hint.textContent="선택한 부품과 이름이 같은 구성품을 먼저 표시합니다. 크기와 용도를 확인하세요.";
        input.after(hint);
      }
      function find(){
        const words=input.value.toLowerCase().split(/\s+/).filter(Boolean);
        const rank=r=>words.reduce((n,w)=>n+(searchable(r).includes(w)?1:0),0);
        const matches=options.map(r=>[r,rank(r)]).filter(([,n])=>!words.length||n).sort((a,b)=>b[1]-a[1]||Number(similar(b[0]))-Number(similar(a[0])));
        list.replaceChildren();
        if(!matches.length)list.textContent=options.length?"검색어를 줄이거나 지워 보세요.":"먼저 부품을 보관해 주세요.";
        for(const [r] of matches){
          const b=document.createElement("button");b.className="btn";
          b.textContent=[similar(r)?"같은 이름":"",r.dir,r.name,dims(r)].filter(Boolean).join(" · ");
          b.onclick=()=>inspect(r,unit);list.append(b);
        }
      }
      input.oninput=find;find();input.focus();input.select();
    }catch(e){fail(e);}
  }
  async function reuse(row){
    try {
      const info=await LIVE.call("GET",path(row.id)+"/reference");
      if(!visible()||selected!==row.id)return;
      if(info.missing?.length)return toast("일부 생성 함수가 없어 독립적으로 만들 수 없습니다.");
      const units=U.filter(u=>u.live&&u.rev&&!u.busy);
      dlg("부품 배치 · "+row.name,`<div class="sEdit" id="reuseForm">
        <label>배치 대상<select id="reuseTarget"><option value="">새 설비로 만들기</option>
        ${units.map(u=>`<option value="${esc(u.id)}">${esc(u.name)} 사본</option>`).join("")}</select></label>
        <label>저장 이름<input id="reuseName" maxlength="80" value="${esc(row.name)}"></label>
        <div>원래 좌표에서 이동 (mm)</div>
        <div style="display:flex;gap:8px">${["X","Y","Z"].map(axis=>`<label style="min-width:0">${axis}<input style="width:100%" type="number" step="any" value="0" data-offset="${axis}"></label>`).join("")}</div>
        ${info.dimensions.length?"<b>치수 변경</b>":"<small>이름이 붙은 치수가 없어 원래 치수를 사용합니다.</small>"}
        ${info.dimensions.map((d,i)=>`<label>${esc(d.label)} (${esc(d.unit)})<input type="number" step="any" data-value="${i}" value="${d.value}"></label>`).join("")}
        <small>생성 코드 기준입니다. 화면에서 조정한 자세와 배율은 적용하지 않습니다. 간섭과 위치는 직접 확인하세요.</small>
        <button class="btn" id="tryReuse">3D 미리보기</button>
        <div id="reuseStatus" role="status"></div><div id="reuseView"></div>
        <button class="btn main" id="keepReuse" disabled>새 설비 저장 후 열기</button></div>`,true);
      const form=$("reuseForm"),target=$("reuseTarget"),name=$("reuseName"),run=$("tryReuse"),
            status=$("reuseStatus"),view=$("reuseView"),save=$("keepReuse");
      let dispose,token="",revision=0;
      function reset(){
        revision++;dispose?.();dispose=null;view.replaceChildren();token="";save.disabled=true;status.textContent="";
      }
      $("dlg").addEventListener("close",reset,{once:true});
      form.oninput=e=>{if(e.target!==name)reset();};
      target.onchange=()=>{
        reset();
        name.value=target.value?units.find(u=>u.id===target.value).name+" + "+row.name:row.name;
      };
      run.onclick=async()=>{
        reset();
        const rev=revision,values={};
        for(const input of form.querySelectorAll("[data-value]")){
          const d=info.dimensions[Number(input.dataset.value)];
          if(input.valueAsNumber!==d.value)values[d.name]=input.valueAsNumber;
        }
        const shift=Array.from(form.querySelectorAll("[data-offset]"),x=>x.valueAsNumber);
        if(![...shift,...Object.values(values)].every(Number.isFinite)){status.textContent="숫자를 입력해 주세요.";return;}
        run.disabled=true;status.textContent="형상을 다시 만드는 중…";
        try{
          const r=await LIVE.call("POST",path(row.id)+"/preview",{unit:target.value,values,shift});
          if(revision!==rev)return;
          const canvas=document.createElement("canvas");canvas.className="shot";canvas.style.touchAction="none";
          view.append(canvas);
          const release=await show(canvas,row.id,r.token);
          if(revision!==rev){release?.();return;}
          dispose=release;token=r.token;status.textContent="추가 형상 "+r.count+"개 · 드래그로 회전, 휠로 확대";
          save.disabled=false;save.scrollIntoView({block:"nearest"});
        }catch(e){if(revision===rev)status.textContent=e.message;}
        finally{run.disabled=false;}
      };
      save.onclick=async()=>{
        if(!token)return;
        for(const el of form.querySelectorAll("button,input,select"))el.disabled=true;
        try{
          const r=await LIVE.call("POST","/api/part-preview/"+token+"/save",{name:name.value});
          const u=await LIVE.adopt(r.id)||source(r.id);
          if(!form.isConnected||!$("dlg").open)return;
          $("dlg").close();if(u)openUnit(u,5);
        }catch(e){
          for(const el of form.querySelectorAll("button,input,select"))el.disabled=false;
          status.textContent=e.message;
        }
      };
    }catch(e){fail(e);}
  }
  function detail(row) {
    clear();
    const prev=$("prev"), u=source(row.unit);
    prev.innerHTML=`<h2>${esc(row.name)}</h2>
      <canvas class="shot" id="partView" aria-label="부품 3D 미리보기" style="touch-action:none;cursor:grab"></canvas>
      <p class="m">드래그로 회전 · 휠로 확대</p>
      <dl><dt>크기</dt><dd>${dims(row)}</dd><dt>출처</dt><dd>${esc(row.source)} · 형상 ${row.rev}판</dd>
      <dt>폴더</dt><dd>${esc(row.dir||"최상위")}</dd></dl>
      ${row.hasCode?'<button class="btn main" data-part="reuse">그대로 배치 · 치수 변경</button>':""}
      <button class="btn" data-part="reference">생성 정보 보기</button>
      <div class="sActions"><button class="btn" data-part="edit">수정·이동</button>
      <a class="lk" href="${path(row.id)}/glb" download>GLB 저장</a><button class="lk del" data-part="delete">삭제</button></div>
      <h3>구성 · ${row.items.length}종 ${row.count}개</h3>
      ${row.items.map(p=>`<p>${esc(p.name)} × ${p.nodes.length}<br><small class="m">${esc([p.mat,p.basis,p.fn].filter(Boolean).join(" · "))}</small></p>`).join("")}
      ${u?'<button class="lk" data-part="source">원본 설비 현재 판 열기 ↗</button>':'<p class="m">원본 설비 없음 · 보관 형상은 유지됩니다.</p>'}`;
    const canvas=$("partView");
    show(canvas,row.id).catch(e=>{if(canvas.isConnected)canvas.replaceWith(e.message);});
  }
  function render(){
    clear();
    const q=S.q.trim().toLowerCase();
    const list=rows.filter(r=>shelf.within(r.dir,S.folder)&&(!filter||r.kind===filter)&&
      searchable(r).includes(q));
    const row=list.find(x=>x.id===selected)||list[0];
    if(row)selected=row.id;
    $("lib").innerHTML=`<aside id="side">${shelf.folders("parts",rows.map(x=>x.dir),S.folder)}
      <h3>유형</h3>${["","부품","유닛"].map(t=>`<button data-part-kind="${t}" aria-current="${filter===t}">${t||"전체"}</button>`).join("")}
      <button class="lk" data-part="examples">예시 부품 보기</button></aside>
      <section id="list" class="${row?"pv":""}"><div class="bar"><h1>부품 보관함</h1>
      <input id="q" type="search" value="${esc(S.q)}" placeholder="이름·구성·출처 검색" aria-label="부품 검색"><span class="sp">${list.length}건</span></div>
      ${error?`<p class="bad">${esc(error)}</p>`:""}
      ${!list.length?`<div class="sText"><h2>${rows.length?"조건에 맞는 부품이 없습니다":"첫 부품을 보관해 보세요"}</h2>
      <p>설비의 ⑤ 고치기에서 부품을 고르고 ‘보관함에 넣기’를 누르세요. Shift로 여러 부품을 고르면 유닛으로 저장합니다.</p>
      <button class="btn" data-tab="units">설비 보관함 열기</button></div>`:`<table><thead><tr><th>이름</th><th>유형</th><th>크기 (mm)</th><th>출처 설비</th></tr></thead>
      <tbody>${list.map(r=>`<tr class="${row.id===r.id?"on":""}"><td><button class="lk" data-asset="${r.id}">${esc(r.name)}</button></td>
      <td>${r.kind} · ${r.count}개</td><td>${r.size.join(" × ")}</td><td>${esc(r.source)}</td></tr>`).join("")}</tbody></table>`}
      </section>${row?'<aside id="prev" class="sDetails"></aside>':""}`;
    if(row)detail(row);
  }
  document.addEventListener("click",e=>{
    const d=e.target.closest("button")?.dataset;
    if(!d)return;
    if(d.part==="store")return form();
    if(d.part==="examples"){S.examples=!S.examples;S.q=S.dir=S.folder="";ui();return;}
    if(!visible())return;
    if(d.asset){selected=d.asset;render();}
    if("partKind" in d){filter=d.partKind;render();}
    const row=current();
    if(!row)return;
    if(d.part==="reuse")return reuse(row);
    if(d.part==="reference")return inspect(row);
    if(d.part==="edit")form(row);
    if(d.part==="source")openUnit(source(row.unit),5);
    if(d.part==="delete")ask(row.name+" 보관본을 삭제할까요? 원본 설비는 유지됩니다.","삭제",async()=>{
      try{await LIVE.call("DELETE",path(row.id));$("dlg").close();await load();}catch(e){$("dlg").close();fail(e);}
    });
  });
  return {render,load,clear,choose};
}
