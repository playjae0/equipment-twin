// Joint poses use the model's zero pose. All preview transforms go on the outer group.
function createMotion({S, T, camera, select, infer, getRoot, M3, P, picked, moOf, axAt, cylOf, toS, esc, toast, redraw}) {
  const $ = id => document.getElementById(id);
  const panel = () => $("motionPanel");
  const V = a => new T.Vector3(...a);
  const unit = a => a.kind === "rot" ? "°" : "mm";
  const round = x => Math.round(x * 1000) / 1000;
  const idle = () => ({axes: [], points: [], mode: "smooth"});
  let u, rev, program, values, active, frame, time, speed, repeat, dirty, picking, path, saving, serial = 0;
  let previous = null, expanded=false;
  const hand=directTeaching({
    snapEnd:q=>cargo.near(q),S,T,M3,P,root:getRoot,camera,select,axes:()=>program.axes,pose:()=>values,matrices,
    ready:()=>!!(u && program && S.u===u && S.step===7 && !picking && !saving && !S.busy && !frame),
    pause,refresh:redraw,notify:render,move:q=>{values=[...q];apply();},
    saveTip:(i,coords)=>{
      program.axes.forEach(a=>{delete a.toolPoint;});
      if(i>=0){program.axes[i].toolPoint=coords;active=i;}
      hand.bind();update();
    },
    record:(samples,type,index,tcp)=>{
      const ps=program.points, first=samples[0], last=samples.at(-1);
      const bridge=ps.length && ps.at(-1).values.some((x,i)=>Math.abs(x-first[i])>.001);
      if(bridge && !confirm("기존 끝점과 드래그 시작점이 다릅니다. 두 자세를 2초 관절 이동으로 연결할까요?"))return false;
      if(!ps.length || bridge)ps.push({values:first,seconds:2});
      ps.push({values:last,seconds:2,samples,stroke:type});
      active=index;program.axes[index].toolPoint=tcp;
      values=[...last];time=duration();hand.clear();update();return true;
    }
  });
  const cargo=cargoScene({T,S,root:getRoot,hand,get:()=>program,matrices,toast,pose:()=>values,
    clock:()=>time,end:()=>duration(),canPreview:()=>!previous,
    preview:(products,points)=>{
      if(previous)return;
      hand.clear();previous={program,dirty,fresh:true};
      program={...program,axes:JSON.parse(JSON.stringify(program.axes)),products,points};
      time=0;update();play();
    },commit:q=>{if(q){hand.clear();values=[...q];time=duration();}update();}});
  const discardSamples = p=>{if(p){delete p.samples;delete p.stroke;}};
  function rebind(){program.points.forEach(discardSamples);hand.bind();}
  const duration = () => program.points.slice(1).reduce((t,p) => t+p.seconds,0);
  const current = () => program.axes[active];
  window.addEventListener("beforeunload", e => {
    if (u && dirty) {e.preventDefault(); e.returnValue = "";}
  });
  function pause() {
    cancelAnimationFrame(frame); frame = 0;
    if ($("mpPlay")) $("mpPlay").textContent = "▶ 재생";
  }
  function resetGroups() {
    for (const {mv} of M3.values()) {
      mv.position.set(0,0,0); mv.quaternion.identity(); mv.updateMatrix();
    }
    redraw();
  }
  function clearPath() {
    if (!path) return;
    getRoot().remove(path);
    path.children.forEach(m => {m.material.dispose(); m.geometry.dispose();});
    path = null;
  }
  function leave() {
    if (!u) return;
    cargo.reset();hand.reset();pause(); clearPath(); resetGroups(); serial++;
    if (dirty && program && !previous) u.motionDraft = {rev, program};
    previous=null;
    picking = null; u = null;
  }
  async function enter() {
    if (u === S.u && rev === S.u.rev) { if (program) {render(); apply();} return; }
    leave();
    u = S.u; rev = u.rev; const n = ++serial;
    program = null; time = 0; speed = 1; repeat = saving = false; active = 0;
    dirty = u.motionDraft?.rev === rev;
    try {
      const data = dirty ? u.motionDraft : await LIVE.call("GET", LIVE.unitUrl(u,"/motion"));
      if (n !== serial) return;
      if (rev !== data.rev) throw Error("판이 바뀌었습니다. 새로고침해 주세요");
      program = data.program || idle();
      const vector=(v,n)=>Array.isArray(v)&&v.length===n&&v.every(Number.isFinite);
      for(const a of program.axes)if(!vector(a.toolPoint,3))delete a.toolPoint;
      program.points.forEach((p,i)=>{
        if(!p.samples)return;
        const valid=q=>vector(q,program.axes.length)&&q.every((v,j)=>v>=program.axes[j].min&&v<=program.axes[j].max);
        const near=(a,b)=>a.every((v,j)=>Math.abs(v-b[j])<=.001);
        if(!i||!Array.isArray(p.samples)||p.samples.length<2||p.samples.length>161||
          !p.samples.every(valid)||!near(p.samples[0],program.points[i-1].values)||!near(p.samples.at(-1),p.values))discardSamples(p);
      });
      if (u.teachPreview?.rev===rev) {
        previous={program,dirty};
        program=u.teachPreview.program;
        dirty=true;
        delete u.teachPreview;
      }
      if(!program.axes.length && S.u.shape) {
        const auto=infer();
        if(auto.axes.length && !auto.errors.length){previous={program,dirty,auto:true};program={...idle(),axes:auto.axes};dirty=true;}
      }
      expanded=!program.axes.length;
      hand.bind();
      active = Math.max(0,hand.index());
      values = program.axes.map(() => 0);
      render(); apply(); trace();
    } catch (e) { if (n === serial && panel()) panel().textContent = e.message; }
  }
  function matrices(q) {
    const result = [];
    program.axes.forEach((a,i) => {
      const axis = V(a.dir).normalize(), m = new T.Matrix4();
      if (a.kind === "rot") {
        const p = toS(a.pivot);
        m.makeRotationAxis(axis,q[i]*Math.PI/180);
        m.setPosition(p.clone().sub(p.clone().applyMatrix4(m)));
      } else m.makeTranslation(...axis.multiplyScalar(q[i]/S.k).toArray());
      if (a.parent >= 0) m.premultiply(result[a.parent]);
      result.push(m);
    });
    return result;
  }
  function apply() {
    const mats = matrices(values);
    program.axes.forEach((a,i) => {
      for (const pid of a.members) {
        const m = M3.get(LIVE.ID(u,pid))?.mv;
        if (m) { mats[i].decompose(m.position,m.quaternion,m.scale); m.updateMatrix(); }
      }
      if ($("jog"+i)) {
        $("jog"+i).value = values[i]; $("val"+i).value = round(values[i]);
      }
    });
    cargo.draw();
    if ($("mpTime")) {
      $("mpTime").value = time;
      $("mpClock").textContent = time.toFixed(1)+" / "+duration().toFixed(1)+"초";
    }
    redraw();
  }
  function interpolate(a,b,f) {
    const t = program.mode === "smooth" ? f*f*(3-2*f) : f;
    if (b.samples?.length>1){
      const z=t*(b.samples.length-1),j=Math.min(Math.floor(z),b.samples.length-2);
      return b.samples[j].map((v,i)=>v+(b.samples[j+1][i]-v)*(z-j));
    }
    return a.values.map((v,i) => v+(b.values[i]-v)*t);
  }
  function seek(t) {
    const ps = program.points;
    if (!ps.length) return;
    time = Math.max(0,Math.min(t,duration()));
    let left = time;
    values = [...ps[0].values];
    for (let i=1;i<ps.length;i++) {
      values = interpolate(ps[i-1],ps[i],Math.min(1,left/ps[i].seconds));
      if (left <= ps[i].seconds) break;
      left -= ps[i].seconds;
    }
    apply();
  }
  function trace() {
    clearPath();
    const ps = program.points, a = current();
    if (!ps.length || !a) return;
    const part = P(LIVE.ID(u,a.members[0]));
    if (!part) return;
    const center = Array.isArray(a.toolPoint) && a.toolPoint.length===3 && a.toolPoint.every(Number.isFinite)
      ? toS(a.toolPoint) : part.box.getCenter(new T.Vector3());
    const point = q => active===hand.index()?hand.forward(q):center.clone().applyMatrix4(matrices(q)[active]);
    path = new T.Group(); getRoot().add(path);
    const line = [point(ps[0].values)];
    ps.forEach((p,i) => {
      if (i && p.samples) p.samples.slice(1).forEach(q=>line.push(point(q)));
      else if (i) for (let j=1;j<=16;j++) line.push(point(interpolate(ps[i-1],p,j/16)));
      const dot = new T.Mesh(new T.SphereGeometry(6/S.k,12,8),new T.MeshBasicMaterial({depthTest:false,color:i===0?0x108354:i===ps.length-1?0xe66113:0x176bea}));
      dot.position.copy(point(p.values));dot.renderOrder=15;path.add(dot);
    });
    const stroke = new T.Line(new T.BufferGeometry().setFromPoints(line),new T.LineBasicMaterial({color:0x176bea,depthTest:false}));
    stroke.renderOrder=14; path.add(stroke); redraw();
  }
  function peak(i) {
    if (!i || !current()) return "";
    const ps = program.points;
    if(ps[i].samples) return " · "+(ps[i].stroke==="곡선"?"곡선":ps[i].stroke==="직선"?"직선":"관절");
    const delta = Math.abs(ps[i].values[active]-ps[i-1].values[active]);
    const factor = program.mode === "smooth" ? 1.5 : 1;
    return " · 최대 " + round(delta*factor*speed/ps[i].seconds) + unit(current()) + "/s";
  }
  function play() {
    if(cargo.invalid())return toast(cargo.invalid());
    if (frame) return pause();
    if (program.points.length<2) return toast("시작점과 끝점을 기록해 주세요");
    picking=null;trace();
    if (time>=duration()) time=0;
    seek(time); let last=performance.now();
    $("mpPlay").textContent="Ⅱ 정지";
    const tick = now => {
      const next=time+Math.max(0,now-last)*speed/1000;last=now;
      if (next>=duration() && !repeat) {seek(duration());pause();return;}
      seek(next%duration());frame=requestAnimationFrame(tick);
    };
    frame=requestAnimationFrame(tick);
  }
  function update() {
    pause();dirty=true;picking=null;time=Math.min(time,duration());
    if(!previous) u.motionDraft={rev,program};
    render();trace();apply();
  }
  async function save() {
    if(cargo.invalid())return toast(cargo.invalid());
    if (previous?.program.axes.length && !confirm("기존 축과 경로를 현재 제안으로 교체해 저장할까요?"))return;
    const n=serial, snapshot=JSON.stringify(program);
    saving=true;render();
    try {
      await LIVE.call("PUT",LIVE.unitUrl(u,"/motion"),{rev,...JSON.parse(snapshot)});
      if (serial!==n) return;
      if (snapshot===JSON.stringify(program)) {dirty=false;previous=null;delete u.motionDraft;}
      toast("동작을 이 설비 판에 저장했습니다");
    } catch(e) {toast(e.message);}
    finally {if(n===serial){saving=false;render();}}
  }
  function addAxis() {
    const ids=picked().filter(P);
    if (!ids.length) return toast("왼쪽 목록이나 3D에서 움직일 부품을 선택하세요");
    const members=ids.map(id=>P(id).def.pid);
    if (program.axes.some(a=>a.members.some(id=>members.includes(id)))) return toast("이미 축에 연결한 부품입니다. 하위 축은 상위 축을 따라갑니다");
    const p=P(ids[0]),o=moOf(ids[0]),kind=o.k||"lin",cy=kind==="rot" && cylOf(p,o);
    const dir=o.dir||cy?.d||["x","y","z"].map(k=>+(o.ax===k));
    const limit=kind==="rot"?90:100;
    program.axes.push({name:p.def.name.slice(0,80),kind,dir,pivot:axAt(p,o),members,min:-limit,max:limit,parent:-1});
    active=program.axes.length-1;values.push(0);
    for (const pt of program.points) {pt.values=[...pt.values,0];if(pt.samples)pt.samples=pt.samples.map(q=>[...q,0]);}
    hand.bind();
    update();
  }
  function removeAxis() {
    if (!confirm("이 축과 경로에 기록한 이 축의 값을 지울까요?")) return;
    resetGroups();
    program.axes.splice(active,1); values.splice(active,1);
    for (const a of program.axes) {
      if (a.parent===active) a.parent=-1; else if(a.parent>active) a.parent--;
    }
    for (const p of program.points) p.values.splice(active,1);
    if (!values.length) program.points=[];
    active=Math.max(0,active-1);rebind();update();
  }
  function pickPoint(v) {
    if (!picking) return false;
    if (!picking.first) {
      picking.first=v;
      if (!path) {path=new T.Group();getRoot().add(path);}
      const mark=new T.Mesh(new T.SphereGeometry(7/S.k,12,8),new T.MeshBasicMaterial({depthTest:false,color:0xe66113}));
      mark.position.copy(v);mark.renderOrder=16;path.add(mark);redraw();
      toast("이동할 끝점을 누르세요");return true;
    }
    const axis=V(current().dir).normalize(),parent=current().parent;
    if(parent>=0) axis.transformDirection(matrices(values)[parent]);
    const delta=v.clone().sub(picking.first).dot(axis)*S.k;
    const next=round(values[active]+delta);
    picking=null;trace();render();
    if (next<current().min || next>current().max) toast("계산한 위치 "+next+" mm가 축 범위를 벗어납니다");
    else {values[active]=next;toast("위치를 확인하고 자세를 기록하세요");}
    apply();return true;
  }
  function render() {
    if (!panel()) return;
    const a=current(),ps=program.points,axes=program.axes;
    const option=(value,text,on)=>`<option value="${value}" ${on?"selected":""}>${esc(text)}</option>`;
    const btn=(action,label,off=false)=>`<button class="btn" data-mp="${action}" ${off?"disabled":""}>${label}</button>`;
    const num=(key,value)=>`<input type="number" step="any" data-param="${key}" aria-label="${key}" value="${value}">`;
    panel().innerHTML=`${previous?'<div class="p teaching"><b>'+(previous.fresh?"새 경로":previous.auto?"자동 축 제안":"고치기에서 가져온 제안")+'</b><p>저장 전에는 다른 단계로 이동하면 원래 경로로 돌아갑니다.</p>'+btn("cancelProposal",previous.fresh?"기존 경로 복귀":"제안 취소",saving)+'</div>':""}<div class="hd">동작 · ${rev}판 <small>${dirty?"저장 전":" "}</small>${btn("save",saving?"저장 중":"동작 저장",saving||!dirty)}</div>
    <div class="p">
    <div class="mpRow">${ps.length&&!previous?btn("fresh","새 경로",saving):""}<button class="btn main" id="mpPlay" data-mp="play" ${ps.length<2?"disabled":""}>${frame?"Ⅱ 정지":"▶ 재생"}</button>
    ${btn("home","원점")}<select id="mpSpeed" aria-label="재생 배속">${[.25,.5,1,2,4].map(x=>option(x,x+"배",speed===x)).join("")}</select>
    <label><input id="mpRepeat" type="checkbox" ${repeat?"checked":""}> 반복</label></div>
    <div class="mpRow"><input id="mpTime" aria-label="재생 위치" type="range" min="0" max="${duration()}" value="${time}" step=".001"><small id="mpClock"></small></div>
    <p class="m">${axes.length?"축을 움직여 자세를 기록하세요. 파란 선은 "+(a.toolPoint?"첫 공구점":"활성 축 첫 부품 중심")+"의 경로입니다.":"부품을 선택하고 축을 추가하세요. Shift로 함께 움직일 부품을 더 고를 수 있습니다."}</p></div>
    ${hand.ui()}
    ${cargo.ui()}
    <details id="axisDetails" ${expanded?"open":""}><summary>상세 설정 · 수동 조작과 축</summary>
    <div class="hd">수동 조작 ${btn("add","선택 "+picked().length+"개로 축 추가",!picked().length)}</div>
    <div class="p">${axes.map((j,i)=>`<div class="mpAxis ${i===active?"selected":""}">
    <button class="lk" data-mp="axis" data-index="${i}">${i+1}. ${esc(j.name)} ${j.parent>=0?"← "+(j.parent+1):""}</button>
    <div class="mpRow"><input type="range" id="jog${i}" aria-label="${esc(j.name)} 이동" data-jog="${i}" min="${j.min}" max="${j.max}" step="any" value="${values[i]}">
    <input type="number" aria-label="${esc(j.name)} 위치" id="val${i}" data-value="${i}" step="any" value="${round(values[i])}">${unit(j)}</div></div>`).join("")}
    ${a?`<div class="mpRow">${a.kind==="lin"?btn("pick",picking?"두 점 선택 취소":"3D 두 점으로 이동"):""}${btn("record",ps.length?"현재 자세 추가":"시작점 기록")}</div>`:""}</div>
    ${a?`<div class="hd">축 설정 · ${active+1} ${btn("remove","축 삭제")}</div><div class="p">
    <input id="mpName" aria-label="축 이름" maxlength="80" value="${esc(a.name)}">
    <div class="mpRow"><select id="mpKind" aria-label="축 종류">${option("lin","직선",a.kind==="lin")}${option("rot","회전",a.kind==="rot")}</select>
    <select id="mpDir" aria-label="축 방향">${["X","Y","Z"].map((x,k)=>option(k,x,a.dir[k]===1)).join("")}${!a.dir.includes(1)?option(-1,"기울어진 축",true):""}</select>
    <select id="mpParent" aria-label="상위 축">${option(-1,"상위 축 없음",a.parent===-1)}${axes.slice(0,active).map((j,k)=>option(k,(k+1)+". "+j.name,a.parent===k)).join("")}</select></div>
    <div class="mpRow">최소 ${num("min",a.min)} 최대 ${num("max",a.max)} ${unit(a)}</div>
    ${a.kind==="rot"?`회전 중심 XYZ (mm)<div class="mpRow">${a.pivot.map((v,k)=>num("p"+k,v)).join("")}</div>`:""}
    <p class="m">${a.members.map(i=>esc(P(LIVE.ID(u,i))?.def.name||i)).join(" · ")}</p></div>`:""}
    </details>
    <div class="hd">경로 · ${ps.length}점 <select id="mpMode" aria-label="보간">${option("smooth","부드럽게",program.mode==="smooth")}${option("linear","등속",program.mode==="linear")}</select></div>
    <div class="p">${a && ps.length>1 ? `<p class="m">최대 속도는 ${esc(a.name)} 기준 · 배속 반영</p>` : ""}${ps.map((p,i)=>`<div class="mpRow" data-row="${i}"><button class="lk" data-mp="jump">${i===0?"시작":i===ps.length-1?"끝":"경유 "+i}</button>
    ${i?`<input type="number" min=".1" max="3600" step=".1" data-sec="${i}" aria-label="구간 ${i} 시간" value="${p.seconds}">초`:""}
    ${p.grip===undefined?"":p.grip===-1?"놓기":"집기 "+(p.grip+1)}${btn("replace","덮어쓰기")}${btn("delete","삭제")}</div><small class="m">${p.values.map((v,j)=>round(v)+unit(axes[j])).join(" · ")}${peak(i)}</small>`).join("")||"시작과 끝 두 자세만 있어도 재생됩니다."}</div>
    <div class="p m">미리보기용 범위입니다. 실장비 한계와 충돌은 확인하지 않습니다. 원본 형상은 바뀌지 않습니다.</div>`;
    cargo.bind();
    $("axisDetails").ontoggle=e=>{if(e.target.isConnected)expanded=e.target.open;};
    apply();
  }
  $("info").addEventListener("click",e=>{
    if(u&&program&&!saving&&e.target.dataset.cargo){
      pause();return cargo.action(e.target.dataset.cargo);
    }
    const b=e.target.closest("[data-mp]");
    if (!b || !u) return;
    const k=b.dataset.mp, ps=program.points,i=Number(b.closest("[data-row]")?.dataset.row);
    hand.clear();
    if(k==="fresh"&&!previous){
      pause();previous={program,dirty,fresh:true};
      program={...JSON.parse(JSON.stringify(program)),points:[]};
      time=0;hand.bind();return update();
    }
    if(k==="play")return play();
    pause();
    if(k==="pick"){picking=picking?null:{};if(picking)toast("이동 기준이 될 첫 점을 누르세요");else trace();return render();}
    if(picking)trace();
    picking=null;
    if(k==="cancelProposal" && previous) {
      resetGroups();
      ({program,dirty}=previous); previous=null;
      active=Math.max(0,program.axes.length-1);
      time=0;values=program.axes.map(()=>0);
      hand.bind();trace();return render();
    }
    if(k==="save")return save();
    if(k==="add")return addAxis();
    if(k==="remove")return removeAxis();
    if(k==="axis"){active=Number(b.dataset.index);trace();return render();}
    if(k==="home"){values=program.axes.map(()=>0);time=0;return render();}
    if(k==="jump"){seek(ps.slice(1,i+1).reduce((v,p)=>v+p.seconds,0));return render();}
    if(k==="record"){ps.push({values:[...values],seconds:2});time=duration();}
    if(k==="delete"){ps.splice(i,1);discardSamples(ps[i]);}
    if(k==="replace"){ps[i].values=[...values];discardSamples(ps[i]);discardSamples(ps[i+1]);}
    update();
  });
  $("info").addEventListener("input",e=>{
    const t=e.target;
    if (!u||!panel()?.contains(t)) return;
    if(t.type==="range")hand.clear();
    if(t.id==="mpTime"){pause();seek(+t.value);}
    if(t.dataset.jog!==undefined){pause();values[+t.dataset.jog]=+t.value;apply();}
  });
  $("info").addEventListener("change",e=>{
    const t=e.target,d=t.dataset;
    if(!u||!panel()?.contains(t)||t.type==="range")return;
    hand.clear();
    if(cargo.change(t))return render();
    if(t.id==="mpSpeed"){speed=+t.value;return render();}
    if(t.id==="mpRepeat"){repeat=t.checked;return;}
    const a=current(),v=t.valueAsNumber;
    const reject=msg=>{toast(msg);render();};
    if(t.type==="number" && (!Number.isFinite(v)||Math.abs(v)>1e7))return reject("숫자를 확인하세요");
    pause();
    if(d.value!==undefined){
      const i=+d.value,j=program.axes[i];
      if(v<j.min||v>j.max)return reject("가동 범위를 벗어납니다");
      values[i]=v;return apply();
    }
    if(d.sec!==undefined){
      if(v<.1||v>3600)return reject("구간 시간은 0.1~3600초입니다");
      program.points[+d.sec].seconds=v;
    }
    if(t.id==="mpName")a.name=t.value.trim()||a.name;
    if(t.id==="mpMode"){program.mode=t.value;seek(time);}
    if(t.id==="mpParent")a.parent=+t.value;
    if(t.id==="mpDir"&&+t.value>=0)a.dir=[0,1,2].map(k=>+(k===+t.value));
    if(t.id==="mpKind"){
      if(program.points.length)return reject("기록한 경로가 있어 축 단위를 바꿀 수 없습니다");
      a.kind=t.value;values[active]=0;
    }
    if(d.param?.startsWith("p"))a.pivot[+d.param[1]]=v;
    if(["min","max"].includes(d.param)){
      const {min,max}={...a,[d.param]:v};
      if(min>=max || [0,values[active],...program.points.flatMap(p=>(p.samples||[p.values]).map(q=>q[active]))].some(x=>x<min||x>max))
        return reject("원점, 현재 위치, 기록한 점을 모두 포함해야 합니다");
      a[d.param]=v;
    }
    if(["mpKind","mpDir","mpParent"].includes(t.id)||d.param?.startsWith("p"))rebind();
    update();
  });
  return {display:hand.display,enter,leave,pickPoint,pointMode:()=>!!picking};
}

