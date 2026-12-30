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
      window.removeEventListener("keydown",escapePick);window.removeEventListener("beforeunload",warn);canLeave=()=>true;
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
      mark.visible=!!items[idx]?.root.visible;
      if(mark.visible)mark.box.copy(ownBox(items[idx]));
      const out=$("asWorld");
      if(out&&items[idx])out.textContent=items[idx].root.getWorldPosition(V()).toArray().map(x=>+x.toFixed(2)).join(" · ");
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
      const body=new T.Group(),meshes=[];root.add(body);body.add(base);base.scale.setScalar(u.k||1);for(const m of moving)base.add(m);
      for(const id of u.ids){
        const e=edOf(u,id);if(e.off||u.todo?.includes(id))continue;
        const {g}=cached(id,e.v),obj=new T.Group(),d=DEF(id);
        fixUp(obj,{gb:g.boundingBox},e);
        const opacity=e.op*(d.op??1);
        obj.add(new T.Mesh(g,new T.MeshStandardMaterial({color:e.col??d.color,roughness:.55,transparent:opacity<1,opacity})));
        const mesh=obj.children[0];
        mesh.userData.pid=d.pid??id;mesh.userData.label=d.name;meshes.push(mesh);
        const k=player?prog.axes.findIndex(a=>a.members.includes(d.pid??id)):-1;
        (moving[k]||base).add(obj);
      }
      const box=new T.Box3().setFromObject(base);
      if(box.isEmpty())throw Error("보이는 부품이 없는 유닛입니다.");
      const center=box.getCenter(V());base.position.set(-center.x,-center.y,-box.min.z);
      const item={root,body,box,meshes,u,moving,player,pose:[...row.pose],updated:u.live&&row.rev!==u.rev};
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
    // 접촉점은 대상 메시 좌표, 사용자 보정은 장착면 좌표로 보관한다.
    let picking=null;
    const zAxis=V(0,0,1);
    function surfaceNormal(n,matrix){
      return n.clone().applyNormalMatrix(new T.Matrix3().getNormalMatrix(matrix));
    }
    function ownBox(i){
      const box=new T.Box3();
      for(const m of i.meshes){
        m.updateWorldMatrix(true,false);
        box.union(m.geometry.boundingBox.clone().applyMatrix4(m.matrixWorld));
      }
      return box;
    }
    function mountedUnder(i,parent){
      for(let p=i;p;p=p.parent)if(p===parent)return true;
      return false;
    }
    function bind(i,parent,m){
      const mesh=parent.meshes.find(o=>o.userData.pid===m.part);
      if(!mesh)throw Error(parent.u.name+"에서 장착 부품을 찾지 못했습니다.");
      if(mountedUnder(parent,i))throw Error("자기 자신이나 하위 유닛에는 장착할 수 없습니다.");
      // 편집된 부품에는 비균일 배율이 있을 수 있다. 축 그룹까지만 상속한다.
      const frame=mesh.parent.parent;
      mesh.parent.updateMatrix();mesh.updateMatrix();
      const local=new T.Matrix4().multiplyMatrices(mesh.parent.matrix,mesh.matrix);
      const anchor=new T.Group();
      anchor.position.fromArray(m.point).applyMatrix4(local);
      anchor.quaternion.setFromUnitVectors(zAxis,surfaceNormal(V(...m.normal),local));
      anchor.scale.setScalar(1/m.scale);
      frame.add(anchor);anchor.add(i.root);
      i.body.quaternion.setFromUnitVectors(V(...m.baseNormal).normalize(),V(0,0,-1));
      i.body.position.fromArray(m.basePoint).applyQuaternion(i.body.quaternion).negate();
      Object.assign(i,{parent,mount:m,anchor,target:mesh});
      pose(i);
    }
    function detach(i){
      pause();
      const p=V(),q=new T.Quaternion(),s=V();
      i.body.updateWorldMatrix(true,false);
      i.body.matrixWorld.decompose(p,q,s);
      const e=new T.Euler().setFromQuaternion(q,"ZYX");
      scene.add(i.root);i.anchor.removeFromParent();
      i.body.position.set(0,0,0);i.body.quaternion.identity();
      i.pose=[...p.toArray(),...[e.x,e.y,e.z].map(v=>v*180/Math.PI),s.x];
      i.parent=i.anchor=i.mount=i.target=null;
      pose(i);changed();panel();draw();
    }
    function restoreView(){
      for(const i of items)for(const m of i.meshes)m.visible=true;
      if(picking?.view){
        target.copy(picking.view.target);radius=picking.view.radius;
        picking.view=null;
      }
    }
    function targetFilter(){
      const select=$("asTarget");
      const options=[];
      select.add(new Option("전체 표면에서 고르기",""));
      items.forEach((i,k)=>{
        if(mountedUnder(i,picking.item))return;
        const group=document.createElement("optgroup");
        group.label=(k+1)+". "+i.u.name;select.append(group);
        for(const m of i.meshes){
          const index=options.push(m)-1;
          group.append(new Option((k+1)+". "+m.userData.label,String(index)));
        }
      });
      select.onchange=()=>{
        restoreView();
        if(select.value!==""){
          const chosen=options[Number(select.value)];
          for(const i of items)for(const m of i.meshes)m.visible=m===chosen;
          picking.view={target:target.clone(),radius};
          const box=new T.Box3().setFromObject(chosen);
          box.getCenter(target);radius=Math.max(1,box.getSize(V()).length()*1.8/Math.min(1,camera.aspect));
        }
        draw();
      };
    }
    function cancelPick(){
      if(!picking)return;
      restoreView();picking.item.root.visible=true;picking=null;canvas.style.cursor="";
      msg(dirty?"저장 전":"장착 취소");panel();draw();
    }
    function beginPick(i){
      pause();
      const side=$("asFace").value,box=i.box;
      const [w,d,h]=box.getSize(V()).toArray();
      const faces={
        bottom:[[0,0,0],[0,0,-1]],top:[[0,0,h],[0,0,1]],center:[[0,0,h/2],[0,0,-1]],
        left:[[-w/2,0,h/2],[-1,0,0]],right:[[w/2,0,h/2],[1,0,0]],
        front:[[0,-d/2,h/2],[0,-1,0]],back:[[0,d/2,h/2],[0,1,0]]
      };
      picking={item:i,contact:faces[side]};
      i.root.visible=!picking.contact;canvas.style.cursor="crosshair";
      panel();draw();
    }
    function chooseContact(hit){
      const {item,contact}=picking;
      if(!contact){
        const inv=item.body.matrixWorld.clone().invert();
        const local=inv.clone().multiply(hit.object.matrixWorld);
        picking.contact=[hit.point.clone().applyMatrix4(inv).toArray(),surfaceNormal(hit.face.normal,local).toArray()];
        item.root.visible=false;panel();draw();return;
      }
      const parent=items.find(i=>i.meshes.includes(hit.object));
      const m={part:hit.object.userData.pid,point:hit.object.worldToLocal(hit.point.clone()).toArray(),
        normal:hit.face.normal.clone().normalize().toArray(),basePoint:contact[0],baseNormal:contact[1],
        scale:hit.object.parent.parent.getWorldScale(V()).x};
      item.pose=[0,0,0,0,0,0,item.pose[6]];
      restoreView();bind(item,parent,m);item.root.visible=true;picking=null;canvas.style.cursor="";
      changed();panel();fit();
    }
    function mountUI(i){
      if(i.mount)return `<p>장착 위치 · ${items.indexOf(i.parent)+1}. ${esc(i.parent.u.name)} / ${esc(i.target.userData.label)}</p>
        <button class="btn" id="asDetach">장착 해제</button>
        <p class="m">XY는 면을 따라, Z는 면에서 바깥으로 이동합니다. 회전은 장착점을 기준으로 합니다.</p>`;
      if(items.length<2)return "";
      return `<h3>장착 기준</h3><select id="asFace" aria-label="장착 기준">
        <option value="bottom">바닥 중심</option><option value="top">윗면 중심</option>
        <option value="front">앞면 −Y</option><option value="back">뒷면 +Y</option>
        <option value="left">왼쪽 −X</option><option value="right">오른쪽 +X</option>
        <option value="center">중심</option><option value="pick">직접 찍기</option></select>
        <button class="btn main" id="asMount">장착하기</button>`;
    }
    function escapePick(e){if(e.key==="Escape")cancelPick();}
    window.addEventListener("keydown",escapePick);
    const panelEl=$("asPanel");
    function panel(){
      for(const id of ["asAdd","asPlay","asTime","asSave","asCopy","asOpen","asNew","asExample"]){
        $(id).disabled=!!picking||(!duration&&["asTime","asPlay"].includes(id));
      }
      if(picking){
        const text=picking.contact?"다른 유닛에서 장착할 표면을 클릭하세요. 선택한 유닛은 잠시 숨겼습니다.":"선택한 유닛에서 맞닿을 점을 찍으세요.";
        msg(text);
        panelEl.innerHTML=`<h3>${esc(picking.item.u.name)} 장착</h3><p role="status">${text}</p><button id="asCancel" class="btn">취소 (Esc)</button>`;
        if(picking.contact){
          $("asCancel").insertAdjacentHTML("beforebegin",'<p><label>가려진 부품만 보기<select id="asTarget" aria-label="장착 대상 부품"></select></label></p>');
          targetFilter();
        }
        $("asCancel").onclick=cancelPick;return;
      }
      const i=items[idx];
      panelEl.innerHTML=`<h3>배치한 유닛 · ${items.length}</h3>
        ${items.map((v,k)=>`<button class="asRow" data-row-index="${k}" aria-current="${k===idx}">${k+1}. ${esc(v.u.name)} <small>${v.parent?"↳ "+(items.indexOf(v.parent)+1)+"번 · ":""}${v.player?"동작":v.parent?"장착":"고정"}${v.updated?" · 원본 변경":""}</small></button>`).join("")}`;
      if(!i)return;
      panelEl.insertAdjacentHTML("beforeend",`${mountUI(i)}
        <h3>${i.mount?"장착점 보정":"바닥 중심"} · mm</h3>
        <div class="asFields">${["X","Y","Z","X°","Y°","Z°","배율"].map((key,k)=>`<label>${key}<input type="number" step="any" data-axis-index="${k}" value="${+i.pose[k].toFixed(5)}"></label>`).join("")}</div>
        <small class="m">현재 위치 XYZ (mm) · <span id="asWorld"></span></small>
        ${!i.mount&&items.length>1?`<h3>기준 유닛에 맞추기</h3><select id="asBase" aria-label="기준 유닛">${items.map((v,k)=>k===idx?"":`<option value="${k}">${k+1}. ${esc(v.u.name)}</option>`).join("")}</select>
          <p><button class="btn" data-align-unit="center">XY 중심</button> <button class="btn" data-align-unit="top">위에 놓기</button> <button class="btn" data-align-unit="right">오른쪽 붙이기</button></p>`:""}
        <button class="lk" id="asRemove">배치에서 빼기</button>`);
      if($("asMount"))$("asMount").onclick=()=>beginPick(i);
      if($("asDetach"))$("asDetach").onclick=()=>detach(i);
      $("asRemove").onclick=()=>{
        if(items.some(v=>v.parent===i))return toast("먼저 이 유닛에 장착된 유닛을 해제하세요.");
        i.anchor?.removeFromParent();dispose(i.root);items.splice(idx,1);idx=items.length-1;changed();refresh();};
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
      const box=ownBox(i),ref=ownBox(other);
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
      pause();aim(e);if(e.isTrusted)canvas.setPointerCapture(e.pointerId);
      const candidates=items.filter(i=>!picking||(picking.contact?!mountedUnder(i,picking.item):i===picking.item));
      const hit=ray.intersectObjects(candidates.flatMap(i=>i.meshes).filter(m=>m.visible),false)[0];
      if(hit&&picking)return chooseContact(hit);
      if(picking)msg("표면이 선택되지 않았습니다. 빈 곳을 끌어 시점을 바꿀 수 있습니다.");
      drag={x:e.clientX,y:e.clientY,pitch,yaw};
      if(!hit)return;
      idx=items.findIndex(i=>i.meshes.includes(hit.object));
      const node=items[idx].root,space=node.parent;
      plane.setFromNormalAndCoplanarPoint(zAxis.clone().transformDirection(space.matrixWorld),hit.point);
      drag.offset=space.worldToLocal(hit.point.clone()).sub(node.position);panel();draw();
    };
    canvas.onpointermove=e=>{
      if(!drag)return;
      if(drag.offset){
        const p=V();aim(e);if(!ray.ray.intersectPlane(plane,p))return;
        const i=items[idx];i.root.parent.worldToLocal(p);p.sub(drag.offset);i.pose[0]=Math.round(p.x);i.pose[1]=Math.round(p.y);
        pose(i);changed();
        for(const k of [0,1])panelEl.querySelector('[data-axis-index="'+k+'"]').value=i.pose[k];
      }else{
        yaw=drag.yaw-(e.clientX-drag.x)*.009;pitch=Math.max(-1.55,Math.min(1.55,drag.pitch+(e.clientY-drag.y)*.009));
      }
      draw();
    };
    canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>drag=null;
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
        doc.items.forEach((row,n)=>{
          const m=row.mount;
          if(m)bind(next[n],next[m.parent],m);
        });
      }catch(e){next.forEach(i=>dispose(i.root));throw e;}
      items.forEach(i=>dispose(i.root));items=next;
      items.forEach(i=>{if(!i.parent)scene.add(i.root);});idx=items.length-1;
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
          items:items.map(i=>({unit:i.u.id,rev:i.u.rev||0,pose:i.pose,mount:i.mount?{...i.mount,parent:items.indexOf(i.parent)}:undefined}))});
        if(!active)return;
        saved=[row,...saved.filter(x=>x.id!==row.id)];current=row;dirty=false;menu();
        items.forEach(i=>i.updated=false);panel();draw();msg("저장됨");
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
