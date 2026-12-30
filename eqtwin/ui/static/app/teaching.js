// Joint suggestions use part motion, human overrides and shared cylinder centres.
function createTeaching({S, P, moOf, axAt, toM, esc, toast, goStep}) {
  const names = {j1:"J1 · 어깨", j2:"J2 · 팔꿈치", y:"Y · 이송", x:"X · 이송", z:"Z · 승강", r:"R · 손목"};
  const kind = k => ["j1","j2","r"].includes(k) ? "rot" : "lin";
  const axis = k => kind(k)==="rot" ? "z" : k;
  function guess(p) {
    const m=moOf(p.id), n=p.def.name.replace(/\s/g,"");
    if (m.role) return m.role;
    if (m.me && !m.k) return "fixed";
    if (/도어|점검문|전면문|출입문|커버프레임/.test(n)) return "fixed";
    if (m.k==="rot" && m.ax==="z") {
      if (/(제?1(수평)?(회전)?(암|팔)|어깨)/.test(n)) return "j1";
      if (/(제?2(수평)?(회전)?(암|팔)|팔꿈치)/.test(n)) return "j2";
      if (/손목/.test(n)) return "r";
    }
    if (m.k==="lin") return m.ax;
    return "fixed";
  }
  const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
  const centers=p=>(p?.def.cyl||[]).filter(c=>Math.abs(c.d[2])>.999)
    .map(c=>toM(new THREE.Vector3(...c.p).add(new THREE.Vector3(...p.ed.d))));
  function infer() {
    const groups={}, roles=new Map();
    const list=S.parts.filter(p=>!p.ed.off && !p.todo);
    for (const p of list) roles.set(p.id,guess(p));
    const has=k=>[...roles.values()].includes(k);
    const robot=has("j1") && has("j2"), wrist=has("r");
    for (const p of list) {
      const m=moOf(p.id), n=p.def.name.replace(/\s/g,"");
      let k=roles.get(p.id);
      if (!m.role && !m.me) {
        if (/흡착패드|흡착핸드|선단공구|그리퍼|집기부/.test(n) && (wrist||has("z"))) k=wrist?"r":"z";
        if (robot && /제2관절구동|수직축안내|수직축구동묶음외부/.test(n)) k="j2";
        if (!robot && has("x") && has("y")) {
          if (/X축(직선안내|끝단|구동모터|동력전달)|케이블캐리어/.test(n)) k="y";
          if (/Z축(직선안내|구동모터|동력전달|끝단)/.test(n)) k="x";
        }
      }
      if (!Object.hasOwn(names,k)) continue;
      (groups[k] ||= []).push(p);
    }
    for (const [k,parts] of Object.entries(groups)) parts.sort((a,b)=>rank(b)-rank(a));
    function rank(p) {
      const m=moOf(p.id);
      return (m.at?8:0)+(m.role?4:0)+(p.def.mv?2:0)+(/손목|수직이동축|승강부재|캐리지|갠트리빔/.test(p.def.name.replace(/\s/g,""))?1:0);
    }
    const pivots={}, errors=[];
    if (robot) {
      const a=groups.j1[0], b=groups.j2[0], first=centers(a), second=centers(b);
      const matches=first.flatMap(x=>second.map(y=>({x,y,d:distance(x,y)}))).sort((l,r)=>l.d-r.d);
      const joint=moOf(b.id).at || (matches[0]?.d<=2 ? matches[0].y : null);
      if (joint) {
        pivots.j2=joint;
        pivots.j1=moOf(a.id).at || first.filter(x=>distance(x,joint)>2).sort((x,y)=>distance(y,joint)-distance(x,joint))[0];
      }
      if (!pivots.j1 || !pivots.j2) errors.push("두 팔의 공통 중심을 찾지 못했습니다. 축 놓기로 어깨와 팔꿈치 중심을 지정하세요.");
      if (groups.x || groups.y) errors.push("수평 회전축과 XY 이송축이 함께 있습니다. 이번에 움직이지 않을 부품은 제외하세요.");
    } else if (groups.j1 || groups.j2) errors.push("어깨와 팔꿈치 역할을 모두 지정하세요.");
    const order=(robot?["j1","j2","z","r"]:["y","x","z","r"]).filter(k=>groups[k]);
    const axes=order.map((k,i)=>{
      const p=groups[k][0], m=moOf(p.id), rot=kind(k)==="rot", limit=rot?180:100;
      if(m.dir && Math.abs(m.dir["xyz".indexOf(axis(k))]-1)>.001 && Math.abs(m.dir["xyz".indexOf(axis(k))]+1)>.001)
        errors.push("비스듬한 축은 동작 페이지에서 직접 설정하세요.");
      return {name:names[k],kind:kind(k),parent:i-1,dir:[...("xyz")].map(x=>+(x===axis(k))),
        pivot:pivots[k]||axAt(p,m),members:groups[k].map(q=>q.def.pid),min:-limit,max:limit};
    });
    return {groups,axes,order,errors,robot};
  }
  function propose(model, pts) {
    const {axes,order,errors,robot}=model;
    if(errors.length)throw Error(errors[0]);
    if(!axes.length)throw Error("움직일 부품을 선택해 역할을 지정하세요.");
    if(pts.length===1)throw Error("첫 점은 공구의 현재 위치입니다. 목표점을 하나 더 찍어 주세요.");
    const zero=axes.map(()=>0),points=[{values:zero,seconds:1}];
    const round=x=>Math.round(x*1000)/1000;
    const add=q=>{
      if(!q.every(Number.isFinite))throw Error("축 위치를 확인하세요.");
      points.push({values:q.map(round),seconds:2});
    };
    if (!pts.length) {
      for(let j=0;j<axes.length;j++) add(axes.map((a,i)=>i===j?(a.kind==="rot"?12:20):0));
      add(zero);
    } else {
      const origin=pts[0];
      if (pts.some(p=>p.length!==3 || !p.every(Number.isFinite))) throw Error("동작점 좌표를 확인하세요.");
      axes.at(-1).toolPoint=[...origin];
      const angle=(a,b)=>Math.atan2(b[1]-a[1],b[0]-a[0]);
      const wrap=x=>Math.atan2(Math.sin(x),Math.cos(x));
      const deg=x=>x*180/Math.PI;
      for(let j=1;j<pts.length;j++){
        const end=pts[j],q=[...zero];
        for(let n=0;n<3;n++){
          if(robot && n<2)continue;
          const i=order.indexOf("xyz"[n]),delta=(end[n]-origin[n])*S.k;
          if(i<0 && Math.abs(delta)>.1)throw Error((j+1)+"번 점에 필요한 "+"XYZ"[n]+"축이 없습니다.");
          if(i>=0)q[i]=delta;
        }
        if(robot){
          const a=axes[0].pivot,b=axes[1].pivot,L=distance(a,b),M=distance(b,origin),D=distance(a,end);
          if(Math.min(L,M)<.01)throw Error("관절 중심과 첫 공구점을 구분해 주세요.");
          const c=(D*D-L*L-M*M)/(2*L*M);
          if(Math.abs(c)>1+1e-8)throw Error((j+1)+"번 점은 두 팔의 도달 범위 밖입니다.");
          const alpha=angle(a,b),beta=wrap(angle(b,origin)-alpha);
          const elbow=(beta<0?-1:1)*Math.acos(Math.max(-1,Math.min(1,c)));
          const shoulder=angle(a,end)-Math.atan2(M*Math.sin(elbow),L+M*Math.cos(elbow));
          q[0]=deg(wrap(shoulder-alpha));q[1]=deg(wrap(elbow-beta));
          if(Math.abs(q[0]-points.at(-1).values[0])>180 || Math.abs(q[1]-points.at(-1).values[1])>180)
            throw Error((j+1)+"번 점까지 회전이 너무 큽니다. 경유점을 조정하세요.");
        }
        add(q);
      }
    }
    axes.forEach((a,i)=>{
      if(a.kind==="lin"){
        const v=points.map(p=>p.values[i]);
        a.min=Math.min(a.min,Math.floor(Math.min(...v)));a.max=Math.max(a.max,Math.ceil(Math.max(...v)));
      }
    });
    return {axes,points,mode:"smooth"};
  }
  function panel(){
    const m=infer(),selected=P(S.sel),pts=S.g3.filter(x=>x.k==="pt");
    const role=p=>Object.keys(m.groups).find(k=>m.groups[k].includes(p));
    const chosen=selected && moOf(selected.id).role;
    const label=selected&&!chosen?(names[role(selected)]||"제외"):"";
    const rows=m.order.map((k,i)=>{
      const a=m.axes[i];
      return `<details><summary>${esc(a.name)} · ${a.members.length}개 ${i?"← "+esc(m.axes[i-1].name):""}</summary>
        <div class="m">${a.kind==="rot"?"중심 "+a.pivot.map(x=>Math.round(x*10)/10).join(", ")+" mm":axis(k).toUpperCase()+"축 이동"}</div>
        ${m.groups[k].map(p=>`<button class="lk" data-id="${esc(p.id)}">${esc(p.def.name)}</button>`).join(" · ")}</details>`;
    }).join("");
    return `<div class="hd">구동부와 동작점</div><div class="p teaching">
      ${selected?`<label>${esc(selected.def.name)} <select id="teachRole" aria-label="구동 역할">
        ${Object.entries({auto:label?"자동 · "+label:"자동",fixed:"제외",...names}).map(([k,n])=>`<option value="${k}" ${(chosen||"auto")===k?"selected":""}>${esc(n)}</option>`).join("")}</select></label>`:"<p>부품을 누르면 구동 역할을 바꿀 수 있습니다.</p>"}
      ${rows}
      <p class="m">${esc(m.errors[0]||"축 이름을 펼쳐 중심과 연결 부품을 확인하세요.")}</p>
      <p>점 ${pts.length}개 · 공구의 현재 위치 → 목표점 순서로 찍으세요. 화살표는 제외합니다.</p>
      <button class="btn" data-t3="pt">점 찍기</button>
      <button class="btn main" id="teachSend">${pts.length?"경로 제안 보기":"시험 동작 제안"}</button>
      <p class="m">${pts.length?"공구의 첫 점을 기준으로 계산합니다.":"점이 없으면 축별로 12° 또는 20 mm 움직입니다."} 시연용 범위이며 간섭은 검사하지 않습니다.</p>
      </div>`;
  }
  document.getElementById("info").addEventListener("click",e=>{
    if(e.target.id!=="teachSend" || S.busy)return;
    try{
      const pts=S.g3.filter(x=>x.k==="pt").map(x=>x.a);
      const draft=propose(infer(),pts);
      S.u.teachPreview={rev:S.u.rev,program:draft};
      goStep(7);
    }catch(err){toast(err.message);}
  });
  function display(p) {
    const m=moOf(p.id);
    if(S.step!==5 || !S.u?.live || !S.parts.length)return m;
    const model=infer(),a=model.axes.find(j=>j.members.includes(p.def.pid));
    if(!a || model.errors.length) return m;
    return {...m,k:a.kind,ax:"xyz"[a.dir.indexOf(1)],dir:a.dir,at:a.pivot};
  }
  return {panel,infer,propose,display};
}

