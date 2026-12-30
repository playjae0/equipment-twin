// Dimensions and top-centre locations are in mm. Angles are in degrees.
const productTypes = {
  pouch:["파우치 셀",120,80,9,0xb6cdd9],
  cell:["원통형 셀",46,46,80,0x699dc1],
  tray:["트레이",350,250,35,0x218477],
  box:["박스",240,160,100,0xc89157],
  pallet:["팔레트",600,400,80,0xa67f56]
};
function cargoScene({T,S,root,hand,get,matrices,toast,commit,pose,clock,end,preview,canPreview}){
  const $=id=>document.getElementById(id), rad=Math.PI/180;
  let items=[],selected=0,kind="pouch",turn=false,held=-1,states=[],problem="";
  const list=()=>get().products||[];
  const name=i=>productTypes[list()[i].kind][0]+" "+(i+1);
  function reset(){
    for(const g of items){
      g.removeFromParent();
      g.traverse(m=>{if(m.isMesh){m.geometry.dispose();m.material.dispose();}});
    }
    items=[];held=-1;states=[];
  }
  function build(p){
    const g=new T.Group(),[w,d,h]=p.size,c=productTypes[p.kind][4];
    function part(x,y,z,a,b,t,color,cylinder=false){
      const geo=cylinder?new T.CylinderGeometry(a/2,a/2,t,36):new T.BoxGeometry(a,b,t);
      const mesh=new T.Mesh(geo,new T.MeshStandardMaterial({color,metalness:.28,roughness:.46}));
      if(cylinder)mesh.rotation.x=Math.PI/2;
      mesh.position.set(x,y,z);g.add(mesh);
    }
    if(p.kind==="tray"){
      part(0,0,-h*.9,w,d,h*.2,c);
      for(const s of [-1,1]){
        part(s*w*.48,0,-h/2,w*.04,d,h,c);
        part(0,s*d*.48,-h/2,w*.92,d*.04,h,c);
      }
    }else if(p.kind==="cell"){
      part(0,0,-h*.52,w,d,h*.96,c,true);part(0,0,-h*.02,w*.6,d,h*.04,0xeeeeee,true);
    }else{
      part(0,0,-h/2,w,d,h,c);
      if(p.kind==="pouch")for(const s of [-1,1])part(s*w*.22,d*.56,-h/2,w*.16,d*.12,h*.2,s<0?0xc67c45:0xeeeeee);
      part(-w*.33,0,0,w*.08,d*.9,.3,0xffb739);
    }
    g.scale.setScalar(1/S.k);g.userData.product=p;root().add(g);return g;
  }
  function tcp(q){
    const v=hand.forward(q).sub(new T.Vector3(...S.u.shift)).multiplyScalar(S.k);
    const m=matrices(q)[hand.index()].elements;
    return {at:v.toArray(),angle:Math.atan2(m[1],m[0])/rad};
  }
  const distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
  function simulate(t,q){
    const state=list().map(p=>({at:p.at,angle:p.angle}));
    let seconds=0,id=-1,offset=0,error="";
    for(const [i,p] of get().points.entries()){
      if(i)seconds+=p.seconds;
      if(seconds>t+1e-7)break;
      if(p.grip===undefined)continue;
      const tool=tcp(p.values);
      if(p.grip===-1){
        if(id<0){error="놓기 전에 집기가 필요합니다.";break;}
        state[id]={at:tool.at,angle:tool.angle+offset};id=-1;
      }else{
        if(id>=0||!state[p.grip]||distance(state[p.grip].at,tool.at)>1){
          error=(i+1)+"번째 자세의 집기 위치를 확인하세요.";break;
        }
        id=p.grip;offset=state[id].angle-tool.angle;
      }
    }
    if(id>=0){const tool=tcp(q);state[id]={at:tool.at,angle:tool.angle+offset};}
    return {state,id,error};
  }
  function draw(){
    if(hand.index()<0){reset();return;}
    if(items.length!==list().length||items.some((m,i)=>m.userData.product!==list()[i])){
      reset();items=list().map(build);
    }
    const result=simulate(clock(),pose());
    held=result.id;states=result.state;problem=result.error;
    items.forEach((g,i)=>{
      if(g.parent!==root())root().add(g);
      g.position.fromArray(states[i].at).divideScalar(S.k).add(new T.Vector3(...S.u.shift));
      g.rotation.z=states[i].angle*rad;
      g.children[0].material.emissive.setHex(i===held?0x00552a:i===selected?0x163044:0);
    });
    if($("gripState"))$("gripState").textContent=problem||(held<0?"공구 비어 있음":name(held)+" 이송 중");
    if($("wAngle")&&hand.wrist()!==undefined)$("wAngle").textContent=Number(pose()[hand.wrist()].toFixed(1))+"°";
  }
  function invalid(){return hand.index()<0?(list().length?"제품에 연결할 공구점이 필요합니다.":""):simulate(Infinity,pose()).error;}
  function ui(){
    if(hand.index()<0)return "";
    if(selected>=list().length)selected=0;
    const btn=(k,label)=>'<button class="btn" data-cargo="'+k+'">'+label+'</button>';
    const wrist=hand.wrist()===undefined?"":`<details id="turnBox" ${turn?"open":""}><summary>손목 회전 · <span id="wAngle"></span></summary>
      <div class="mpRow">${[0,90,180,-90].map(n=>btn("a"+n,n+"°")).join("")}</div>
      <div class="mpRow">${btn("minus","−15°")}${btn("plus","+15°")}<label><input type="checkbox" id="holdYaw" ${hand.locked()?"checked":""}>수평 이동 중 방향 유지</label></div>
      <p class="m">손목 축 각도입니다. 각도를 누르면 경로 끝에 기록합니다.</p></details>`;
    return wrist+`<div class="p directBox"><b>제품 이송</b> · <span id="gripState" role="status"></span>
      <div class="mpRow">${canPreview()?btn("demo","이송 예시 재생"):""}<select id="cargoType" aria-label="제품 종류">${Object.entries(productTypes).map(([k,p])=>'<option value="'+k+'" '+(kind===k?"selected":"")+'>'+p[0]+'</option>').join("")}</select>${btn("add","공구 아래 배치")}</div>
      <div class="mpRow"><select id="gripper" aria-label="그리퍼 종류"><option value="vac">흡착식</option><option value="jaw" ${get().gripper==="jaw"?"selected":""}>집게식</option></select>
      ${list().length?'<select aria-label="대상 제품" id="cargoId">'+list().map((p,i)=>'<option value="'+i+'" '+(selected===i?"selected":"")+'>'+name(i)+'</option>').join("")+'</select>':""}</div>
      ${list().length?`<div class="mpRow">${btn("snap","중심 맞춤")}${btn("pick",get().gripper==="jaw"?"잡기":"흡착")}${btn("drop",get().gripper==="jaw"?"놓기":"흡착 해제")}</div>
      <p class="m">${list()[selected].size.join(" × ")} mm · ${btn("remove","제품 삭제")}</p>`:""}
      <label><input id="magnet" type="checkbox" ${magnet?"checked":""}> 드래그 끝에서 25 mm 이내 중심 맞춤</label>
      <p class="m">집기 전에는 제품 윗면, 이송 중에는 빈 트레이·팔레트 중앙에 맞춥니다.</p>
      <p class="m">배치 → 집기 → 이동 후 경로 추가 → 놓기. 집기와 놓기는 경로 끝에 기록됩니다.</p></div>`;
  }
  let magnet=true;
  function target(i){
    if(i===held||!states[i])return null;
    const p=list()[i],at=[...states[i].at];
    if(held>=0){
      if(!["tray","pallet"].includes(p.kind))return null;
      const [w,d,h]=list()[held].size;
      const theta=(states[held].angle-states[i].angle)*rad;
      const c=Math.abs(Math.cos(theta)),s=Math.abs(Math.sin(theta)),f=p.kind==="tray"?.92:1;
      if(w*c+d*s>p.size[0]*f||w*s+d*c>p.size[1]*f)return null;
      at[2]+=h-(p.kind==="tray"?p.size[2]*.8:0);
      if(states.some((v,j)=>j!==i&&j!==held&&Math.hypot(v.at[0]-at[0],v.at[1]-at[1])<1&&Math.abs(v.at[2]-at[2])<Math.max(h,list()[j].size[2])))return null;
    }
    return new T.Vector3(...at).divideScalar(S.k).add(new T.Vector3(...S.u.shift));
  }
  function near(q){
    if(!magnet||!states.length)return;
    const origin=hand.forward(q);
    let best=25,hit;
    states.forEach((_,i)=>{
      const dest=target(i);
      if(!dest)return;
      const d=origin.distanceTo(dest)*S.k;
      if(d>best)return;
      const v=hand.solve(q,dest);
      if(v){best=d;hit={q:v,label:name(i)};}
    });
    if(hit&&held<0){
      selected=states.findIndex((_,i)=>name(i)===hit.label);
      if($("cargoId"))$("cargoId").value=selected;
    }
    return hit;
  }
  function action(k){
    const p=get(),ps=p.points,q=[...pose()],tool=tcp(q);
    const append=(v,grip)=>{
      if(!ps.length)ps.push({values:q,seconds:2});
      ps.push({values:v,seconds:grip===undefined?1:.35,grip});
      commit(v);
    };
    if(k==="demo"){
      const start=hand.forward(q);
      for(const length of [180,120,80,40]){
        for(let i=0;i<16;i++){
          const angle=i*Math.PI/8;
          const v=hand.solve(q,start.clone().add(new T.Vector3(Math.cos(angle),Math.sin(angle),0).multiplyScalar(length/S.k)));
          if(!v||v.some((x,j)=>p.axes[j].kind==="rot"&&Math.abs(x-q[j])>85))continue;
          selected=0;
          const points=[{values:q,seconds:1},{values:[...q],seconds:.6,grip:0},
            {values:v,seconds:2.5},{values:[...v],seconds:.5,grip:-1},{values:[...q],seconds:2}];
          return preview([{kind,size:productTypes[kind].slice(1,4),...tool}],points);
        }
      }
      return toast("가동 범위 안에서 출발 위치를 옮겨 주세요.");
    }
    if(k==="add"){
      if(list().length>=100)return toast("제품은 100개까지 배치할 수 있습니다.");
      if(states.some(s=>distance(s.at,tool.at)<1))return toast("같은 위치에 제품이 있습니다.");
      selected=list().length;
      p.products=[...list(),{kind,size:productTypes[kind].slice(1,4),...tool}];
      return commit();
    }
    if(k==="remove"){
      if(ps.some(r=>r.grip===selected))return toast("이 제품의 집기 기록부터 삭제하세요.");
      p.products=list().filter((_,i)=>i!==selected);
      ps.forEach(r=>{if(r.grip>selected)r.grip--;});selected=0;return commit();
    }
    if(clock()+1e-6<end())return toast("마지막 자세를 선택한 뒤 추가하세요.");
    if(k==="snap"){
      const dest=target(selected);
      if(!dest)return toast("제품이 들어갈 수 있는 빈 트레이나 팔레트를 선택하세요.");
      const v=hand.solve(q,dest);
      return v?append(v):toast("제품이 공구 가동 범위 밖에 있습니다.");
    }
    if(k==="pick"||k==="drop"){
      if(k==="pick"&&(held>=0||distance(tool.at,states[selected].at)>1))return toast("공구를 비운 뒤 ‘중심 맞춤’를 눌러 위치를 맞추세요.");
      if(k==="drop"&&held<0)return toast("먼저 제품을 집으세요.");
      if(ps.length&&ps.at(-1).values.some((v,i)=>Math.abs(v-q[i])>.001))return toast("이동한 자세를 먼저 경로에 추가하세요.");
      return append(q,k==="pick"?selected:-1);
    }
    const i=hand.wrist(),a=p.axes[i],v=k==="plus"?q[i]+15:k==="minus"?q[i]-15:Number(k.slice(1));
    if(!Number.isFinite(v)||v<a.min||v>a.max)return toast("손목 범위 "+a.min+"° ~ "+a.max+"°");
    append(q.map((x,j)=>i===j?v:x));
  }
  function bind(){
    if($("turnBox"))$("turnBox").ontoggle=e=>{if(e.target.isConnected){turn=e.target.open;hand.showTurn(turn);}};
  }
  function change(t){
    if(t.id==="magnet"){magnet=t.checked;return true;}
    if(t.id==="cargoId"){selected=+t.value;return true;}
    if(t.id==="cargoType"){kind=t.value;return true;}
    if(t.id==="holdYaw"){hand.lock(t.checked);return true;}
    if(t.id==="gripper"){get().gripper=t.value;commit();return true;}
    return false;
  }
  return {near,ui,draw,action,reset,bind,change,invalid};
}