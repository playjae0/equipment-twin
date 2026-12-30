// Fixed conveyor modules share a centreline in layout mm. Tray distances wrap each lap.
function trayFlow(T,scene,dirty){
  const nodes=[[-7000,-3000],[7000,-3000],[7000,3000],[-7000,3000]];
  const length=40000, count=24, gap=650;
  const $=k=>document.getElementById(k);
  let trays=[],dist=[],last=0,running=true,speed=1,wait=0,done=0,gate=true;
  function reset(){
    dist=Array.from({length:count},(_,i)=>-i*length/count);
    wait=0;done=0;last=0;
  }
  reset();
  function point(d){
    let t=(d%length+length)%length;
    for(let i=0;i<4;i++){
      const [x,y]=nodes[i],[a,b]=nodes[(i+1)%4],len=Math.hypot(a-x,b-y);
      if(t<=len)return [x+t*(a-x)/len,y+t*(b-y)/len,Math.atan2(b-y,a-x)];
      t-=len;
    }
  }
  function build(){
    trays=[];
    const batch=new Map();
    function fixed(x,y,z,w,d,h,color,angle=0,roller=false){
      const key=[w,d,h,color,roller].join();
      if(!batch.has(key))batch.set(key,{geo:roller?new T.CylinderGeometry(36,36,d,12):new T.BoxGeometry(w,d,h),color,poses:[]});
      batch.get(key).poses.push(new T.Matrix4().makeRotationZ(angle).setPosition(x,y,z));
    }
    for(let i=0;i<4;i++){
      const [x,y]=nodes[i], [a,b]=nodes[(i+1)%4],len=Math.hypot(a-x,b-y),r=Math.atan2(b-y,a-x);
      const add=(u,v,z,w,d,h,c,roll)=>fixed(x+u*Math.cos(r)-v*Math.sin(r),y+u*Math.sin(r)+v*Math.cos(r),z,w,d,h,c,r,roll);
      add(0,0,660,700,700,100,0x477181);
      for(const s of [-1,1]){
        add(len/2,s*320,620,len-700,65,150,0x284661);
        add(len/2,s*320,720,len-700,30,50,0xe6a843);
        for(let j=500;j<len;j+=1000)add(j,s*300,300,80,80,600,0x486377);
      }
      for(let j=400;j<len-350;j+=100)add(j,0,674,72,570,72,0xb3c4ce,true);
    }
    for(const y of [-3450,-2550])fixed(0,y,700,140,140,1400,0x175455);
    fixed(0,-3000,1400,180,1050,160,0x16857e);
    for(const {geo,color,poses} of batch.values()){
      const m=new T.InstancedMesh(geo,new T.MeshStandardMaterial({color}),poses.length);
      m.userData.own=1;poses.forEach((p,i)=>m.setMatrixAt(i,p));scene.add(m);
    }
    for(let i=0;i<count;i++){
      const g=new T.Group();scene.add(g);trays.push(g);
      function box(x,y,z,w,d,h,c){
        const m=new T.Mesh(new T.BoxGeometry(w,d,h),new T.MeshStandardMaterial({color:c}));
        m.position.set(x,y,z);m.userData.own=1;g.add(m);
      }
      box(0,0,25,500,400,50,i===0?0xff922e:0x008478);
      for(let j=-1;j<=1;j++)for(const s of [-1,1])box(j*150,s*90,64,125,150,30,0xe5edf2);
    }
    last=0;render();
  }
  function advance(dt){
    const before=dist.slice();
    for(let i=0;i<count;i++){
      const x=before[i],limit=i?before[i-1]:before[count-1]+length;
      let next=Math.min(limit-gap,x+900*dt);
      const stop=7000+Math.ceil((x-7000)/length)*length;
      if(gate&&x===stop&&wait>0){wait=Math.max(0,wait-dt);next=x;}
      else if(gate&&x<stop&&next>=stop){next=stop;wait=2.5;}
      if(x===stop&&next>x||x<stop&&next>stop)done++;
      dist[i]=next;
    }
  }
  function render(){
    trays.forEach((g,i)=>{
      const [x,y,r]=point(dist[i]);g.position.set(x,y,710);g.rotation.z=r;
    });
    if($("flowCount"))$("flowCount").textContent=done+"회 통과 · "+(gate&&wait>0?"검사 중":"이송 중");
    dirty();
  }
  function tick(now){
    if(!running||!$("flowCount")){last=0;return;}
    let dt=last?Math.min(.25,(now-last)/1000)*speed:0;last=now;
    while(dt>0){const step=Math.min(.04,dt);advance(step);dt-=step;}
    render();
  }
  document.addEventListener("click",e=>{
    const k=e.target.dataset.flow;if(!k)return;
    if(k==="play")running=!running;
    if(k==="reset"){reset();running=false;}
    if(k==="gate"){gate=!gate;wait=0;}
    $("flowPlay").textContent=running?"일시 정지":"재생";
    $("flowGate").textContent=gate?"검사 켜짐":"검사 꺼짐";
    last=0;render();
  });
  document.addEventListener("change",e=>{if(e.target.id==="flowSpeed")speed=+e.target.value;});
  const ui=()=>`<div class="hd">파우치 셀 순환 이송</div><div class="p"><b id="flowCount">${done}회 통과</b>
    <p>롤러 컨베이어 40 m · 트레이 24개<br>트레이당 셀 6개 · 0.9 m/s</p>
    <button class="btn main" id="flowPlay" data-flow="play">${running?"일시 정지":"재생"}</button>
    <button class="btn" data-flow="reset">초기화</button>
    <select id="flowSpeed" aria-label="물류 재생 속도">${[1,2,5,10].map(v=>'<option value="'+v+'" '+(speed===v?"selected":"")+'>'+v+'배</option>').join("")}</select>
    <p><button class="btn" id="flowGate" data-flow="gate">${gate?"검사 켜짐":"검사 꺼짐"}</button></p>
    <p class="m">청록색 게이트에서 2.5초 대기합니다. 뒤 트레이는 중심 간격 650 mm를 유지합니다. 주황색은 첫 트레이입니다.</p></div>`;
  return {ui,build,tick};
}