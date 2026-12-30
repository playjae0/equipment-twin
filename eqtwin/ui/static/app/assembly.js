// 배치의 좌표는 회전·배율 적용 전 각 유닛의 바닥 중심을 기준으로 한다.
function createAssembly({$,T,U,esc,toast,DEF,edOf,cached,fixUp,unitPlayer}){
  const api="/api/assemblies", V=(...a)=>new T.Vector3(...a);
  let stop,canLeave=()=>true;
  function leave(){stop?.();stop=null;}
  function open(){
    if(stop)return;
    const host=$("lib");
    const units=U.filter(u=>u.ids.length&&(u.live?u.rev:/^u[0-9]+$/.test(u.id)));
    host.innerHTML=`<section id="assembly">
      <div class="bar">
        <select id="asOpen" aria-label="저장한 배치"><option value="">저장한 배치 열기</option></select>
        <button class="btn" id="asNew">새 배치</button><button class="btn" id="asExample">예시 열기</button>
        <input id="asName" maxlength="80" aria-label="배치 이름">
        <button class="btn main" id="asSave">배치 저장</button><button class="btn" id="asCopy">다른 이름으로 저장</button>
        <span class="m" id="asState" role="status"></span></div>
      <div class="asScene"><canvas id="asCanvas" aria-label="유닛 배치 3D"></canvas>
        <div class="asTools"><button class="btn" id="asFit">전체 보기</button>
        <button class="btn" id="asPlay">함께 재생</button>
        <input id="asTime" type="range" min="0" max="1000" value="0" aria-label="동작 시점">
        <span id="asClock"></span></div>
        <small>유닛을 끌어 XY 이동 · 빈 곳을 끌어 회전 · 휠로 확대</small>
      </div>
      <aside><h3>유닛 추가</h3><select id="asSource" aria-label="추가할 유닛">${units.map(u=>`<option value="${esc(u.id)}">${u.live?"":"예시 · "}${esc(u.name)}</option>`).join("")}</select>
      <button id="asAdd" class="btn">추가</button><div id="asPanel"></div>
      <p class="m">원본을 연결하여 위치와 배율만 저장합니다. 각 유닛의 동작은 동시에 시작합니다. 원본을 변경하면 다음에 열 때 반영됩니다.</p></aside></section>`;
    const canvas=$("asCanvas"),scene=new T.Scene(),camera=new T.PerspectiveCamera(38,1,1,100000);
    camera.up.set(0,0,1);
    let renderer;
    try{renderer=new T.WebGLRenderer({canvas,antialias:true});}
    catch{host.textContent="유닛 배치는 WebGL이 필요합니다.";return;}
    renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.setClearColor(0xe8eef4);
    const sun=new T.DirectionalLight(0xffffff,2.1);sun.position.set(-2,-3,5);
    const grid=new T.GridHelper(4000,40,0x819ab4,0xcad7e2);grid.rotation.x=Math.PI/2;
    const mark=new T.Box3Helper(new T.Box3(),0x006dcc);mark.visible=false;
    scene.add(grid,mark,sun,new T.HemisphereLight(0xffffff,0xc4cadb,1.9));
    let items=[],idx=-1,saved=[],current=null,seq=0,active=true,playing=false,seconds=0,duration=0,
      yaw=-1,pitch=.55,radius=1800,target=V(),frame=0,dirty=false,busy=false;
    const msg=t=>$("asState").textContent=t;
    function changed(){dirty=true;msg("저장 전");}
    function confirmLeave(){return !dirty||confirm("저장하지 않은 배치를 닫을까요?");}
    canLeave=()=>!busy&&confirmLeave();
    const warn=e=>{if(dirty){e.preventDefault();e.returnValue="";}};
    window.addEventListener("beforeunload",warn);
    function dispose(g){g.traverse(o=>o.material?.dispose());g.removeFromParent();}
    function pause(){playing=false;cancelAnimationFrame(frame);$("asPlay").textContent="함께 재생";}
    const observer=new ResizeObserver(resize);observer.observe(canvas);
    stop=()=>{
      window.removeEventListener("beforeunload",warn);canLeave=()=>true;
      seq++;active=false;pause();observer.disconnect();
      items.forEach(i=>dispose(i.root));
      for(const o of [grid,mark]){o.geometry.dispose();o.material.dispose();}
      renderer.dispose();renderer.forceContextLoss();
    };
    function resize(){
      if(!active)return;
      const w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w||!h)return;
      renderer.setSize(w,h,false);camera.aspect=w/h;draw();
    }
    function draw(){
      camera.position.set(Math.cos(yaw)*Math.cos(pitch),Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch)).multiplyScalar(radius).add(target);
      camera.near=radius/5000;camera.far=radius*200;camera.updateProjectionMatrix();camera.lookAt(target);
      mark.visible=!!items[idx];if(mark.visible)mark.box.setFromObject(items[idx].root);
      renderer.render(scene,camera);
    }
    function fit(){
      const box=new T.Box3();
      for(const i of items)box.expandByObject(i.root);
      if(!box.isEmpty()){
        box.getCenter(target);radius=Math.max(1,box.getSize(V()).length()*1.65/Math.min(1,camera.aspect));
        grid.scale.setScalar(10**Math.round(Math.log10(radius/2000)));
      }
      draw();
    }
    function pose(i){
      const p=i.pose;
      i.root.position.fromArray(p);
      i.root.rotation.set(...p.slice(3,6).map(n=>n*Math.PI/180),"ZYX");
      i.root.scale.setScalar(p[6]);i.root.updateMatrixWorld(true);
    }
    async function create(row){
      const u=units.find(x=>x.id===row.unit);
      if(!u)throw Error("연결한 원본이 없습니다. 원본 설비를 복구해 주세요.");
      await LIVE.shape(u);
      const state=u.live?await LIVE.call("GET",LIVE.unitUrl(u,"/motion")):{program:u.demoMotion};
      if(u.live&&state.rev!==u.rev)throw Error("원본 판이 변경되었습니다. 새로고침하세요.");
      const prog=state.program,canPlay=prog?.axes?.length&&prog.points?.length>1;
      const player=canPlay?unitPlayer(u,prog):null;
      const root=new T.Group(),base=new T.Group(),moving=player?prog.axes.map(()=>new T.Group()):[];
      root.add(base);base.scale.setScalar(u.k||1);for(const m of moving)base.add(m);
      for(const id of u.ids){
        const e=edOf(u,id);if(e.off||u.todo?.includes(id))continue;
        const {g}=cached(id,e.v),obj=new T.Group(),d=DEF(id);
        fixUp(obj,{gb:g.boundingBox},e);
        const opacity=e.op*(d.op??1);
        obj.add(new T.Mesh(g,new T.MeshStandardMaterial({color:e.col??d.color,roughness:.55,transparent:opacity<1,opacity})));
        const k=player?prog.axes.findIndex(a=>a.members.includes(d.pid??id)):-1;
        (moving[k]||base).add(obj);
      }
      const box=new T.Box3().setFromObject(base);
      if(box.isEmpty())throw Error("보이는 부품이 없는 유닛입니다.");
      const center=box.getCenter(V());base.position.set(-center.x,-center.y,-box.min.z);
      const item={root,u,moving,player,pose:[...row.pose],updated:u.live&&row.rev!==u.rev};
      pose(item);return item;
    }
    function seek(t){
      seconds=Math.max(0,Math.min(duration,t));
      for(const i of items)i.player?.apply(i.moving,Math.min(seconds,i.player.total));
      $("asTime").value=duration?seconds/duration*1000:0;
      $("asClock").textContent=duration?seconds.toFixed(1)+" / "+duration.toFixed(1)+"초":"저장된 경로 없음";
      draw();
    }
    function refresh(){
      pause();duration=Math.max(0,...items.map(i=>i.player?.total||0));
      $("asTime").disabled=$("asPlay").disabled=!duration;
      seek(0);panel();fit();
    }
    $("asFit").onclick=fit;
    $("asTime").oninput=e=>{pause();seek(duration*e.target.value/1000);};
    $("asPlay").onclick=()=>{
      if(playing)return pause();
      if(seconds>=duration)seek(0);
      playing=true;$("asPlay").textContent="일시 정지";
      const start=performance.now()-seconds*1000;
      function tick(now){seek((now-start)/1000);if(seconds>=duration)pause();else frame=requestAnimationFrame(tick);}
      frame=requestAnimationFrame(tick);
    };
    const panelEl=$("asPanel");
    function panel(){
      const i=items[idx];
      panelEl.innerHTML=`<h3>배치한 유닛 · ${items.length}</h3>
        ${items.map((v,k)=>`<button class="asRow" data-row-index="${k}" aria-current="${k===idx}">${k+1}. ${esc(v.u.name)} <small>${v.player?"동작":"고정"}${v.updated?" · 원본 변경":""}</small></button>`).join("")}`;
      if(!i)return;
      panelEl.insertAdjacentHTML("beforeend",`<h3>바닥 중심 · mm</h3>
        <div class="asFields">${["X","Y","Z","X°","Y°","Z°","배율"].map((key,k)=>`<label>${key}<input type="number" step="any" data-axis-index="${k}" value="${+i.pose[k].toFixed(5)}"></label>`).join("")}</div>
        ${items.length>1?`<h3>기준 유닛에 맞추기</h3><select id="asBase" aria-label="기준 유닛">${items.map((v,k)=>k===idx?"":`<option value="${k}">${k+1}. ${esc(v.u.name)}</option>`).join("")}</select>
          <p><button class="btn" data-align-unit="center">XY 중심</button> <button class="btn" data-align-unit="top">위에 놓기</button> <button class="btn" data-align-unit="right">오른쪽 붙이기</button></p>`:""}
        <button class="lk" id="asRemove">배치에서 빼기</button>`);
      $("asRemove").onclick=()=>{dispose(i.root);items.splice(idx,1);idx=items.length-1;changed();refresh();};
    }
    panelEl.onchange=e=>{
      const k=e.target.dataset.axisIndex;if(k===undefined)return;
      const n=e.target.valueAsNumber;
      if(!Number.isFinite(n)||Math.abs(n)>1e7||(+k===6&&n<=0)){toast("숫자와 양수 배율을 확인하세요");return panel();}
      pause();items[idx].pose[k]=n;pose(items[idx]);changed();draw();
    };
    panelEl.onclick=e=>{
      const d=e.target.closest("button")?.dataset;if(!d)return;
      if(d.rowIndex!==undefined){idx=+d.rowIndex;panel();draw();}
      if(!d.alignUnit)return;
      pause();seek(0);
      const i=items[idx],other=items[+$("asBase").value];
      const box=new T.Box3().setFromObject(i.root),ref=new T.Box3().setFromObject(other.root);
      const shift=ref.getCenter(V()).sub(box.getCenter(V()));
      shift.z=0;
      if(d.alignUnit==="top")shift.z=ref.max.z-box.min.z;
      if(d.alignUnit==="right"){shift.x=ref.max.x-box.min.x;shift.z=ref.min.z-box.min.z;}
      for(let k=0;k<3;k++)i.pose[k]+=shift.getComponent(k);
      pose(i);changed();panel();fit();
    };
    const ray=new T.Raycaster(),plane=new T.Plane(V(0,0,1),0);
    let drag=null;
    function aim(e){
      const b=canvas.getBoundingClientRect();
      ray.setFromCamera({x:(e.clientX-b.left)*2/b.width-1,y:1-(e.clientY-b.top)*2/b.height},camera);
    }
    canvas.onpointerdown=e=>{
      if(busy||e.button!==0||drag)return;
      pause();aim(e);canvas.setPointerCapture(e.pointerId);
      const hit=ray.intersectObjects(items.map(i=>i.root),true)[0];
      drag={x:e.clientX,y:e.clientY,pitch,yaw};
      if(!hit)return;
      let node=hit.object;while(node.parent!==scene)node=node.parent;
      idx=items.findIndex(i=>i.root===node);plane.constant=-hit.point.z;
      drag.offset=hit.point.clone().sub(node.position);panel();draw();
    };
    canvas.onpointermove=e=>{
      if(!drag)return;
      if(drag.offset){
        const p=V();aim(e);if(!ray.ray.intersectPlane(plane,p))return;
        p.sub(drag.offset);const i=items[idx];i.pose[0]=Math.round(p.x);i.pose[1]=Math.round(p.y);
        pose(i);changed();
        for(const k of [0,1])panelEl.querySelector('[data-axis-index="'+k+'"]').value=i.pose[k];
      }else{
        yaw=drag.yaw-(e.clientX-drag.x)*.009;pitch=Math.max(.03,Math.min(1.55,drag.pitch+(e.clientY-drag.y)*.009));
      }
      draw();
    };
    canvas.onlostpointercapture=()=>drag=null;
    canvas.onwheel=e=>{e.preventDefault();radius=Math.max(1,Math.min(1e8,radius*Math.exp(e.deltaY*.001)));draw();};
    async function task(fn){
      if(busy)return;
      busy=true;msg("처리 중…");
      const section=$("assembly");section.inert=true;
      try{await fn();}catch(e){if(active)msg(e.message);}
      finally{busy=false;section.inert=false;}
    }
    async function load(doc){
      pause();const ticket=++seq,next=[];
      try{
        for(const row of doc.items){
          next.push(await create(row));
          if(!active||ticket!==seq)throw Error("취소");
        }
      }catch(e){next.forEach(i=>dispose(i.root));throw e;}
      items.forEach(i=>dispose(i.root));items=next;
      items.forEach(i=>scene.add(i.root));idx=items.length-1;
      current=doc.id?doc:null;dirty=false;$("asName").value=doc.name;
      $("asOpen").value=doc.id||"";
      msg(items.some(i=>i.updated)?"원본 판 변경 · 위치 확인":doc.id?"저장된 배치":doc.items.length?"예시 · 원본 변경 없음":"유닛을 추가하세요");
      refresh();
    }
    function menu(){
      $("asOpen").innerHTML='<option value="">저장한 배치 열기</option>'+saved.map(d=>`<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("");
      $("asOpen").value=current?.id||"";
    }
    const blank={name:"새 유닛 배치",items:[]};
    $("asOpen").onchange=e=>{
      const doc=saved.find(d=>d.id===e.target.value);
      menu();if(doc&&confirmLeave())task(()=>load(doc));
    };
    $("asName").oninput=changed;
    $("asName").addEventListener("keydown",e=>e.stopPropagation());
    panelEl.addEventListener("keydown",e=>e.stopPropagation());
    $("asNew").onclick=()=>{if(confirmLeave())task(()=>load(blank));};
    $("asExample").onclick=()=>{if(confirmLeave())task(()=>load(MODEL.assemblyExample));};
    $("asAdd").onclick=()=>task(async()=>{
      const u=units.find(u=>u.id===$("asSource").value);
      if(!u)throw Error("추가할 설비를 선택하세요.");
      const i=await create({unit:u.id,rev:u.rev,pose:[0,0,0,0,0,0,1]});
      if(!active)return dispose(i.root);
      pause();seek(0);
      if(items.length){
        const right=Math.max(...items.map(v=>new T.Box3().setFromObject(v.root).max.x));
        i.pose[0]=right-new T.Box3().setFromObject(i.root).min.x;pose(i);
      }
      scene.add(i.root);idx=items.push(i)-1;changed();refresh();
    });
    function save(copy){
      task(async()=>{
        const row=await LIVE.call("POST",api,{id:copy?null:current?.id,at:current?.at,name:$("asName").value,
          items:items.map(i=>({unit:i.u.id,rev:i.u.rev||0,pose:i.pose}))});
        if(!active)return;
        saved=[row,...saved.filter(x=>x.id!==row.id)];current=row;dirty=false;menu();
        items.forEach(i=>i.updated=false);panel();msg("저장됨");
      });
    }
    $("asSave").onclick=()=>save(false);
    $("asCopy").onclick=()=>save(true);
    resize();
    task(async()=>{
      saved=await LIVE.call("GET",api);if(!active)return;
      menu();
      const demo=MODEL.assemblyExample;
      try{await load(saved[0]||(demo.items.every(row=>units.some(u=>u.id===row.unit))?demo:blank));}
      catch(e){if(!active)return;await load(blank);msg(e.message);}
    });
  }
  return {open,leave,canLeave:()=>canLeave()};
}
