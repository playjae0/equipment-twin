// All floor coordinates are metres. Shared endpoints connect conveyor modules.
function linePreset(){
  const nodes=[[-26,3],[-19,3],[-13,3],[-13,11],[-3,11],[9,11],[9,3],
    [-13,-4],[-3,-4],[9,-4],[16,3],[24,3],[24,-8]];
  return {nodes,edges:[[0,1],[1,2],[2,3],[3,4],[4,5],[5,6],[2,7],[7,8],[8,9],[9,6],[6,10],[10,11],[11,12]],
    road:[[24,-8],[24,-14],[-23,-14],[-23,-8]],feed:3,check:7,velocity:1.2,agvs:3,drive:2.5,policy:"auto",link:""};
}
function lineNetwork(cfg){
  const {nodes,edges,road}=cfg,dist=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
  const out=nodes.map(()=>[]);
  edges.forEach(([a,b])=>out[a].push(b));
  function path(start,goal,forbid){
    const queue=[[start]],seen=new Set([start]);
    for(const p of queue){
      const a=p.at(-1);if(a===goal)return p;
      for(const b of out[a])if(!seen.has(b)&&b!==forbid){seen.add(b);queue.push([...p,b]);}
    }
    return null;
  }
  const segment=(a,b)=>dist(nodes[a],nodes[b]);
  const routes=[4,8].map((n,i)=>{
    const parts=[[0,2],[2,n],[n,6],[6,12]].map(([a,b])=>path(a,b,i?4:8));
    if(parts.includes(null))return null;
    const ids=[0,...parts.flatMap(p=>p.slice(1))];
    return new Set(ids).size===ids.length?ids:null;
  });
  const used=new Set(routes.flatMap(p=>p?p.slice(1).map((b,i)=>p[i]+"/"+b):[]));
  const errors=[];
  if(!routes[0]||!routes[1])errors.push("투입 → 분기 → 검사 A·B → 합류 → 인계 연결을 확인하세요.");
  if(edges.some(([a,b])=>segment(a,b)<1))errors.push("모듈 길이는 1 m 이상이어야 합니다.");
  const loop=road.map((a,i)=>dist(a,road[(i+1)%road.length]));
  if(loop.some(v=>v<2)||dist(road[0],nodes[12])>.01)errors.push("AGV 인계점이나 경유점 간격을 확인하세요.");
  return {routes,used,errors,segment,loop,total:loop.reduce((a,b)=>a+b,0),length:edges.reduce((v,e)=>v+segment(...e),0)};
}
function lineRun(cfg,net,cycle){
  const {nodes,road}=cfg, {routes,segment,loop,total}=net;
  const boxes=[],cars=Array.from({length:cfg.agvs},(_,i)=>({d:i*total/cfg.agvs,load:null,wait:0}));
  let time=0,number=0,delivered=0,feedAt=0,turn=0;
  const serviced=[0,0],gate=[null,null];
  function place(obj,a,b,f){
    obj.x=a[0]+(b[0]-a[0])*f;obj.y=a[1]+(b[1]-a[1])*f;
    obj.r=Math.atan2(b[1]-a[1],b[0]-a[0]);
  }
  function carPosition(c){
    let d=c.d%total,i=0;
    while(i<loop.length-1&&d>=loop[i])d-=loop[i++];
    place(c,road[i],road[(i+1)%loop.length],d/loop[i]);
  }
  cars.forEach(carPosition);
  function step(dt){
    if(net.errors.length)return;
    time+=dt;
    if(time>=feedAt&&boxes.length<150&&!boxes.some(b=>Math.hypot(b.x-nodes[0][0],b.y-nodes[0][1])<1.1)){
      boxes.push({id:++number,x:nodes[0][0],y:nodes[0][1],r:0,k:0,d:0,lane:-1,wait:0});
      feedAt=time+cfg.feed;
    }
    // Older trays get the first opportunity to leave a merge.
    for(const b of boxes){
      if(b.ready)continue;
      if(b.wait>0){
        b.wait=Math.max(0,b.wait-dt);
        if(!b.wait){gate[b.lane]=null;serviced[b.lane]++;}
        continue;
      }
      let route=routes[Math.max(0,b.lane)];
      if(b.lane<0&&route[b.k]===2){
        const load=[0,0];
        for(const t of boxes)if(t.lane>=0&&t.k<routes[t.lane].indexOf(6))load[t.lane]++;
        b.lane=cfg.policy==="A"?0:cfg.policy==="B"?1:load[0]===load[1]?turn++%2:+(load[0]>load[1]);
        route=routes[b.lane];
      }
      const a=route[b.k],z=route[b.k+1],len=segment(a,z),next=Math.min(len,b.d+dt*cfg.velocity);
      const future={};place(future,nodes[a],nodes[z],next/len);
      // Reserve the merge before opposite arrivals can block each other.
      if(z===6&&len-next<1.15&&(len-b.d>=1.15||b.d===0)&&boxes.some(t=>t!==b&&Math.hypot(t.x-nodes[6][0],t.y-nodes[6][1])<1.15))continue;
      if(boxes.some(t=>t!==b&&Math.hypot(t.x-future.x,t.y-future.y)<.92))continue;
      Object.assign(b,future);b.d=next;
      if(next<len)continue;
      b.k++;b.d=0;
      if(z===4||z===8){gate[b.lane]=b;b.wait=cycle||cfg.check;}
      if(z===12)b.ready=true;
    }
    const prev=cars.map(c=>c.d),warehouse=loop[0]+loop[1]+loop[2];
    cars.forEach((c,i)=>{
      if(c.wait>0){c.wait=Math.max(0,c.wait-dt);return;}
      const gap=cars.length===1?total:(prev[(i+1)%cars.length]-c.d+total)%total;
      let next=c.d+Math.min(dt*cfg.drive,Math.max(0,gap-2));
      if(c.d===0&&!c.load){
        const j=boxes.findIndex(b=>b.ready);
        if(j<0)return;
        c.load=boxes.splice(j,1)[0];c.wait=1;return;
      }
      if(c.load&&c.d<warehouse&&next>=warehouse){
        next=warehouse;c.wait=1;c.load=null;delivered++;
      }
      c.d=next>=total?0:next;carPosition(c);
    });
  }
  function advance(seconds){
    while(seconds>1e-8){const dt=Math.min(.05,seconds);step(dt);seconds-=dt;}
  }
  return {boxes,cars,gate,serviced,advance,stats:()=>({time,number,delivered,buffer:boxes.filter(b=>b.lane>=0&&b.k>=routes[b.lane].indexOf(6)).length})};
}

function lineView(T,root,cfg,net,run,selection,rig,tool,start){
  const fixed=new Map(),gray=0x91acbf,navy=0x284661,teal=0x008d86,gold=0xf39b25;
  const floor=new T.Group();floor.scale.setScalar(1000);root.add(floor);
  function mesh(w,d,h,col,roller=false){
    const geo=roller?new T.CylinderGeometry(.052,.052,d,10):new T.BoxGeometry(w,d,h);
    const m=new T.Mesh(geo,new T.MeshStandardMaterial({color:col,roughness:.55}));
    m.userData.own=1;return m;
  }
  function part(x,y,z,w,d,h,col,r=0,roller=false){
    const key=[w,d,h,col,roller].join();
    if(!fixed.has(key))fixed.set(key,{m:mesh(w,d,h,col,roller),poses:[]});
    fixed.get(key).poses.push(new T.Matrix4().makeRotationZ(r).setPosition(x,y,z));
  }
  const {nodes,edges,road}=cfg;
  function segment(a,b,color,track){
    const l=Math.hypot(a[0]-b[0],a[1]-b[1]),r=Math.atan2(b[1]-a[1],b[0]-a[0]);
    const add=(u,v,z,w,d,h,c,roll=false,angle=0)=>part(a[0]+u*Math.cos(r)-v*Math.sin(r),a[1]+u*Math.sin(r)+v*Math.cos(r),z,w,d,h,c,r+angle,roll);
    if(track){
      add(l/2,0,.02,l,1.35,.03,0x40566c);
      for(let k=.35;k<l;k+=1)add(k,0,.045,.55,.09,.02,0x86dae2);
    }else{
      for(const s of [-1,1]){
        add(l/2,s*.415,.685,l,.08,.22,color);
        for(let k=.6;k<l;k+=1.8)add(k,s*.395,.33,.09,.095,.66,navy);
      }
      for(let k=.45;k<l-.4;k+=.14)add(k,0,.71,.1,.77,.1,gray,true);
    }
    for(let k=Math.min(1.5,l*.5);k<l;k+=4)for(const s of [-1,1])
      add(k,s*.12,track?.07:.785,.42,.065,.03,track?gold:navy,false,-s*.65);
  }
  edges.forEach(([a,b])=>segment(nodes[a],nodes[b],net.used.has(a+"/"+b)?navy:0xc04633,false));
  road.forEach((p,i)=>segment(p,road[(i+1)%road.length],gold,true));
  nodes.forEach(([x,y],i)=>part(x,y,.7,.9,.9,.14,i===selection&&tool!=="road"?gold:teal));
  if(tool==="road")road.forEach(([x,y],i)=>part(x,y,1,1.1,1.1,.15,i===selection?gold:teal));
  if(start)part(...start,1.2,.9,.9,.2,gold);
  for(const [i,id] of [4,8].entries()){
    const [x,y]=nodes[id];
    for(const s of [-1,1]){
      part(x,y+.78*s,1,2.6,.16,2,navy);
      part(x,y+.78*s,1.3,2.35,.18,.8,0x51acb9);
    }
    part(x,y,2.1,2.75,1.8,.24,i?0x3c78ac:teal);
    for(let j=0;j<=i;j++)part(x+j*.45-.22*i,y,2.26,.23,1.3,.1,0xffffff);
  }
  for(let i=0;i<5;i++){
    const x=road[3][0]-2.25,y=road[3][1]+i*1.65;
    for(let k=0;k<3;k++){
      part(x,y,k*.9+.15,2.5,1.45,.15,navy);part(x,y,k*.9+.56,2.25,1.26,.66,k===1?gray:0xd29955);
    }
  }
  for(const {m,poses} of fixed.values()){
    const batch=new T.InstancedMesh(m.geometry,m.material,poses.length);
    batch.userData.own=1;poses.forEach((p,i)=>batch.setMatrixAt(i,p));floor.add(batch);
  }
  const cars=run.cars.map(()=>{
    const g=new T.Group();floor.add(g);
    for(const [w,d,h,c,z] of [[1.5,1.08,.48,gold,.39],[1.58,1.13,.14,navy,.21],[1.25,.96,.12,gray,.68],[.12,.9,.09,0x50e3ca,.49]]){
      const m=mesh(w,d,h,c);m.position.set(c===0x50e3ca?.74:0,0,z);g.add(m);
    }
    return g;
  });
  function batch(geo,c,n){
    const m=new T.InstancedMesh(geo,new T.MeshStandardMaterial({color:c}),n);
    m.userData.own=1;m.frustumCulled=false;floor.add(m);return m;
  }
  const trays=batch(new T.BoxGeometry(.72,.56,.1),teal,160);
  const cells=batch(new T.BoxGeometry(.2,.215,.08),0xdce8f2,960);
  const lamps=[4,8].map(i=>{
    const m=mesh(.42,.42,.42,teal);m.position.set(...nodes[i],2.52);floor.add(m);return m;
  });
  const mat=new T.Matrix4();
  return ()=>{
    let n=0;
    function tray(b){
      const {x,y,r}=b;
      mat.makeRotationZ(r).setPosition(x,y,.82);trays.setMatrixAt(n,mat);
      for(let j=0;j<6;j++){
        const dx=(j%3-1)*.225,dy=j<3?-.13:.13;
        mat.setPosition(x+dx*Math.cos(r)-dy*Math.sin(r),y+dx*Math.sin(r)+dy*Math.cos(r),.91);
        cells.setMatrixAt(n*6+j,mat);
      }
      n++;
    }
    run.boxes.forEach(tray);
    run.cars.forEach((c,i)=>{
      cars[i].position.set(c.x,c.y,0);cars[i].rotation.z=c.r;if(c.load)tray(c);
    });
    trays.count=n;cells.count=n*6;trays.instanceMatrix.needsUpdate=cells.instanceMatrix.needsUpdate=true;
    lamps.forEach((m,i)=>{m.material.color.setHex(run.gate[i]?gold:teal);});
    if(rig)rig(run.gate);
  };
}

const lineFields={
  feed:["투입 간격",.5,120,"초"],check:["검사 시간",.5,300,"초"],velocity:["컨베이어",.1,3,"m/s"],
  agvs:["AGV",1,8,"대"],drive:["AGV 속도",.2,4,"m/s"]
};
function lineCommand(input,cfg){
  const changes={},parts=input.trim().split(/[,，\n]|그리고|하고\s+/);
  for(let part of parts){
    part=part.trim().replace(/\s+/g,"").replace(/(으로|로)?(바꿔줘|변경해줘|설정해줘|해줘|변경|설정|바꿔|줘)?[.!]?$/,"");
    const policy=part.match(/^(?:검사기?|분기)(?:는|를)?(A|B|자동|균등)(?:만|우선)?$/i);
    if(policy){changes.policy=/^[ab]$/i.test(policy[1])?policy[1].toUpperCase():"auto";continue;}
    const m=part.match(/^(투입간격|투입주기|투입|검사시간|검사|컨베이어속도|이송속도|AGV속도|AGV)(?:를|을|는|은)?(\d+(?:\.\d+)?)(초|대|m\/s|미터\/초)?$/i);
    if(!m)throw Error("해석하지 못했습니다. 예시처럼 항목과 숫자를 쉼표로 나눠 주세요.");
    const k=/^투입/.test(m[1])?"feed":/^검사/.test(m[1])?"check":/^agv속도/i.test(m[1])?"drive":/^agv/i.test(m[1])?"agvs":"velocity";
    const [label,min,max,unit]=lineFields[k],v=Number(m[2]);
    if(v<min||v>max||k==="agvs"&&!Number.isInteger(v)||m[3]&&m[3].replace("미터/초","m/s")!==unit)throw Error(label+" 범위는 "+min+"~"+max+unit+"입니다.");
    if(k==="check"&&cfg.link)throw Error("검사 시간을 직접 바꾸려면 ⑦ 동작 연결을 먼저 해제하세요.");
    changes[k]=v;
  }
  return changes;
}
function factoryLine({T,root,refresh,rebuild,units,loadRig,esc,toast}){
  const $=id=>document.getElementById(id),key="eqtwin.factory.v1";
  let cfg=linePreset(),playing=true,rate=5,selected=-1,tool="",start=null,previous=[],program=null,linkState="",stamp=0;
  try{
    const v=JSON.parse(localStorage.getItem(key));
    const pair=p=>Array.isArray(p)&&p.length===2&&p.every(x=>Number.isFinite(x)&&Math.abs(x)<=30);
    if(v&&Array.isArray(v.nodes)&&v.nodes.length>=13&&v.nodes.length<=200&&v.nodes.every(pair)
      &&Array.isArray(v.edges)&&v.edges.length<=200&&v.edges.every(e=>e.length===2&&e.every(i=>Number.isInteger(i)&&v.nodes[i]))
      &&v.road.length>=4&&v.road.length<=40&&v.road.every(pair)&&["auto","A","B"].includes(v.policy)
      &&typeof v.link==="string"&&Number.isInteger(v.agvs)&&Object.entries(lineFields).every(([k,[,a,b]])=>Number.isFinite(v[k])&&v[k]>=a&&v[k]<=b))cfg=v;
  }catch{}
  let net,run,render,last=0,notice="",pending=null;
  const roles=["투입","판독","분기","상부 전환","검사 A","A 출구","합류","하부 전환","검사 B","B 출구","버퍼","출하 전환","AGV 인계"];
  const label=i=>roles[i]||"연결점 "+i;
  const cycle=()=>program?.points.slice(1).reduce((t,p)=>t+p.seconds,0)||0;
  function restart(warm=false){
    net=lineNetwork(cfg);run=lineRun(cfg,net,cycle());last=0;
    if(warm&&!net.errors.length)run.advance(90);
  }
  restart(true);
  async function link(id){
    const token=++stamp;
    program=null;cfg={...cfg,link:id};
    if(!id){linkState="";restart();rebuild();return;}
    playing=false;linkState="동작 불러오는 중";restart();rebuild();
    try{
      const u=units.find(x=>x.id===id&&x.live&&x.rev);
      if(!u)throw Error("설비를 찾지 못했습니다.");
      const result=await LIVE.call("GET",LIVE.unitUrl(u,"/motion"));
      if(!result.program?.points?.[1]||result.rev!==u.rev)throw Error("현재 판의 ⑦ 동작에서 두 자세 이상 저장하세요.");
      await LIVE.shape(u);
      if(token!==stamp)return;
      if(!u.shape||u.rev!==result.rev)throw Error("설비 판을 다시 확인하세요.");
      program=result.program;linkState="검사 A·B에서 "+cycle().toFixed(1)+"초 동작";
    }catch(e){
      if(token!==stamp)return;
      cfg.link="";linkState=e.message;
    }
    restart(true);rebuild();
  }
  function build(){
    const u=units.find(x=>x.id===cfg.link);
    const rig=program&&u?loadRig(u,program,cfg.nodes):null;
    render=lineView(T,root,cfg,net,run,selected,rig,tool,start);render();last=0;
    if(cfg.link&&!program&&!linkState){linkState="동작 불러오는 중";queueMicrotask(()=>link(cfg.link));}
  }
  function commit(next,msg){
    if(next.nodes.length>200||next.edges.length>200||next.road.length>40)return toast("모듈 또는 경유점 한도입니다.");
    previous.push(cfg);if(previous.length>25)previous.shift();
    const changed=next.link!==cfg.link;
    cfg=next;pending=null;start=null;notice=msg;playing=false;
    if(changed)return link(cfg.link);
    restart();rebuild();
  }
  function tap(at){
    if(!at||!tool)return;
    const p=at.map(x=>Math.round(x/250)/4);
    if(Math.abs(p[0])>29||Math.abs(p[1])>16)return toast("공장 안쪽을 선택하세요.");
    const next=structuredClone(cfg),arr=tool==="road"?next.road:next.nodes;
    const near=arr.findIndex(a=>Math.hypot(a[0]-p[0],a[1]-p[1])<=.85);
    if(tool==="move"||tool==="road"){
      if(selected<0){
        if(near<0)return toast("기존 연결점 또는 경유점을 누르세요.");
        selected=near;notice="새 위치를 누르세요.";return rebuild();
      }
      if(near>=0&&near!==selected)return toast("다른 지점과 겹칩니다.");
      arr[selected]=p;
      if(tool==="move"&&selected===12)next.road[0]=p;
      if(tool==="road"&&selected===0)next.nodes[12]=p;
      selected=-1;return commit(next,"연결된 구간을 함께 이동했습니다.");
    }
    if(tool==="remove"){
      let best=.85,index=-1;
      cfg.edges.forEach(([a,b],i)=>{
        const [x,y]=cfg.nodes[a],dx=cfg.nodes[b][0]-x,dy=cfg.nodes[b][1]-y;
        const f=Math.max(0,Math.min(1,((p[0]-x)*dx+(p[1]-y)*dy)/(dx*dx+dy*dy)));
        const d=Math.hypot(p[0]-x-f*dx,p[1]-y-f*dy);
        if(d<best){best=d;index=i;}
      });
      if(index<0)return toast("지울 구간 가운데를 누르세요.");
      next.edges.splice(index,1);return commit(next,"구간을 삭제했습니다. 끝점은 다시 연결할 수 있습니다.");
    }
    if(!start){start=near<0?p:arr[near];selected=near;notice="끝점을 누르세요. 시작 "+start.join(", ")+" m";return rebuild();}
    const end=near<0?p:arr[near];
    if(Math.hypot(end[0]-start[0],end[1]-start[1])<1)return toast("길이 1 m 이상으로 그리세요.");
    const [a,b]=[start,end].map(q=>{
      const i=arr.findIndex(t=>t[0]===q[0]&&t[1]===q[1]);return i<0?arr.push(q)-1:i;
    });
    if(next.edges.some(([s,t])=>s===a&&t===b||s===b&&t===a))return toast("이미 연결된 구간입니다.");
    next.edges.push([a,b]);selected=-1;commit(next,label(a)+" → "+label(b)+" 연결");
  }
  const btn=(k,t)=>'<button class="btn '+(tool===k?"main":"")+'" data-line="'+k+'">'+t+'</button>';
  function left(){
    return `<div class="hd">물류 배치 · ${net.length.toFixed(1)} m</div><div class="p">
      <p>컨베이어 ${cfg.edges.length}구간 · AGV 순환 ${net.total.toFixed(1)} m</p>
      ${btn("draw","구간 그리기")} ${btn("move","끝점 이동")} ${btn("remove","구간 삭제")} ${btn("road","AGV 경유점 이동")}
      <p class="m">평면에서 두 번 클릭해 시작과 끝을 정합니다. 기존 끝점 0.85 m 이내는 자동 연결됩니다. 교차만 한 선은 연결되지 않습니다.</p>
      ${btn("finish","편집 끝")} ${btn("undo","되돌리기")}
      <p role="status" id="lineNotice">${esc(notice)}</p>
      <p class="bad">${esc(net.errors.join(" "))}</p>
      ${net.used.size<cfg.edges.length?"<p>빨간 구간은 현재 운전 경로에 포함되지 않습니다.</p>":""}
      ${btn("store","브라우저에 저장")} ${btn("preset","기본 배치")}
      <p class="m">배치를 바꾸면 운전 시간이 초기화됩니다.</p></div>
      <div class="hd">경로</div><div class="p">투입 → 분기 → 검사 A / B → 합류 → 버퍼 → AGV 인계 → 창고
      <p class="m">노란 화살표가 AGV 주행 방향입니다. 검사기 위의 등은 검사 중 주황색으로 바뀝니다.</p>
      ${cfg.edges.map(([a,b])=>'<p class="m">'+label(a)+' → '+label(b)+' · '+net.segment(a,b).toFixed(1)+' m</p>').join("")}</div>`;
  }
  function ui(){
    return `<div class="hd">파우치 셀 이송</div><div class="p">
      <button id="linePlay" class="btn main" data-line="play">${playing?"일시 정지":"재생"}</button> ${btn("reset","초기화")}
      <select id="lineRate" aria-label="재생 배속">${[1,2,5,10,30].map(v=>'<option value="'+v+'" '+(rate===v?"selected":"")+'>'+v+'배</option>').join("")}</select>
      <div id="lineStats" style="white-space:pre-line;line-height:1.8;margin:10px 0;font-variant-numeric:tabular-nums"></div>
      <p class="m">초기 예시는 90초 운전 후부터 표시합니다. 초기화하면 빈 라인에서 시작합니다.</p></div>
      <div class="hd">운전 조건</div><div class="p">
      ${Object.entries(lineFields).map(([k,[n,a,b,u]])=>'<label style="display:block;margin:5px 0">'+n+' <input style="width:68px" type="number" step="any" id="line_'+k+'" min="'+a+'" max="'+b+'" value="'+(k==="check"&&cycle()?cycle():cfg[k])+'" '+(k==="check"&&cfg.link?"disabled":"")+'> '+u+'</label>').join("")}
      <label>분기 <select id="linePolicy">${["auto","A","B"].map(p=>'<option value="'+p+'" '+(cfg.policy===p?"selected":"")+'>'+(p==="auto"?"대기 적은 쪽":p+"만")+'</option>').join("")}</select></label>
      ${btn("apply","조건 적용")}
      <p>⑦ 검사 설비 동작</p><select style="max-width:100%" id="lineUnit"><option value="">기본 검사 시간</option>${units.filter(u=>u.live&&u.rev).map(u=>'<option value="'+esc(u.id)+'" '+(cfg.link===u.id?"selected":"")+'>'+esc(u.name)+'</option>').join("")}</select>
      <p class="m" id="lineLink">${esc(linkState)} · 저장한 구동축을 재생합니다. 제품 집기는 연동되지 않습니다.</p></div>
      <div class="hd">말로 조건 수정</div><div class="p"><textarea id="lineText" style="width:100%" rows="3" placeholder="투입 4초, 검사 8초, AGV 5대"></textarea>
      <p class="m">지원 예시 · 분기 A, AGV 속도 2m/s, 이송 속도 1m/s</p>${btn("parse","변경 확인")}
      <p id="lineProposal" role="status"></p><button id="lineConfirm" data-line="confirm" class="btn main" hidden>적용 후 재생</button></div>`;
  }

  function tick(now){
    const el=$("lineStats");if(!el)return;
    if(playing&&last){run.advance(Math.min((now-last)/1000,.25)*rate);render();refresh();}
    last=now;
    const s=run.stats(),text=[s.time.toFixed(1)+"초 · 투입 "+s.number+"개","검사 A "+run.serviced[0]+"개 / B "+run.serviced[1]+"개",
      "합류 이후 "+s.buffer+"개 · 운반 중 "+run.cars.filter(c=>c.load).length+"개","창고 도착 "+s.delivered+"개"].join("\n");
    if(el.textContent!==text)el.textContent=text;
  }
  document.addEventListener("input",e=>{
    if(e.target.id==="lineText"){pending=null;$("lineConfirm").hidden=true;$("lineProposal").textContent="";}
  });
  document.addEventListener("change",e=>{
    if(e.target.id==="lineRate")rate=+e.target.value;
    if(e.target.id==="lineUnit")link(e.target.value);
  });
  document.addEventListener("click",e=>{
    const k=e.target.dataset.line;if(!k)return;
    if(k==="play"){
      if(tool)return toast("편집 끝을 누른 후 재생하세요.");
      if(net.errors.length||cfg.link&&!program)return toast("연결 상태를 먼저 확인하세요.");
      playing=!playing;last=0;$("linePlay").textContent=playing?"일시 정지":"재생";return;
    }
    if(k==="parse"){
      pending=null;$("lineConfirm").hidden=true;
      try{
        pending=lineCommand($("lineText").value,cfg);
        $("lineProposal").textContent=Object.entries(pending).map(([a,v])=>a==="policy"?"분기 "+(v==="auto"?"자동":v):lineFields[a][0]+" "+v+lineFields[a][3]).join(" · ");
        $("lineConfirm").hidden=false;
      }catch(error){$("lineProposal").textContent=error.message;}
      return;
    }
    if(k==="confirm"&&pending){
      if(tool)return toast("편집 끝을 먼저 누르세요.");
      if(net.errors.length)return toast("연결을 먼저 확인하세요.");
      commit({...cfg,...pending},"운전 조건을 바꿨습니다.");playing=true;rebuild();return;
    }
    if(k==="apply"){
      const next={...cfg,policy:$("linePolicy").value};
      for(const [field,[label,min,max]] of Object.entries(lineFields)){
        if(field==="check"&&cfg.link)continue;
        const value=+$("line_"+field).value;
        if(value<min||value>max||field==="agvs"&&!Number.isInteger(value))return toast(label+" 범위를 확인하세요.");
        next[field]=value;
      }
      return commit(next,"운전 조건 적용 완료");
    }
    if(k==="store"){
      if(net.errors.length||cfg.link&&!program)return toast("연결을 먼저 확인하세요.");
      try{localStorage.setItem(key,JSON.stringify(cfg));toast("현재 브라우저에 배치와 운전 조건을 저장했습니다.");}
      catch{toast("브라우저 저장 공간을 확인하세요.");}
      return;
    }
    start=null;selected=-1;tool="";playing=false;
    if(k==="reset"){restart();notice="빈 라인에서 시작합니다.";}
    if(k==="undo"){
      if(!previous.length){rebuild();return toast("되돌릴 편집이 없습니다.");}
      const old=previous.pop();const changed=old.link!==cfg.link;cfg=old;
      if(changed)return link(old.link);
      restart();notice="이전 배치로 돌아왔습니다.";
    }
    if(k==="preset")return commit(linePreset(),"기본 배치로 돌아왔습니다.");
    if(["move","remove","draw","road"].includes(k)){
      tool=k;notice=k==="draw"?"시작점을 누르세요.":k==="remove"?"삭제할 구간을 누르세요.":"옮길 지점을 누르세요.";
      return rebuild("2d");
    }
    if(k==="finish"){notice="";return rebuild("3d");}
    rebuild();
  });
  function pins(){
    const pin=([x,y],label,h=1)=>'<span class="pin" style="pointer-events:none" data-floor="'+[x*1000,y*1000,h*1000].join(",")+'">'+label+'</span>';
    if(tool==="road")return cfg.road.map((a,i)=>pin(a,["인계","경유 1","경유 2","창고"][i],.2)).join("");
    const ids=tool?cfg.nodes.map((_,i)=>i):[0,2,4,8,6,10,12];
    return ids.map(i=>pin(cfg.nodes[i],label(i),i===4||i===8?2.7:1)).join("")+pin(cfg.road[3],"창고");
  }
  return {build,tick,ui,left,tap,pins};
}
