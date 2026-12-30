// Illustrative assembly in millimetres. The animation clock excludes actual ageing time.
function agingCell({T,root,dirty,refresh,photos,units,substitute,esc,toast}){
  const names=["전체 조립","에이징 랙","스태커 크레인","롤러 컨베이어","OCV 검사 A","OCV 검사 B","셀 트레이"];
  const $=id=>document.getElementById(id);
  const steel=0x9baebb,navy=0x244364,blue=0x22608a,yellow=0xf5a91c,white=0xdce4e8,dark=0x26333f,green=0x09877b;
  let models,crane,lift,fork,tray,heads,windowParts,station=0,time=0,last=0,play=true,rate=2,solo=0,open=false,divert=2,check=5;
  const swaps={},batch=new Map();
  const stops=()=>[0,4,6,8,13,15,17,station?25:21,(station?25:21)+divert,(station?25:21)+divert+check,(station?25:21)+2*divert+check,(station?29:37)+2*divert+check];
  const phases=["주행·승강","포크 전진","랙 출고","출고대 이동","컨베이어 인계","포크 복귀","검사기 이송","디버팅","OCV 검사","본선 복귀","출구 이송"];
  function group(parent,x=0,y=0,z=0){
    const g=new T.Group();parent.add(g);g.position.set(x,y,z);return g;
  }
  function part(g,x,y,z,w,d,h,color,rot=0,tube=false){
    const key=[g.id,w,d,h,color,tube].join();
    if(!batch.has(key))batch.set(key,{g,w,d,h,color,tube,poses:[]});
    batch.get(key).poses.push(new T.Matrix4().makeRotationY(rot).setPosition(x,y,z));
  }
  function flush(){
    for(const {g,w,d,h,color,tube,poses} of batch.values()){
      const geo=tube?new T.CylinderGeometry(w/2,w/2,d,16):new T.BoxGeometry(w,d,h);
      const glass=color===0x409bab;
      const material=new T.MeshStandardMaterial({color,metalness:.23,roughness:.5,transparent:glass,opacity:glass?.27:1,depthWrite:!glass});
      const m=new T.InstancedMesh(geo,material,poses.length);
      m.userData.own=1;poses.forEach((p,i)=>m.setMatrixAt(i,p));g.add(m);
      if(glass)windowParts.push(m);
    }
    batch.clear();
  }
  function container(g,x,y,z,focus=false){
    const color=focus?yellow:green;
    part(g,x,y,z+42,920,730,84,color);
    for(const s of [-1,1]){
      part(g,x+s*448,y,z+162,24,730,180,color);
      part(g,x,y+s*355,z+135,880,20,130,color);
    }
    part(g,x,y-368,z+119,236,7,75,white);
    for(let j=0;j<8;j++)part(g,x-95+25*j,y-373,z+119,j%2?8:14,4,62,dark);
    for(let i=0;i<12;i++){
      const u=x+(i-5.5)*69;
      part(g,u,y,z+210,54,565,240,focus?0xd7dbe2:0xb6c7cf);
      for(const s of [-1,1])part(g,u,y+s*180,z+351,25,76,42,s<0?0xb67a4f:steel);
    }
  }
  function rack(g){
    for(let i=0;i<=10;i++){
      const x=-10900+i*1200;
      for(const y of [1310,2350]){
        part(g,x,y,2700,82,95,5400,blue);part(g,x,y,65,215,225,130,yellow);
      }
      for(let j=0;j<6;j++)part(g,x,1830,415+j*840,85,1000,85,steel);
    }
    for(let j=0;j<6;j++){
      const z=470+840*j;
      for(const y of [1340,2320])part(g,-4900,y,z-70,12000,80,140,navy);
      for(let i=0;i<10;i++){
        const x=-10300+i*1200;
        for(const s of [-1,1])part(g,x+s*382,1830,z-26,96,1020,52,steel);
        if((i===3&&j===4)||(i+j*3)%7===0)continue;
        container(g,x,1830,z);
      }
    }
    for(let i=0;i<5;i++)for(const s of [-1,1])part(g,-9700+2400*i,2420,2700,5800,36,48,steel,s*1.14);
    part(g,-4900,1830,5420,12100,1190,85,steel);
  }
  function stacker(g){
    for(const y of [-390,390]){
      part(g,-4900,y,84,12700,115,168,dark);
      part(g,-4900,y,177,12700,145,25,steel);
    }
    crane=group(g);lift=group(crane);fork=group(lift);
    part(crane,0,0,322,2350,1040,226,navy);
    for(const s of [-1,1]){
      part(crane,s*821,0,3100,225,485,5600,yellow);
      part(crane,s*680,0,3100,52,230,5520,steel);
      part(crane,s*820,-266,3100,127,33,5400,navy);
      for(let j=0;j<9;j++)part(crane,s*821,-290,550+j*590,138,22,35,dark);
      part(lift,s*606,0,0,145,1050,490,blue);
      part(fork,s*232,0,-47,143,1070,86,steel);
    }
    part(crane,0,0,5960,2000,620,186,navy);
    part(crane,0,0,6140,670,440,183,blue);
    part(lift,0,0,-192,1370,1000,167,dark);
    part(lift,0,0,-119,700,1350,75,yellow);
  }
  function conveyor(g){
    for(const s of [-1,1]){
      part(g,5360,-1830+s*468,856,12020,85,208,navy);
      for(let i=0;i<13;i++){
        const x=-460+i*960;
        part(g,x,-1830+s*467,402,85,90,804,steel);
        part(g,x,-1830+s*467,42,196,186,84,dark);
        if(i%3===1)part(g,x,-1830+s*534,860,225,114,222,blue);
      }
    }
    for(let i=0;i<99;i++){
      const x=-545+i*120;
      if(Math.abs(x)<560){
        for(const s of [-1,1])part(g,x,-1830+s*380,958,84,120,84,steel,0,true);
      }else part(g,x,-1830,958,84,850,84,steel,0,true);
    }
    for(const x of [3600,7700]){
      for(const s of [-1,1]){
        part(g,x+s*320,-2850,959,115,2510,82,green);
        part(g,x+s*438,-3340,462,80,85,924,navy);
      }
    }
  }
  function tester(g,x){
    const y=-4020;
    part(g,x,y,440,2350,1770,850,white);
    part(g,x,y,930,2290,1700,140,navy);
    for(const s of [-1,1]){
      for(const t of [-1,1])part(g,x+s*1110,y+t*816,1625,100,110,1450,steel);
      part(g,x+s*1100,y,1610,38,1520,1220,0x409bab);
      part(g,x+s*540,y-882,470,1020,30,672,steel);
      part(g,x+s*97,y-912,512,34,51,216,dark);
      part(g,x+s*750,y,1430,89,158,895,steel);
    }
    part(g,x,y-864,1600,2110,34,1210,0x409bab);
    part(g,x,y,2300,2390,1820,183,white);
    part(g,x+900,y,2570,120,130,350,dark);
    part(g,x+900,y,2770,134,138,157,green);
    part(g,x+875,y-983,1490,445,150,409,navy);
    part(g,x+875,y-1063,1510,360,30,254,0x70c9d2);
    const h=group(g,x,y);heads.push(h);
    part(h,0,0,0,1170,840,156,blue);
    for(let i=0;i<12;i++)for(const s of [-1,1])
      part(h,(i-5.5)*69,s*180,-158,24,48,160,0xd4a13a);
  }
  function build(){
    models=names.map(()=>group(root));heads=[];windowParts=[];
    rack(models[1]);stacker(models[2]);conveyor(models[3]);
    tester(models[4],3600);tester(models[5],7700);
    tray=group(models[6]);container(tray,0,0,0,true);flush();
    for(let i=1;i<models.length;i++){
      models[i].visible=!solo||solo===i;
      if(swaps[i])substitute(models[i],swaps[i],i);
    }
    windowParts.forEach(m=>m.visible=!open);
    last=0;draw();
  }
  function draw(){
    const t=stops(),i=Math.min(phase(t),10);
    const f=k=>{const u=Math.min(1,Math.max(0,(time-t[k])/(t[k+1]-t[k])));return u*u*(3-2*u);};
    const x=station?7700:3600;
    crane.position.x=-6700*(f(0)-f(3));
    lift.position.z=1000+2830*(f(0)-f(3))+40*(f(2)-f(4));
    fork.position.y=1830*(f(1)-f(2)-f(4)+f(5));
    if(i<2)tray.position.set(-6700,1830,3830);
    else if(i<5)tray.position.set(crane.position.x,fork.position.y,lift.position.z);
    else tray.position.set(x*f(6)+(10800-x)*f(10),-1830-2190*(f(7)-f(9)),1000);
    heads.forEach((h,j)=>{
      const a=Math.min(1,Math.max(0,Math.min(time-t[8],t[9]-time)/Math.min(.65,check/2)));
      h.position.z=1920-(j===station?310*a:0);
    });
    if($("ageTime")){
      $("ageTime").value=time;
      $("ageStatus").textContent=phases[i]+" · "+time.toFixed(1)+" / "+t.at(-1)+"초";
    }
    dirty();
  }
  function phase(t){return t.filter(v=>v<=time).length-1;}
  function tick(now){
    if(play&&last){time+=Math.min(.25,(now-last)/1000)*rate;
      if(time>=stops().at(-1)){time=0;station=1-station;refresh(false);return;}
      draw();
    }
    last=now;
  }
  const btn=(id,n,on=false)=>'<button class="btn '+(on?"main":"")+'" data-age="'+id+'">'+n+'</button>';
  const left=()=>`<div class="hd">유닛별 보기</div><div class="p">
    ${names.map((n,i)=>'<p>'+btn("view"+i,n,solo===i)+(swaps[i]?" · 대체":"")+'</p>').join("")}
    ${btn("cover",open?"외장 표시":"검사기 내부 보기")}
    <p class="m">랙 10열 × 6단 · 출고 트레이 1개<br>파우치 셀 12개 · OCV 2대</p>
    <p class="m">설명으로 만든 가상 설비입니다. 실제 사진에서 추정한 치수가 아닙니다.</p></div>`;
  async function preview(id,surface){
    const u=units.find(v=>v.live&&v.rev&&v.id===id);
    if(!u)return;
    const seq=++token;
    play=false;station=0;time=24;
    try{
      await LIVE.shape(u);
      if(seq!==token||!u.shape||!$("ageTime"))return;
      const s=swaps[4]={u,offset:[0,0,0,0,1]};
      refresh(false);
      const f=s.faces.find(v=>v.id===surface);
      if(f){s.offset=f.offset;s.anchor=f.id;refresh(true);}
      else toast("인계면을 선택하세요.");
    }catch(e){toast(e.message);}
  }
  function ui(){
    const s=swaps[solo];
    return `<div class="hd">랙 출고 → OCV ${station?"B":"A"}</div>
      <div class="p"><b id="ageStatus"></b><input type="range" min="0" max="${stops().at(-1)}" step=".01" id="ageTime" style="width:100%">
      ${btn("play",play?"일시 정지":"재생",true)} ${btn("reset","처음")} ${btn("station","A/B 전환")}
      <p>배속 <select id="ageRate">${[.5,1,2,5].map(n=>'<option '+(n===rate?"selected":"")+'>'+n+'</option>').join("")}</select></p>
      <p><label>디버팅 편도 <input type="number" min="1" max="60" id="ageDivert" value="${divert}" style="width:60px"> 초</label></p>
      <p><label>검사 <input type="number" min="1" max="600" id="ageCheck" value="${check}" style="width:60px"> 초</label></p>
      <p class="m">예시 시간입니다. 에이징 체류 시간은 제외하며 한 사이클마다 같은 칸을 다시 채웁니다.</p></div>
      ${[4,5].map(i=>{
        const s=swaps[i],f=s?.faces.find(v=>v.id===s.anchor);
        return f?`<div class="p"><b>${names[i]} · 인계면 정렬</b><p>${esc(f.name)} 윗면 중심 오차 <b id="mate${i}">${f.error.toFixed(2)} mm</b><br>배율 ${s.offset[4].toFixed(4)} · 목표 높이 1,000 mm</p><small>바닥과 기준점만 맞춘 값입니다. 간섭 검사는 별도입니다.</small></div>`:"";
      }).join("")}
      <div class="hd">사진 복원 시험 · ${names[solo]}</div>
      <div class="p">${btn("shoot","세 방향 촬영",true)}
      <div id="ageImages"></div>
      <p class="m">현재 자세의 렌더 이미지 세 장만 새 설비의 ① 자료에 등록할 수 있습니다. 3D 생성은 자동 실행되지 않습니다.</p></div>
      ${solo&&solo!==6?`<div class="hd">복원 유닛 맞추기</div><div class="p">
        <select id="ageUnit" style="max-width:100%"><option value="">예시 원본</option>${units.filter(u=>u.live&&u.rev).map(u=>'<option value="'+esc(u.id)+'" '+(u===s?.u?"selected":"")+'>'+esc(u.name)+'</option>').join("")}</select>
        ${s?.faces.length?`<p>트레이 받침 윗면</p><select id="ageFace" style="max-width:100%">${s.faces.map(f=>'<option value="'+esc(f.id)+'" '+(s.anchor===f.id||!s.anchor&&/위치결정 지그/.test(f.name)?"selected":"")+'>'+esc(f.name)+'</option>').join("")}</select><p>${btn("mate","바닥·인계면 맞추기")}</p>`:""}
        ${s?'<p>'+["X","Y","Z","회전°","배율"].map((n,i)=>'<label style="display:block">'+n+' <input type="number" step="any" data-offset="'+i+'" style="width:95px" value="'+s.offset[i]+'"></label>').join("")+'</p>'+btn("align","조립에서 확인"):""}
        <p class="m">바닥과 외곽 중심을 맞춘 뒤 mm 단위로 조정합니다. 대체 모델은 정적이며 이 화면에서만 유지됩니다.</p></div>`:""}`;
  }
  let shots=[],token=0;
  document.addEventListener("click",async e=>{
    const k=e.target.dataset.age;if(!k)return;
    if(k==="shoot"){
      play=false;last=0;
      $("info").querySelector('[data-age="play"]').textContent="재생";
      try{
        shots=photos(models.filter(g=>g.visible));
        $("ageImages").innerHTML=shots.map((src,i)=>'<a download="aging-'+solo+'-'+(i+1)+'.png" href="'+src+'"><img style="width:32%" alt="시점 '+(i+1)+'" src="'+src+'"></a>').join("")+btn("send","사진 3장으로 새 설비 열기");
      }catch(err){toast(err.message);}
      return;
    }
    if(k==="send"){
      e.target.disabled=true;
      try{await photos(null,shots,names[solo]);}catch(err){toast(err.message);}
      finally{e.target.disabled=false;}
      return;
    }
    if(k==="mate"){
      const s=swaps[solo],f=s.faces.find(v=>v.id===$("ageFace").value);
      if(!f)return;
      s.anchor=f.id;s.offset=f.offset;station=solo-4;time=stops()[8];solo=0;play=false;
      return refresh(true);
    }
    if(k==="align"){
      const v=[...document.querySelectorAll("[data-offset]")].map(t=>t.valueAsNumber);
      if(!v.every(Number.isFinite)||v[4]<=0||v[4]>100)return toast("위치와 배율을 확인하세요.");
      swaps[solo].offset=v;solo=0;play=false;
    }
    if(k.startsWith("view")){solo=+k.slice(4);play=false;}
    if(k==="play")play=!play;
    if(k==="reset"){time=0;play=false;}
    if(k==="cover")open=!open;
    if(k==="station"){station=1-station;time=0;}
    refresh(k.startsWith("view")||k==="align");
  });
  document.addEventListener("input",e=>{
    if(e.target.id==="ageTime"){
      play=false;time=+e.target.value;
      $("info").querySelector('[data-age="play"]').textContent="재생";draw();
    }
  });
  document.addEventListener("change",async e=>{
    const el=e.target;
    if(el.id==="ageRate")rate=+el.value;
    if(el.id==="ageDivert"||el.id==="ageCheck"){
      if(!el.checkValidity()||!Number.isFinite(el.valueAsNumber))return refresh(false);
      if(el.id==="ageDivert")divert=+el.value;else check=+el.value;
      time=0;refresh(false);
    }
    if(el.id==="ageUnit"){
      const i=solo,u=units.find(x=>x.id===el.value),seq=++token;
      if(!u)delete swaps[i];
      else try{
        await LIVE.shape(u);
        if(seq!==token||i!==solo||!el.isConnected)return;
        if(!u.shape)throw Error("3D를 불러오지 못했습니다.");
        swaps[i]={u,offset:[0,0,0,0,1]};
      }catch(err){toast(err.message);}
      refresh(true);
    }
  });
  function bounds(){
    if(!solo||!models)return null;
    return new T.Box3().setFromObject(models[solo]);
  }
  function pins(){
    if(solo)return "";
    return [[-5800,1900,5700,1],[crane.position.x,0,6400,2],[9800,-1830,1000,3],[3600,-4020,2900,4],[7700,-4020,2900,5]]
      .map(([x,y,z,i])=>'<span class="pin" style="pointer-events:none" data-floor="'+[x,y,z]+'">'+names[i]+'</span>').join("");
  }
  return {build,tick,left,ui,draw,bounds,pins,preview};
}
