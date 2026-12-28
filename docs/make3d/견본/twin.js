// 트윈 화면 엔진: unit.glb + twin.json 을 읽어 그리고 움직인다. three.js(전역 THREE) 필요. 단위 mm, 위 = +Z.
function parseGLB(buf) {
  const dv = new DataView(buf), n = dv.getUint32(12, true);
  return { j: JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, n))), o: 28 + n, buf };
}
function Twin(opt) {
  const T = THREE, D = opt.data, G = parseGLB(opt.glb), PI = Math.PI;
  const R = new T.WebGLRenderer({ canvas: opt.canvas, context: opt.context, antialias: true });
  R.shadowMap.enabled = true; R.shadowMap.type = T.PCFSoftShadowMap; R.toneMapping = T.ACESFilmicToneMapping; R.toneMappingExposure = 1.0;
  const S = new T.Scene(), cam = new T.PerspectiveCamera(30, 1, 20, 14000); cam.up.set(0, 0, 1);

  // 반사 환경: 작업장 천장등과 창을 셰이더 식으로 직접 만든다(그림 파일이나 추가 렌더가 필요 없다). 거칠수록 경계가 퍼진다.
  const ENV = `
  float band(float x,float c,float w,float s){return smoothstep(c-w-s,c-w+s,x)*(1.-smoothstep(c+w-s,c+w+s,x));}
  vec3 envL(vec3 d,float r){ float s=.05+r*.75, k=1./(1.+r*1.5);
    vec3 c=mix(vec3(.30,.31,.32),vec3(.80,.84,.88),smoothstep(-.25-r*.6,.35+r*.6,d.z));
    vec2 p=d.xy/max(d.z,.12); float up=smoothstep(.02,.3+r*.3,d.z);
    c+=vec3(1.,.98,.95)*3.6*k*up*(band(p.y,-.75,.17,s)+band(p.y,.55,.17,s))*band(p.x,0.,2.4,.4+s);
    c+=vec3(.92,.97,1.)*1.1*k*band(d.z,.12,.2,.08+r*.4)*band(atan(d.y,d.x),-2.5,.42,.12+r*.6);
    c+=vec3(1.,.97,.92)*.7*k*band(d.z,.15,.25,.08+r*.4)*band(atan(d.y,d.x),.7,.5,.12+r*.6);
    return c; }
  `;
  const lit3 = m => { m.onBeforeCompile = sh => {
    sh.fragmentShader = sh.fragmentShader.replace("#include <common>", "#include <common>\n" + ENV).replace("#include <lights_fragment_maps>", `#include <lights_fragment_maps>
      { vec3 Nw=inverseTransformDirection(geometryNormal,viewMatrix), Rw=inverseTransformDirection(reflect(-geometryViewDir,geometryNormal),viewMatrix);
        iblIrradiance += envL(Nw,1.)*.60; radiance += envL(normalize(mix(Rw,Nw,material.roughness*material.roughness)),material.roughness); }`); };
    m.customProgramCacheKey = () => "env1"; return m; };
  const sun = new T.DirectionalLight("#fff3e4", 2.5); sun.position.set(-900, -1500, 3000); sun.target.position.set(600, 0, 500); sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048); const sc = sun.shadow.camera; sc.left = sc.bottom = -1150; sc.right = sc.top = 1150; sc.near = 500; sc.far = 5200; sun.shadow.bias = -.0006; sun.shadow.normalBias = 1.2; sun.shadow.radius = 3;
  S.add(sun, sun.target, new T.HemisphereLight("#ffffff", "#8a9096", .15));
  const floor = new T.Mesh(new T.CircleGeometry(5200, 64), lit3(new T.MeshStandardMaterial({ color: "#c9cfd4", roughness: .95, metalness: 0 }))); floor.position.set(600, 0, -.5); floor.receiveShadow = true; S.add(floor);
  function theme(bg, fl) { S.background = new T.Color(bg); S.fog = new T.Fog(bg, 3800, 6800); floor.material.color.set(fl); }
  theme("#e4e8eb", "#c4cad0");

  // 재질
  const mats = {}; for (const m of G.j.materials) { const p = m.pbrMetallicRoughness, c = p.baseColorFactor;
    mats[m.name] = { color: new T.Color().setRGB(c[0], c[1], c[2], T.SRGBColorSpace), metalness: p.metallicFactor, roughness: p.roughnessFactor, a: c[3] }; }
  const mk = (n, over = {}) => { const m = mats[n]; return lit3(new T.MeshStandardMaterial(Object.assign({ color: m.color, metalness: m.metalness, roughness: m.roughness }, m.a < 1 ? { transparent: true, opacity: .17, roughness: .04, depthWrite: false, side: T.DoubleSide, } : {}, over))); };
  // 형상
  const attr = i => { const a = G.j.accessors[i], v = G.j.bufferViews[a.bufferView], A = { 5126: Float32Array, 5123: Uint16Array, 5125: Uint32Array }[a.componentType], k = a.type === "VEC3" ? 3 : 1;
    return new T.BufferAttribute(new A(G.buf.slice(G.o + v.byteOffset, G.o + v.byteOffset + a.count * k * A.BYTES_PER_ELEMENT)), k); };
  const node = {}; G.j.nodes.forEach(n => node[n.name] = n);
  const parts = {}, root = new T.Group(); S.add(root); const pickables = [];
  for (const p of D.parts) {
    const pr = G.j.meshes[node[p.nodes[0]].mesh].primitives[0], g = new T.BufferGeometry();
    g.setAttribute("position", attr(pr.attributes.POSITION)); g.setAttribute("normal", attr(pr.attributes.NORMAL)); g.setIndex(attr(pr.indices)); g.computeBoundingSphere();
    const over = p.no === 4 ? { color: new T.Color("#e9ebec"), metalness: .25, roughness: .42 } : p.mat === "alu" ? { roughness: .36 } : {};
    const m = mk(p.mat, over), clear = mats[p.mat].a < 1, M = p.nodes.map(n => new T.Matrix4().fromArray(node[n].matrix || new T.Matrix4().elements));
    let o; if (p.nodes.length > 1) { o = new T.InstancedMesh(g, m, M.length); M.forEach((x, i) => o.setMatrixAt(i, x)); o.frustumCulled = false; }
    else { o = new T.Mesh(g, m); M[0].decompose(o.position, o.quaternion, o.scale); }
    o.castShadow = !clear; o.receiveShadow = !clear; if (clear) o.renderOrder = 5; o.userData.p = p;
    const h = new T.Group(); h.add(o); root.add(h); pickables.push(o);
    parts[p.id] = { p, o, h, m, clear, base: m.color.clone(), bm: m.metalness, br: m.roughness, bo: m.opacity, pos: o.position.clone(), q: o.quaternion.clone() };
  }
  const by = f => Object.values(parts).filter(f), rot = by(x => x.p.motion && x.p.motion.type === "rotate"), cy1 = by(x => x.p.motion && x.p.motion.by === "CY1"), cy2 = by(x => x.p.motion && x.p.motion.by === "CY2"), tray = by(x => x.p.motion && x.p.motion.by === "TRAY");
  // 도는 것이 보이도록 롤러에 표시선, 벨트에 표시점
  const markM = lit3(new T.MeshStandardMaterial({ color: "#2b3138", roughness: .7 }));
  rot.filter(x => x.p.id.startsWith("roller_")).forEach(x => { for (let k = 0; k < 2; k++) { const b = new T.Mesh(new T.BoxGeometry(3.5, 340, .5), markM); const r = new T.Group(); r.add(b); b.position.set(0, -25, 25.1); r.rotation.y = k * PI; x.o.add(r); } });
  const beltM = lit3(new T.MeshStandardMaterial({ color: "#f3f4f1", roughness: .6 })), bm = [0, 1, 2].map(() => { const b = new T.Mesh(new T.BoxGeometry(1.2, 17, 9), beltM); root.add(b); return b; });
  const bz0 = 480, bz1 = 775, br = 32.4, bl = 2 * (bz1 - bz0) + 2 * PI * br;
  const beltAt = (b, s) => { s = ((s % bl) + bl) % bl; const L = bz1 - bz0; let x, z, a; if (s < L) { x = -br; z = bz0 + s; a = 0; } else if (s < L + PI * br) { a = (s - L) / br; x = -br * Math.cos(a); z = bz1 + br * Math.sin(a); } else if (s < 2 * L + PI * br) { x = br; z = bz1 - (s - L - PI * br); a = PI; } else { a = PI + (s - 2 * L - PI * br) / br; x = -br * Math.cos(a); z = bz0 + br * Math.sin(a); } b.position.set(600 + x, 285, z); b.rotation.y = a; };

  // ---- 움직임과 가짜 신호 ----
  const C = D.cycle, st = { t: 3.2, fault: null, spin: 0, belt: 0, v: {}, hist: {}, cyc: 0, clock: 0, phase: "이송", alarm: false }, N = s => (Math.sin(st.clock * 7.3 + s) + Math.sin(st.clock * 3.1 + s * 2.7) + (Math.random() - .5)) / 2.5;
  for (const k in D.tags) st.hist[k] = [];
  const ease = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x);
  function pose(t, f) {           // 한 주기 안의 시각 t → 자세
    const v = C.speed_mm_s, tA = (C.tray_stop - C.tray_start) / v, tR = tA + C.hold_s, tE = tR + (C.tray_end - C.tray_stop) / v;
    const o = { x: 0, y: 0, yaw: 0, s: 0, p: 0, run: 1, fade: 1, end: tE, phase: "이송", al: false };
    if (f === "jam") { const tj = 2.35; o.x = Math.min(t, tj) * v; const k = ease((t - tj + .5) / .5); o.yaw = -.05 * k; o.y = 5 * k; o.s = 30 * ease((t - C.stopper_up_at) / .35); o.run = t < tj ? 1 : t < 6.5 ? .75 : 0; o.al = t > tj + .6; o.phase = o.al ? (o.run ? "걸림: 전류 상승" : "과전류 정지") : "이송"; o.end = 11; o.fade = ease(t / .5); return o; }
    if (f === "slow") { const over = 46; o.x = Math.min(t * v, C.tray_stop + over); const ts = tA - .35; o.s = 3.5 * ease((t - ts) / 1.45); o.run = o.x < C.tray_stop + over ? 1 : 0; o.al = t > tA; o.phase = o.al ? "정지 위치 지나침" : "이송"; o.end = tA + 6; o.fade = ease(t / .5); return o; }
    o.s = 30 * (ease((t - C.stopper_up_at) / .35) - ease((t - tR + .4) / .35));
    o.p = 50 * (ease((t - tA - .2) / .45) - ease((t - tA - 1.15) / .4)); const pushed = ease((t - tA - .55) / .12) * 4;
    if (t < tA) o.x = C.tray_start + v * t; else if (t < tR) { o.x = C.tray_stop; o.run = 0; o.phase = o.p > 1 ? "정렬" : "정지"; } else { o.x = C.tray_stop + v * (t - tR); o.phase = "배출"; }
    o.y = pushed; if (f === "skew") { const k = ease((o.x + 60) / 420); o.yaw = .05 * k * (1 - .6 * pushed / 4); o.y = -7.5 * k + pushed * .6; o.al = o.x > 240; if (o.al) o.phase = "치우침 큼"; }
    o.fade = Math.min(ease(t / .5), 1 - ease((t - tE + .5) / .5)); return o;
  }
  function values(o, f) {
    const x0 = o.x, x1 = o.x + 360, on = x => x > x0 && x < x1 ? 1 : 0, F = f && D.faults.find(q => q.id === f), ou = F ? F.out : {};
    const jam = f === "jam" && o.al;
    return { M1_RPM: o.run ? (jam ? 29 + N(1) * 1.2 : 38.2 + N(1) * .5) : 0, M1_A: o.run ? (jam ? .82 + N(2) * .03 : .44 + N(2) * .025) : .02, PH1: on(150), PH2: on(800), PH3: on(1050), BRG04_V: o.run ? (ou.BRG04_V && o.x > 0 ? 4.6 + N(3) * .5 : 1.05 + N(3) * .16) : .1 };
  }
  const cycVal = f => ({ CY1_T: f === "slow" ? 1.45 : .34 + (Math.random() - .5) * .05, CY2_T: .45 + (Math.random() - .5) * .06, LD1: f === "skew" ? -4.8 + (Math.random() - .5) * .5 : (Math.random() - .5) * .7 });
  const push = (k, v, n) => { const h = st.hist[k]; h.push(v); if (h.length > n) h.shift(); };
  let last = 0;
  function record() { for (const k in st.v) if (D.tags[k].per === "초") push(k, st.v[k], 120); }
  // 지난 이력 채우기: 정상 운전 60초, 24회
  (() => { let t = 0; for (let i = 0; i < 120; i++) { st.clock = i * .5; const o = pose(t, null); Object.assign(st.v, values(o, null)); record(); t += .5; if (t > o.end) t = 0; } for (let i = 0; i < 24; i++) { const c = cycVal(null); for (const k in c) { push(k, c[k], 24); st.v[k] = c[k]; } } })();
  let done = {};
  function setFault(f) { st.fault = f || null; st.t = f ? .9 : 3.2; done = {}; st.alarm = false; paint(); }
  const Y = new T.Vector3(0, 1, 0), Zv = new T.Vector3(0, 0, 1), qa = new T.Quaternion(), tc = new T.Vector3(650, -2, 800);
  function step(dt) {
    st.clock += dt; st.t += dt; let o = pose(st.t, st.fault); if (st.t > o.end) { st.t = 0; done = {}; st.cyc++; o = pose(0, st.fault); }
    const c = cycVal(st.fault), once = (k, w) => { if (w && !done[k]) { done[k] = 1; push(k, c[k], 24); st.v[k] = c[k]; } };
    once("CY1_T", st.fault === "slow" ? o.s > 3 : o.s > 29); once("CY2_T", o.p > 49); once("LD1", o.x > 235);
    Object.assign(st.v, values(o, st.fault)); if (st.clock - last > .5) { last = st.clock; record(); }
    const w = C.speed_mm_s / 25 * o.run; st.spin += w * dt; st.belt += C.speed_mm_s * 1.22 * o.run * dt;
    for (const x of rot) x.o.quaternion.copy(x.q).multiply(qa.setFromAxisAngle(Y, st.spin));
    const sk = st.fault === "skew" ? .018 : 0; for (const id of ["roller_04"]) { if (!parts[id]) continue; const h = parts[id].h; h.rotation.z = sk; h.position.set(400 - 400 * Math.cos(sk), -400 * Math.sin(sk), 0); }
    bm.forEach((b, i) => beltAt(b, st.belt + i * bl / 3));
    for (const x of cy1) x.h.position.z = o.s; for (const x of cy2) x.h.position.y = o.p;
    for (const x of tray) { const h = x.h; h.rotation.z = o.yaw; const cx = 650, dx = o.x - 470; h.position.set(cx - cx * Math.cos(o.yaw) - 2 * Math.sin(o.yaw) + dx, -2 + 2 * Math.cos(o.yaw) - cx * Math.sin(o.yaw) + o.y, 0); h.visible = o.fade > .01; x.m.transparent = o.fade < .99; x.m.opacity = o.fade; x.o.castShadow = o.fade > .6; }
    st.phase = o.phase; const al = o.al; if (al !== st.alarm) { st.alarm = al; paint(); }
    const lit = al ? "lamp_red" : o.run ? "lamp_green" : "lamp_amber";
    for (const id of ["lamp_red", "lamp_amber", "lamp_green"]) { const L = parts[id]; if (!L) continue; L.m.emissive.copy(L.base); L.m.emissiveIntensity = id === lit ? (al ? 1.2 + Math.sin(st.clock * 7) : 1.5) : .02; }
    if (al) { const k = .45 + .35 * Math.sin(st.clock * 5); for (const x of hot) x.m.emissiveIntensity = k; }
  }
  // ---- 색: 이상·선택·추론 표시 ----
  let hot = [], infer = false, sel = null; const RED = new T.Color("#d92d20"), ORG = new T.Color("#e4791f"), GRY = new T.Color("#d5d9dc"), BLU = new T.Color("#1769d6");
  function paint() {
    const F = st.alarm && st.fault && D.faults.find(q => q.id === st.fault); hot = F ? F.parts.map(i => parts[i]).filter(Boolean) : [];
    for (const id in parts) { const x = parts[id], m = x.m; if (id.startsWith("lamp_") && !infer) { m.color.copy(x.base); continue; }
      m.color.copy(x.base); m.metalness = x.bm; m.roughness = x.br; m.emissive.set(0); m.emissiveIntensity = 1;
      if (infer) { const i = x.p.basis === "추론"; m.color.copy(i ? ORG : GRY); m.metalness = 0; m.roughness = .6; if (x.clear) m.opacity = i ? .3 : .15; } else if (x.clear) m.opacity = x.bo;
      if (hot.includes(x)) { m.color.copy(RED); m.metalness = .1; m.emissive.copy(RED); m.emissiveIntensity = .5; }
      else if (sel === id) { m.emissive.copy(BLU); m.emissiveIntensity = x.clear ? .3 : .55; } }
  }
  // ---- 시점 ----
  const V = { th: -2.18, ph: 1.13, r: 2780, c: new T.Vector3(630, -20, 640) }, V0 = { th: V.th, ph: V.ph, r: V.r, c: V.c.clone() }; let goal = null;
  const place = () => { cam.position.set(V.c.x + V.r * Math.sin(V.ph) * Math.cos(V.th), V.c.y + V.r * Math.sin(V.ph) * Math.sin(V.th), Math.max(30, V.c.z + V.r * Math.cos(V.ph))); cam.lookAt(V.c); };
  const fit = () => V0.r * Math.max(1, 1.28 / cam.aspect);
  const look = (g, now) => { goal = Object.assign({ th: V.th, ph: V.ph, r: V.r, c: V.c.clone() }, g); if (now) { Object.assign(V, { th: goal.th, ph: goal.ph, r: goal.r }); V.c.copy(goal.c); goal = null; } };
  const orbit = (dx, dy) => { goal = null; V.th -= dx * .006; V.ph = Math.min(1.6, Math.max(.12, V.ph - dy * .006)); };
  const zoom = k => { goal = null; V.r = Math.min(6500, Math.max(220, V.r * k)); };
  const panBy = (dx, dy) => { goal = null; const k = V.r * .00055, r = new T.Vector3().setFromMatrixColumn(cam.matrixWorld, 0), u = new T.Vector3().setFromMatrixColumn(cam.matrixWorld, 1); V.c.addScaledVector(r, -dx * k).addScaledVector(u, dy * k); V.c.z = Math.max(0, V.c.z); };
  const ray = new T.Raycaster(); let coverHidden = false;
  function pick(nx, ny) { ray.setFromCamera(new T.Vector2(nx, ny), cam); const h = ray.intersectObjects(pickables.filter(o => o.parent.visible && !parts[o.userData.p.id].clear), false); return h.length ? h[0].object.userData.p.id : null; }
  function center(id) { const x = parts[id], b = new T.Box3().setFromObject(x.o); return { c: b.getCenter(new T.Vector3()), r: Math.max(700, b.getSize(new T.Vector3()).length() * 2.6) }; }
  let n = 0;
  function frame(dt) {
    step(Math.min(dt, .1));
    if (goal) { const k = 1 - Math.exp(-dt * 5); V.th += (goal.th - V.th) * k; V.ph += (goal.ph - V.ph) * k; V.r += (goal.r - V.r) * k; V.c.lerp(goal.c, k); if (Math.abs(goal.r - V.r) < 1 && V.c.distanceTo(goal.c) < 1) goal = null; }
    place(); R.shadowMap.autoUpdate = false; if (n++ % 2 === 0) R.shadowMap.needsUpdate = true; R.render(S, cam);
  }
  function size(w, h, d) { R.setPixelRatio(d); R.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); }
  setFault(null);
  return { frame, step, size, setFault, theme, pick, center, look, orbit, zoom, panBy, st, parts, view: V, home: now => look({ th: V0.th, ph: V0.ph, r: fit(), c: V0.c.clone() }, now), R, S, cam,
    infer: b => { infer = b; paint(); }, select: id => { sel = id; paint(); }, cover: b => { coverHidden = !b; for (const id in parts) if (/^cover_(front|back|top|side|handle|hinge|hinge_screw|catch|screw)$/.test(id)) parts[id].h.visible = b; } };
}
if (typeof module !== "undefined") module.exports = { Twin, parseGLB };
