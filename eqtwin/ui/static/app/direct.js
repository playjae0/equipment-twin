// Direct teaching in model coordinates. Poses stay separate from all CAD edits.
function directTeaching({snapEnd,S,T,M3,P,root,camera,axes,pose,matrices,move,ready,pause,select,notify,refresh,saveTip,record}) {
  const $=id=>document.getElementById(id), cv=$("cv");
  const V=(...v)=>new T.Vector3(...v), ray=new T.Raycaster();
  const dir=a=>V(...a.dir).normalize(), local=a=>V(...a).add(V(...S.u.shift));
  const id=pid=>LIVE.ID(S.u,pid), radians=Math.PI/180;
  const hud=document.createElement("div");
  hud.id="directTools";hud.hidden=true;
  hud.innerHTML='<button data-grab="xy" title="공구를 수평 이동" aria-label="공구 수평 이동">✥</button><button data-grab="z" title="상하 이동" aria-label="높이 조절">↕</button><button data-grab="r" title="손목 회전" aria-label="손목 회전">↻</button>';
  $("stage").append(hud);
  let tip,tipAxis=-1,chain=[],owners=new Map(),hover,drag,stroke,line,choosing=false,mode="auto",on=true;
  function highlight(pid) {
    if(hover?.id===pid)return;
    if(hover)hover.mat.emissive.copy(hover.color);
    hover=null;
    const mat=M3.get(pid)?.face.material;
    if(mat?.emissive){
      hover={id:pid,mat,color:mat.emissive.clone()};
      mat.emissive.setHex(0x065f72);
    }
    refresh();
  }
  function disposeLine(){
    if(line){line.removeFromParent();line.geometry.dispose();line.material.dispose();line=null;}
  }
  function drawLine(points,color){
    disposeLine();
    line=new T.Line(new T.BufferGeometry().setFromPoints(points),new T.LineBasicMaterial({color,depthTest:false}));
    line.renderOrder=18;root().add(line);refresh();
  }
  function reset(){
    drag=null;stroke=null;choosing=false;highlight(null);disposeLine();hud.hidden=true;
    tip=null;tipAxis=-1;chain=[];owners.clear();cv.style.cursor="";
  }
  function bind(){
    reset();
    let best=-1;
    axes().forEach((a,i)=>{
      for(const pid of a.members){
        const key=id(pid),p=P(key);
        owners.set(key,i);
        if(!p||p.ed.off)continue;
        const n=p.def.name;
        const score=a.toolPoint?100:/흡착 패드|흡착패드|집기부|흡착 핸드|그리퍼|공구 연결부/.test(n)?15:/손목|선단 공구|집기 헤드/.test(n)?10:0;
        if(score>best||score===best&&i>tipAxis){
          best=score;tipAxis=i;
          tip=a.toolPoint?local(a.toolPoint):p.box.getCenter(V());
          if(!a.toolPoint&&score)tip.z=p.box.min.z;
        }
      }
    });
    for(let j=tipAxis;j>=0;j=axes()[j].parent)chain.unshift(j);
    refresh();
  }
  const forward=q=>tip.clone().applyMatrix4(matrices(q)[tipAxis]);
  const vertical=i=>Math.abs(dir(axes()[i]).z)>.99999;
  const rotations=()=>chain.filter(i=>axes()[i].kind==="rot"&&vertical(i));
  const zIndex=()=>chain.find(i=>axes()[i].kind==="lin"&&vertical(i));
  function wrist(){const rr=rotations();return rr.length>2?rr.at(-1):undefined;}
  let show=false,lockYaw=false;
  function display(){
    hud.hidden=!tip||!ready()||!on||choosing;
    if(hud.hidden)return;
    const p=forward(pose()).multiplyScalar(S.k).project(camera());
    if(Math.abs(p.z)>1||Math.abs(p.x)>1||Math.abs(p.y)>1){hud.hidden=true;return;}
    hud.style.left=(p.x+1)*50+"%";hud.style.top=(1-p.y)*50+"%";
    hud.children[1].hidden=zIndex()===undefined;hud.children[2].hidden=!show||wrist()===undefined;
  }
  function valid(q){
    return q.every((v,i)=>Number.isFinite(v)&&v>=axes()[i].min-1e-7&&v<=axes()[i].max+1e-7);
  }
  const clamp=q=>q.map((v,i)=>Math.max(axes()[i].min,Math.min(axes()[i].max,v)));
  // Solve about the current elbow branch so wrist offsets and prior joint angles are respected.
  function solve(start,target){
    const q=[...start],m=matrices(start),origin=forward(start),delta=target.clone().sub(origin);
    const rot=rotations();
    if(rot.length>=2){
      const [i,j]=rot, pivot=k=>local(axes()[k].pivot).applyMatrix4(m[k]);
      const a=pivot(i),b=pivot(j);
      const angle=(p,r)=>Math.atan2(r.y-p.y,r.x-p.x);
      const distance=(p,r)=>Math.hypot(p.x-r.x,p.y-r.y);
      const wrap=x=>Math.atan2(Math.sin(x),Math.cos(x));
      // With a fixed yaw, solve for the wrist centre instead of the offset contact point.
      const w=wrist(),end=lockYaw&&w!==undefined?pivot(w):origin;
      const goal=target.clone().sub(origin).add(end);
      const l=distance(a,b),h=distance(b,end),r=distance(a,goal);
      if(l*h<1e-6)return null;
      const c=(r*r-l*l-h*h)/(2*l*h);
      if(Math.abs(c)>1.00000001)return null;
      const alpha=angle(a,b),beta=wrap(angle(b,end)-alpha);
      const elbow=(beta<0?-1:1)*Math.acos(Math.max(-1,Math.min(1,c)));
      const shoulder=angle(a,goal)-Math.atan2(h*Math.sin(elbow),l+h*Math.cos(elbow));
      q[i]+=wrap(shoulder-alpha)/radians/dir(axes()[i]).z;
      q[j]+=wrap(elbow-beta)/radians/dir(axes()[j]).z;
      if(lockYaw&&w!==undefined)q[w]-=((q[i]-start[i])*dir(axes()[i]).z+(q[j]-start[j])*dir(axes()[j]).z)/dir(axes()[w]).z;
      const z=zIndex();
      if(z!==undefined)q[z]+=delta.z*S.k/dir(axes()[z]).z;
    }else{
      for(const i of chain){
        const a=axes()[i];if(a.kind!=="lin")continue;
        const d=dir(a).transformDirection(m[i]),v=delta.dot(d);
        q[i]+=v*S.k;delta.addScaledVector(d,-v);
      }
    }
    return valid(q)&&forward(q).distanceTo(target)*S.k<.01?clamp(q):null;
  }
  function aim(e){
    const r=cv.getBoundingClientRect();
    ray.setFromCamera(new T.Vector2(2*(e.clientX-r.left)/r.width-1,1-2*(e.clientY-r.top)/r.height),camera());
    return ray.ray;
  }
  function hit(e){
    aim(e);root().updateMatrixWorld(true);
    return ray.intersectObjects([...M3.values()].filter(m=>m.mv.visible).map(m=>m.face),false)[0];
  }
  function plane(e,at,normal){
    const ray=aim(e);
    if(Math.abs(ray.direction.dot(normal))<.025)return null;
    return ray.intersectPlane(new T.Plane().setFromNormalAndCoplanarPoint(normal,at.clone().multiplyScalar(S.k)),V())?.divideScalar(S.k);
  }
  function status(s,bad=false){
    const t=$("dragStatus");if(t){t.textContent=s;t.classList.toggle("bad",bad);}
    hud.classList.toggle("blocked",bad);
  }
  function begin(e){
    if(!ready()||!on||e.button!==0||e.shiftKey||e.ctrlKey||drag||!tip)return;
    let k=e.target.dataset.grab;
    const h=k?null:hit(e),key=h?.object.userData.id;
    let index=owners.get(key);
    if(choosing){
      e.preventDefault();e.stopImmediatePropagation();
      if(index===undefined)return status("움직이는 부품의 표면을 선택하세요.",true);
      const rest=h.point.clone().divideScalar(S.k).applyMatrix4(matrices(pose())[index].clone().invert());
      const coords=rest.sub(V(...S.u.shift)).toArray().map(x=>Math.round(x*1000)/1000);
      choosing=false;saveTip(index,coords);return;
    }
    if(!k&&index===undefined)return;
    if(!k)k=index===tipAxis?"xy":"joint";
    if(k==="z")index=zIndex();
    if(k==="r")index=wrist();
    if(k==="xy")index=tipAxis;
    if(index===undefined)return;
    e.preventDefault();e.stopImmediatePropagation();pause();highlight(key);
    const q=[...pose()],a=axes()[index],m=matrices(q)[index];
    const center=local(a.pivot).applyMatrix4(m),d=dir(a).transformDirection(m);
    const p=forward(q);
    const normal=k==="xy"?V(0,0,1):a.kind==="rot"?d:camera().getWorldDirection(V());
    const at=k==="xy"?p:center;
    const first=plane(e,at,normal);
    if(!first){status("비스듬한 시점에서 다시 잡아 주세요.",true);return;}
    drag={pointer:e.pointerId,k,index,q,p,key,center,d,normal,at,first,x:e.clientX,y:e.clientY,points:[p],last:q,moved:false};
    if(cv.hasPointerCapture?.(e.pointerId)===false&&e.isTrusted)cv.setPointerCapture(e.pointerId);
    cv.style.cursor="grabbing";
  }
  function moving(e){
    if(!ready()||!on)return;
    if(!drag){
      if(e.buttons)return;
      const key=hit(e)?.object.userData.id;
      highlight(owners.has(key)?key:null);
      cv.style.cursor=choosing?"crosshair":hover?"grab":"";
      return;
    }
    if(e.pointerId!==drag.pointer)return;
    e.stopImmediatePropagation();e.preventDefault();
    const g=drag;
    if(!g.moved&&Math.hypot(e.clientX-g.x,e.clientY-g.y)<3)return;
    if(!g.moved){stroke=null;disposeLine();$("appendStroke").disabled=true;}
    g.moved=true;
    const h=plane(e,g.at,g.normal);if(!h)return;
    let q=[...g.q],blocked=false;
    if(g.k==="xy"){
      const target=g.p.clone().add(h.sub(g.first));
      q=solve(g.q,target);
      if(!q){
        blocked=true;
        let lo=forward(g.last),hi=target;
        q=g.last;
        for(let j=0;j<12;j++){
          const mid=lo.clone().lerp(hi,.5),v=solve(g.q,mid);
          if(v){lo=mid;q=v;}else hi=mid;
        }
      }
    }else{
      const i=g.index;
      if(g.k==="r")q[i]+=(e.clientX-g.x)*.6;
      else if(axes()[i].kind==="rot"){
        const u=g.first.clone().sub(g.center),v=h.sub(g.center);
        q[i]+=Math.atan2(g.d.dot(u.clone().cross(v)),u.dot(v))/radians;
      }else{
        const projected=g.d.clone().projectOnPlane(g.normal);
        if(projected.lengthSq()<.001)return status("시점을 돌려 이동할 축을 옆에서 보세요.",true);
        q[i]+=h.sub(g.first).dot(projected)*S.k/projected.lengthSq();
      }
      blocked=!valid(q);q=clamp(q);
    }
    if(q.some((v,i)=>axes()[i].kind==="rot"&&Math.abs(g.last[i]-v)>180))return status("회전 한계에 도달했습니다.",true);
    g.last=q;move(q);
    const point=forward(q);
    if(point.distanceTo(g.points.at(-1))*S.k>.5 && g.points.length<1200)g.points.push(point);
    if(g.points.length>1)drawLine(g.points,blocked?0xd33428:0x008773);
    status(blocked?"도달 범위 끝입니다.":"공구 이동 "+(point.distanceTo(g.p)*S.k).toFixed(1)+" mm",blocked);
  }
  function finish(e){
    if(!drag||e.pointerId!==drag.pointer)return;
    e.stopImmediatePropagation();
    const g=drag;drag=null;cv.style.cursor="";highlight(null);
    hud.classList.remove("blocked");
    if(e.type!=="pointerup"){move(g.q);disposeLine();status("이동 취소");return;}
    if(!g.moved){if(g.key)select(g.key);return;}
    const match=(g.k==="xy"||g.k==="z")&&snapEnd(g.last);
    if(match){
      g.last=match.q;g.snapped=match.label;move(g.last);
      if(g.k==="xy"&&g.points.length>1)g.points.pop();
    }
    const end=forward(g.last);
    if(end.distanceTo(g.points.at(-1))>.001)g.points.push(end);
    if(g.last.every((v,i)=>Math.abs(v-g.q[i])<.001)&&g.points.length<3){disposeLine();return;}
    stroke=g;refreshStroke();
  }
  function refreshStroke(){
    if(!stroke)return;
    const g=stroke;
    g.samples=null;
    const first=g.points[0],last=g.points.at(-1),points=g.points;
    let type="관절";
    if(g.k==="xy"&&points.length>1){
      const chord=new T.Line3(first,last);
      const dev=Math.max(...points.map(p=>first.distanceTo(last)<.001?p.distanceTo(first):chord.closestPointToPoint(p,true,V()).distanceTo(p)));
      const curved=mode==="curve"||(mode==="auto"&&dev>Math.max(2/S.k,.05*first.distanceTo(last)));
      type=curved?"곡선":"직선";
      let route=new T.LineCurve3(first,last);
      if(curved&&points.length>2){
        // Resample by travelled distance before smoothing to remove mouse-rate bias.
        const poly=new T.CurvePath();
        for(let i=1;i<points.length;i++)poly.add(new T.LineCurve3(points[i-1],points[i]));
        let smooth=Array.from({length:17},(_,i)=>poly.getPoint(i/16));
        for(let j=0;j<3;j++)smooth=smooth.map((p,i)=>i===0||i===16?p:p.clone().multiplyScalar(.5).addScaledVector(smooth[i-1],.25).addScaledVector(smooth[i+1],.25));
        route=new T.CatmullRomCurve3(smooth);
      }
      const n=Math.min(160,Math.max(12,Math.ceil(route.getLength()*S.k/5)));
      const targets=route.getSpacedPoints(n),qs=[g.q];
      for(let i=1;i<targets.length;i++){
        const q=solve(g.q,targets[i]);
        if(!q||q.some((v,k)=>axes()[k].kind==="rot"&&Math.abs(v-qs.at(-1)[k])>30)){
          drawLine(targets,0xe25331);status("보정 경로가 범위를 벗어납니다. 다른 경로를 그려 주세요.",true);
          if($("appendStroke"))$("appendStroke").disabled=true;
          return;
        }
        qs.push(q);
      }
      g.samples=qs;
    } else {
      g.samples=Array.from({length:17},(_,j)=>g.q.map((v,i)=>v+(g.last[i]-v)*j/16));
    }
    g.type=type;
    drawLine(g.samples.map(forward),0x009572);
    status((g.snapped?g.snapped+" 중심 맞춤 · ":"")+type+" 미리보기 · 경로 추가로 기록하세요.");
    if($("appendStroke"))$("appendStroke").disabled=false;
  }
  for(const el of [cv,hud])el.addEventListener("pointerdown",begin,true);
  cv.addEventListener("pointermove",moving,true);
  cv.addEventListener("pointerup",finish,true);
  cv.addEventListener("pointercancel",finish,true);
  cv.addEventListener("pointerleave",()=>{if(!drag)highlight(null);});
  window.addEventListener("blur",()=>{if(drag)finish({pointerId:drag.pointer,type:"pointercancel",stopImmediatePropagation(){}});});
  function clear(){stroke=null;choosing=false;disposeLine();hud.classList.remove("blocked");if($("appendStroke"))$("appendStroke").disabled=true;refresh();}
  function ui(){
    if(!tip)return "";
    const o=(k,n)=>'<option value="'+k+'" '+(mode===k?"selected":"")+'>'+n+'</option>';
    return '<div class="p directBox"><div class="mpRow"><b>직접 티칭</b><button class="lk" data-direct="toggle">'+(on?"조작 끄기":"조작 켜기")+'</button></div>'+
      (on?'<p class="m">공구를 끌어 이동 · ↕ 높이<br>빈 곳은 시점 회전 · Shift로 부품 선택</p>'+
      '<div class="mpRow"><select id="pathFilter" aria-label="경로 보정">'+o("auto","자동 보정")+o("line","직선")+o("curve","곡선")+'</select>'+
      '<button class="btn main" id="appendStroke" data-direct="append" '+(stroke?.samples?"":"disabled")+'>경로 추가</button><button class="lk" data-direct="undo">이동 취소</button></div>'+
      '<div class="mpRow"><button class="lk" data-direct="tcp">'+(choosing?"지정 취소":"공구점 지정")+'</button><button class="lk" data-direct="auto">자동 위치</button></div>'+
      '<p class="m" id="dragStatus" role="status">'+(choosing?"움직이는 부품의 표면을 누르세요.":stroke?.samples?stroke.type+" 미리보기":"녹색 손잡이가 공구점(TCP)입니다.")+'</p>':"")+'</div>';
  }
  $("info").addEventListener("change",e=>{
    if(e.target.id==="pathFilter"){e.stopImmediatePropagation();mode=e.target.value;refreshStroke();}
  },true);
  $("info").addEventListener("click",e=>{
    const k=e.target.dataset.direct;if(!k)return;
    pause();
    if(k==="append"&&stroke?.samples){
      const g=stroke;
      if(record(g.samples,g.type,tipAxis,tip.clone().sub(V(...S.u.shift)).toArray()))clear();
    }else if(k==="undo"){
      if(stroke)move(stroke.q);
      clear();
    }else if(k==="toggle"){on=!on;clear();highlight(null);}
    else if(k==="tcp"){choosing=!choosing;refresh();}
    else if(k==="auto")saveTip(-1,null);
    notify();
  });
  return {wrist,solve,locked:()=>lockYaw,lock:v=>{lockYaw=v;},showTurn:v=>{show=v;refresh();},bind,reset,display,ui,clear,forward,index:()=>tipAxis};
}

