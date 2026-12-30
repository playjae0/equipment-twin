// 설비 3D 화면. 확정한 시안 v4(docs/make3d/명세)를 옮긴 것이다. live가 있는 설비와 자료는 서버에 저장되고 사내 모델이 만든다. 없는 것은 예시다.
const startApp = () => {
"use strict";
const $ = id => document.getElementById(id), T = THREE, V3 = (x = 0, y = 0, z = 0) => new T.Vector3(x, y, z);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const calm = matchMedia("(prefers-reduced-motion:reduce)").matches, wait = ms => new Promise(r => setTimeout(r, calm ? Math.min(ms, 5) : ms));
const has = c => { const x = c.charCodeAt(c.length - 1) - 0xac00; return x >= 0 && x < 11172 && x % 28 > 0; }, J = (w, a, b) => w + (has(w) ? a : b);
const U = MODEL.units, L = MODEL.layouts, F = MODEL.files, B = MODEL.lib, DEF = id => MODEL.parts.find(p => p.id === id); let un = 0;
const S = { tab: "units", dir: "", q: "", sort: null, row: null, ren: null, u: null, step: 1, lay: null, dim: "2d", h: 0, slot: null, pick: false, tool: "", parts: [], more: [], msgs: [], undo: [], k: 1, cut: { ax: "", at: .5 }, mark: false, mix: "both", df: null, run: 0, busy: false, from: null, view: "iso", tok: [], pts: [], g3: [], g0: null, t3: "", dv: {} };
{ let v = null; Object.defineProperty(S, "sel", { get: () => v, set: x => { v = x; S.more = []; } }); }
const picked = () => S.sel ? [S.sel, ...S.more] : [], P = id => S.parts.find(p => p.id === id), ed0 = () => ({ s: 1, t: 1, d: [0, 0, 0], v: 1, col: null, op: 1, off: false });
const SRC = { draw: "도면", buy: "구매품", guess: "추론", pic: "그림" }, SOON = "아직 준비 중인 기능입니다", EXM = ' <span class="m">예시</span>';
const now = () => { const d = new Date(), z = n => String(n).padStart(2, "0"); return `${z(d.getMonth() + 1)}-${z(d.getDate())} ${z(d.getHours())}:${z(d.getMinutes())}`; };
const EXT = n => (n.match(/\.(\w+)$/) || [, ""])[1].toLowerCase(), KIND = n => ({ dwg: "도면", dxf: "도면", pdf: "PDF", stp: "STEP", step: "STEP", pptx: "PPT", png: "사진과 그림", jpg: "사진과 그림", jpeg: "사진과 그림" }[EXT(n)] || "");
const fl = u => u.files.map(i => F[i]).filter(Boolean), cad = u => fl(u).some(f => KIND(f.n) === "도면" && f.pv[0] === "sheet"), sheet = u => cad(u) || fl(u).some(f => KIND(f.n) === "PDF");
const useOf = i => [...U.filter(u => u.files.includes(i)), ...L.filter(l => l.file === i)].map(u => u.name);

/* ---------- 3D ---------- */
const LK = .25, LR = new T.Group(); LR.scale.setScalar(LK); // 레이아웃은 mm를 1/4로 줄여 그린다
let R, scene, cam, oc, sun, grid, root, DL4, hatch, SZ = 700, plane = new T.Plane(V3(1), 0), dirty = true, gl = true, C = {};
const orb = { th: -.95, ph: 1.08, r: 1400, c: V3(0, 0, 60) }, M3 = new Map();
const css = n => { const d = document.createElement("i"); d.style.color = `var(${n})`; document.body.append(d); const c = getComputedStyle(d).color; d.remove(); const m = c.match(/[\d.]+/g); return m && !/var|light/.test(c) ? new T.Color().setRGB(m[0] / 255, m[1] / 255, m[2] / 255, T.SRGBColorSpace) : new T.Color({ "--stage": "#e6e9eb", "--acc": "#1d5bbf", "--ink": "#1a1e22", "--bg": "#ffffff" }[n]); };
const pal = () => { C = { stage: css("--stage"), ink: css("--ink"), acc: css("--acc") }; if (gl) { scene.background = C.stage; grid.material.color.copy(C.ink); paint(); } };
function init3d() {
  try { R = new T.WebGLRenderer({ canvas: $("cv"), antialias: true, stencil: true, preserveDrawingBuffer: true, ...(window.__gl || {}) }); } catch { gl = false; }
  scene = new T.Scene(); cam = new T.PerspectiveCamera(28, 1, 10, 9000); oc = new T.OrthographicCamera(-1, 1, 1, -1, 1, 6000); root = new T.Group(); DL4 = new T.Group(); root.add(DL4); scene.add(root, LR);
  if (!gl) return;
  R.localClippingEnabled = true; R.shadowMap.enabled = true; R.shadowMap.type = T.PCFSoftShadowMap; R.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  scene.add(new T.HemisphereLight(0xffffff, 0x9a9fa5, 1.8)); const back = new T.DirectionalLight(0xffffff, .7); back.position.set(500, 500, 300); scene.add(back);
  sun = new T.DirectionalLight(0xffffff, 2.1); sun.position.set(-380, -620, 900); scene.add(sun.target); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 5; sun.shadow.bias = -.0004; sun.shadow.normalBias = 1.2;
  Object.assign(sun.shadow.camera, { left: -560, right: 560, top: 560, bottom: -560, near: 100, far: 2200 }); scene.add(sun);
  const gr = new T.Mesh(new T.PlaneGeometry(4000, 4000), new T.ShadowMaterial({ opacity: .2 })); gr.position.z = -.6; gr.receiveShadow = true;
  grid = new T.GridHelper(2400, 24); grid.geometry.deleteAttribute("color"); grid.material = new T.LineBasicMaterial({ transparent: true, opacity: .07, depthWrite: false }); grid.rotation.x = Math.PI / 2; grid.position.z = -.8; grid.add(gr); gr.rotation.x = -Math.PI / 2; gr.position.set(0, .2, 0); scene.add(grid);
  const n = 64, px = new Uint8Array(n * n * 4); for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) { const v = (x + y) % 32 < 3 ? 70 : 255; px.set([v, v, v, 255], (y * n + x) * 4); }
  hatch = new T.DataTexture(px, n, n); hatch.wrapS = hatch.wrapT = T.RepeatWrapping; hatch.repeat.set(70, 70); hatch.magFilter = T.LinearFilter; hatch.needsUpdate = true;
}
function mesh(p) { // 부품 하나: 움직임 묶음 > 고친 값 묶음 > 면, 모서리 선, 단면 뚜껑
  drop(p.id); const g = p.def.geo(p.ed.v || 1), mv = new T.Group(), G = new T.Group(); g.computeBoundingBox(); p.gb = g.boundingBox;
  const mat = new T.MeshStandardMaterial({ roughness: .55, metalness: .05, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, side: T.DoubleSide });
  const face = new T.Mesh(g, mat); face.castShadow = face.receiveShadow = true; face.userData.id = p.id; if (p.def.live) { mat.roughness = .5; mat.metalness = .15; }
  const line = new T.LineSegments(new T.EdgesGeometry(g, 28), new T.LineBasicMaterial({ transparent: true })), caps = new T.Group(), i = S.parts.indexOf(p) + 1;
  for (const [side, op] of [[T.BackSide, T.IncrementWrapStencilOp], [T.FrontSide, T.DecrementWrapStencilOp]]) {
    const s = new T.Mesh(g, new T.MeshBasicMaterial({ side, depthWrite: false, depthTest: false, colorWrite: false, stencilWrite: true, stencilFunc: T.AlwaysStencilFunc, stencilFail: op, stencilZFail: op, stencilZPass: op, clippingPlanes: [plane] })); s.renderOrder = i; caps.add(s);
  }
  const cap = new T.Mesh(new T.PlaneGeometry(1800, 1800), new T.MeshBasicMaterial({ map: hatch || null, side: T.DoubleSide, stencilWrite: true, stencilRef: 0, stencilFunc: T.NotEqualStencilFunc, stencilFail: T.ReplaceStencilOp, stencilZFail: T.ReplaceStencilOp, stencilZPass: T.ReplaceStencilOp }));
  cap.renderOrder = i + .5; cap.onAfterRender = r => r.clearStencil(); caps.visible = cap.visible = false;
  G.add(face, line, caps); mv.add(G); root.add(mv); scene.add(cap); M3.set(p.id, { mv, G, face, line, caps, cap }); setEd(p);
}
function span() { // 가장 긴 대각선(최소 700)
  SZ = S.lay ? (S.lay.aging?1750:S.lay.factory?7000:700) : Math.max(700, bounds(null, true).getSize(V3()).length() * S.k); const w = SZ / 700; Object.assign(cam, { near: 10 * w, far: 12000 * w }); Object.assign(oc, { near: w, far: 8000 * w }); cam.updateProjectionMatrix(); if (!gl) return;
  grid.scale.setScalar(w); sun.position.set(-380, -620, 900).multiplyScalar(w); Object.assign(sun.shadow.camera, { left: -560 * w, right: 560 * w, top: 560 * w, bottom: -560 * w, near: 100 * w, far: 2600 * w }); sun.shadow.camera.updateProjectionMatrix(); sun.shadow.normalBias = 1.2 * w; dirty = true;
}
function fixUp(G, p, e) { const b = p.gb, c = V3((b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2, b.min.z), i = (e.t || 1) === 1 ? -1 : thin(p); G.scale.setScalar(e.s); if (i >= 0) G.scale.setComponent(i, e.s * e.t); G.position.copy(c).sub(c.clone().multiply(G.scale)).add(V3(...e.d)); G.updateMatrix(); }
function setEd(p) { // 말로 고친 크기와 위치
  const m = M3.get(p.id), b = p.gb; fixUp(m.G, p, p.ed);
  p.box = b.clone().applyMatrix4(m.G.matrix); dirty = true;
}
function drop(id) { const m = M3.get(id); if (!m) return; root.remove(m.mv); scene.remove(m.cap); m.face.geometry.dispose(); m.line.geometry.dispose(); M3.delete(id); }
const seen = p => !p.ed.off && !p.todo, cmp = () => S.u && !S.lay && S.step === 4;
function paint() {
  if (gl) axes(); if (!S.lay) ruler(); else { $("tk").innerHTML = ""; RUL.visible = GM.visible = false; } if (!S.lay) RUL.visible = GM.visible = !cmp();
  if (!gl) return; const c4 = cmp(), cut = !!S.cut.ax && !c4; grid.visible = !c4 && !S.lay;
  for (const p of S.parts) {
    const m = M3.get(p.id); if (!m) continue; const f = m.face.material, c = f.color, ln = m.line.material, sel = picked().includes(p.id), bad = c4 && diffs(p).some(d => !d.keep); m.mv.visible = seen(p) && !(c4 && S.mix === "draw" && !p.def.live);
    c.set(p.ed.col ?? p.def.color); let o = p.ed.op * (p.def.op ?? 1), lo = .42, lc = C.ink;
    if (c4) { if (!p.def.live) c.lerp(C.stage, .5); if (bad) c.setHex(0xe0564b); lo = .35; o = p.def.live ? o : S.mix === "both" ? .75 : 1; if (S.df && S.df === p.id) o = 1; }
    else if (S.mark) { if (p.src === "guess") c.setHex(0xe3b05c); else { c.lerp(C.stage, .55); lo = .18; } }
    if (sel) { lo = 1; lc = C.acc; if (!S.mark && !bad) c.lerp(C.acc, .3); }
    if (f.transparent !== o < 1) { f.transparent = o < 1; f.needsUpdate = true; } f.opacity = o; f.depthWrite = o > .6; m.face.castShadow = o > .4 && !c4;
    ln.color.copy(lc); ln.opacity = lo;
    if ((f.clippingPlanes?.length > 0) !== cut) { f.clippingPlanes = ln.clippingPlanes = cut ? [plane] : []; f.needsUpdate = ln.needsUpdate = true; }
    m.caps.visible = cut && o > .3; m.cap.visible = cut && o > .3 && seen(p); m.cap.material.color.copy(c).multiplyScalar(.94);
  }
  DL4.visible = c4 && S.mix !== "3d"; dirty = true;
}
function drawLines() { // 도면 선: 도면에서 읽은 부품의 원래 윤곽을 파란 점선으로 3D 위에 겹친다
  DL4.traverse(o => { o.geometry?.dispose(); o.material?.dispose(); }); DL4.clear(); if (!cmp() || S.u.live || !sheet(S.u)) return;
  for (const p of S.parts) if (p.src === "draw" && !p.todo) { const g = p.def.geo(1), l = new T.LineSegments(new T.EdgesGeometry(g, 28), new T.LineDashedMaterial({ color: 0x1d5bbf, dashSize: 7, gapSize: 4, depthTest: false, transparent: true })); l.computeLineDistances(); l.renderOrder = 99; DL4.add(l); g.dispose(); }
}
function bounds(ids, raw) { if(S.lay?.aging){LR.updateMatrixWorld(true);const a=aging.bounds();if(a&&!a.isEmpty())return a;} if (S.lay) return new T.Box3(V3(-S.lay.W / 2, -S.lay.D / 2, 0).multiplyScalar(LK), V3(S.lay.W / 2, S.lay.D / 2, S.dim === "2d" ? 1 : S.lay.aging?6500:700).multiplyScalar(LK)); const b = new T.Box3(); for (const p of S.parts) if (p.box && (ids ? ids.includes(p.id) : !p.ed.off)) b.union(raw ? p.gb : p.box); return b.isEmpty() ? new T.Box3(V3(-300, -130, 0), V3(300, 130, 160)) : b; }
function setCut() {
  const { ax, at } = S.cut; if (!ax) return; const b = bounds(), lo = b.min[ax], v = (lo + (b.max[ax] - lo) * at) * S.k, n = V3(), k = ax === "y"; n[ax] = k ? 1 : -1; plane.normal.copy(n); plane.constant = k ? -v : v;
  for (const { cap } of M3.values()) { cap.scale.setScalar(Math.max(1, SZ / 700)); cap.position.set(0, 0, 0); cap.position[ax] = v; cap.quaternion.setFromUnitVectors(V3(0, 0, 1), n.clone().negate()); } S.cut.mm = Math.round(v - lo * S.k); dirty = true;
}
const VIEWS = { iso: [-.95, 1.08], front: [-Math.PI / 2, Math.PI / 2], top: [-Math.PI / 2, .001], side: [0, Math.PI / 2] }, VN = { iso: "입체", front: "정면", top: "평면", side: "측면" };
const dirV = (th = orb.th, ph = orb.ph) => V3(Math.sin(ph) * Math.cos(th), Math.sin(ph) * Math.sin(th), Math.cos(ph));
const upV = ph => ph < .02 ? V3(0, 1, 0) : V3(0, 0, 1), live = () => cmp() ? oc : cam;
function place() { const c = live(); c.position.copy(orb.c).addScaledVector(dirV(), c === oc ? 3.6 * SZ : orb.r); c.up.copy(upV(orb.ph)); c.lookAt(orb.c); if (c === oc) { const h = orb.r * .25, w = h * cam.aspect; Object.assign(oc, { left: -w, right: w, top: h, bottom: -h }); oc.updateProjectionMatrix(); } c.updateMatrixWorld(); }
function fitBox(b, k, th, ph, asp, flat, m = 1.12) {
  const c = b.getCenter(V3()).multiplyScalar(k), t = flat ? .25 : Math.tan(cam.fov * Math.PI / 360), z = dirV(th, ph), x = upV(ph).cross(z).normalize(), y = z.clone().cross(x); let r = 0;
  for (let i = 0; i < 8; i++) { const v = V3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).multiplyScalar(k).sub(c), d = flat ? 0 : v.dot(z); r = Math.max(r, Math.abs(v.dot(x)) / (t * asp) + d, Math.abs(v.dot(y)) / t + d); }
  return { th, ph, r: r * m, c };
}
const fitTo = (th, ph, ids) => fitBox(bounds(ids), S.k, th, ph, cam.aspect, cmp(), cmp() ? 1.2 : S.lay && S.dim === "3d" ? .98 : S.u?.live && S.rul !== false && !ids ? 1.36 : 1.12);
let tw = 0;
function go(to) {
  const me = ++tw, a = { th: orb.th, ph: orb.ph, r: orb.r, c: orb.c.clone() }; let d = to.th - a.th; d -= Math.round(d / 6.2832) * 6.2832; to = { ...to, th: a.th + d };
  if (calm) { Object.assign(orb, to); dirty = true; return; }
  const t0 = performance.now(); (function f(t) { if (me !== tw) return; let u = Math.min(1, Math.max(0, (t - t0) / 420)); u = 1 - (1 - u) ** 3; orb.th = a.th + (to.th - a.th) * u; orb.ph = a.ph + (to.ph - a.ph) * u; orb.r = a.r + (to.r - a.r) * u; orb.c.lerpVectors(a.c, to.c, u); dirty = true; if (u < 1) requestAnimationFrame(f); })(t0);
}
const LV = { "2d": [-Math.PI / 2, .001], "3d": [-1.15, .92] }, home3 = () => S.lay ? fitTo(...LV[S.dim]) : fitTo(...VIEWS[S.view]);
function size() { const w = $("stage").clientWidth, h = $("stage").clientHeight; if (!w || !h) return; if (gl) R.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix(); dirty = true; }
function draw() { if (!dirty || $("work").hidden || !$("page").hidden) return; dirty = false; place(); if (gl) R.render(scene, live()); if(S.step===7) motion.display(); pins(); ticks(); }

/* ---------- 목록과 미리 보기에 쓰는 그림 ---------- */
const GC = new Map(), cached = (id, v = 1) => { const k = id + v; if (!GC.has(k)) { const g = DEF(id).geo(v); g.computeBoundingBox(); GC.set(k, { g, e: new T.EdgesGeometry(g, 28) }); } return GC.get(k); };
const IM = new Map();
function shot(ids, o = {}) { // o: line 선 그림, v 방향, w, h, bg, st 부품별 고친 값
  const key = JSON.stringify([ids, o]); if (!gl || !ids.length) return ""; if (IM.has(key)) return IM.get(key);
  const s = new T.Scene(), w = o.w || 240, h = o.h || 176, b = new T.Box3(); s.background = o.line ? new T.Color(0xffffff) : new T.Color(o.bg || "#e6e9eb"); s.add(new T.HemisphereLight(0xffffff, 0x9a9fa5, 1.9)); const d = new T.DirectionalLight(0xffffff, 2.1); d.position.set(-380, -620, 900); s.add(d);
  for (const id of ids) { const e = o.st?.[id], { g, e: E } = cached(id, e?.v), G = new T.Group(); G.add(new T.Mesh(g, o.line ? new T.MeshBasicMaterial({ color: 0xffffff, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }) : new T.MeshStandardMaterial({ color: e?.col ?? DEF(id).color, roughness: .6, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, transparent: (DEF(id).op ?? 1) < 1, opacity: DEF(id).op ?? 1, depthWrite: (DEF(id).op ?? 1) > .6 })), new T.LineSegments(E, new T.LineBasicMaterial({ color: 0x1a1e22, transparent: !o.line, opacity: o.line ? 1 : .4 }))); s.add(G); b.union(g.boundingBox); }
  if (o.near) { for (const [id, x, y] of [["pnB", 640, 260], ["pnD", 640, 260], ["cvF", -120, 560], ["cvR", -120, 560]]) { const G = new T.Group(), { g, e } = cached(id); G.position.set(x, y, id[0] === "c" ? -120 : 0); G.add(new T.Mesh(g, new T.MeshStandardMaterial({ color: DEF(id).color, roughness: .7 })), new T.LineSegments(e, new T.LineBasicMaterial({ color: 0x1a1e22, transparent: true, opacity: .4 }))); s.add(G); } b.max.x += 260; b.max.y += 160; b.max.z += 150; b.min.x -= 60; }
  const flat = !!o.line, L0 = b.getSize(V3()).length(), f = fitBox(b, 1, ...(VIEWS[o.v] || [-.95, 1.12]), w / h, flat, 1.08), c = flat ? new T.OrthographicCamera(-f.r * .25 * w / h, f.r * .25 * w / h, f.r * .25, -f.r * .25, 1, 6000 + 5 * L0) : new T.PerspectiveCamera(28, w / h, 10, 9000 + 14 * L0);
  c.position.copy(f.c).addScaledVector(dirV(f.th, f.ph), flat ? 2500 + 2 * L0 : f.r); c.up.copy(upV(f.ph)); c.lookAt(f.c); c.updateMatrixWorld(); const pr = R.getPixelRatio(); R.setPixelRatio(1); R.setSize(w, h, false); R.render(s, c); let u = ""; try { u = R.domElement.toDataURL("image/png"); } catch {} R.setPixelRatio(pr); size(); IM.set(key, u); return u;
}
const ONE = { rail: [470, 15, 15], block: [54, 34, 26] }, dimsOf = ids => { if (ids.length === 1 && ONE[ids[0]]) return ONE[ids[0]]; const b = new T.Box3(); ids.forEach(i => b.union(cached(i).g.boundingBox)); return ["x", "y", "z"].map(a => Math.round(b.max[a] - b.min[a])); };
function planSegs(l) { // 배치도의 선: 벽, 기둥, 문, 자리
  const a = l.W / 2, b = l.D / 2, s = [], R4 = (x0, y0, x1, y1) => s.push([x0, y0, x1, y0], [x1, y0, x1, y1], [x1, y1, x0, y1], [x0, y1, x0, y0]); R4(-a, -b, a, b); R4(-a + 50, -b + 50, a - 50, b - 50);
  for (const x of [-.5, 0, .5]) for (const y of [-1, 1]) { const u = x * l.W, v = y * (b - 110); R4(u - 60, v - 60, u + 60, v + 60); s.push([u - 60, v - 60, u + 60, v + 60], [u - 60, v + 60, u + 60, v - 60]); }
  for (let i = 0; i < 8; i++) { const p = i * Math.PI / 16, q = p + Math.PI / 16; s.push([-a + 900 - 420 * Math.cos(p), -b + 50 + 420 * Math.sin(p), -a + 900 - 420 * Math.cos(q), -b + 50 + 420 * Math.sin(q)]); } s.push([-a + 900, -b + 50, -a + 900, -b + 470]); return s;
}
const rectOf = s => { const [w, d] = s.r % 2 ? [s.d, s.w] : [s.w, s.d]; return [s.x - w / 2, s.y - d / 2, s.x + w / 2, s.y + d / 2]; };
const planSvg = l => `<svg class="shot" viewBox="${-l.W / 2 - 120} ${-l.D / 2 - 120} ${l.W + 240} ${l.D + 240}" role="img" aria-label="배치도"><path d="${planSegs(l).map(s => `M${s[0]} ${-s[1]}L${s[2]} ${-s[3]}`).join("")}" fill="none" stroke="#1a1e22" stroke-width="9"/>${l.slots.map(s => { const [x0, y0, x1, y1] = rectOf(s); return `<rect x="${x0}" y="${-y1}" width="${x1 - x0}" height="${y1 - y0}" fill="${s.unit ? "#dfe8f6" : "none"}" stroke="#1a1e22" stroke-width="9"/><text x="${s.x}" y="${-s.y + 38}" font-size="112" text-anchor="middle" fill="#1a1e22">${esc(s.name)}</text>`; }).join("")}</svg>`;
function preview(f) { // 자료의 미리 보기
  if (f.live) return `<img class="shot" alt="${esc(f.n)}" src="/api/files/${f.id}/view">`;
  const [k, ids] = f.pv; if (k === "plan") return planSvg({ ...MODEL.plan, slots: MODEL.plan.slots }); if (k === "photo") return `<img class="shot" alt="${esc(f.n)}" src="${shot(ids, { v: "", w: 560, h: 420, bg: "#b9b4aa", near: !!f.pv[2] })}">`; if (k === "solid") return `<img class="shot" alt="${esc(f.n)}" src="${shot(ids, { w: 560, h: 420 })}">`;
  if (k === "slide") return `<svg class="shot" viewBox="0 0 400 225" role="img" aria-label="${esc(f.n)}"><text x="18" y="32" font-size="16" font-weight="600" fill="#1a1e22">${esc(f.n.replace(/\..*/, "").replace("_", " "))}</text><path d="M18 42H382" stroke="#9aa2a9"/><image href="${shot(ids, { w: 480, h: 320 })}" x="18" y="54" width="230" height="153"/><g font-size="11" fill="#1a1e22"><text x="262" y="72">1. 전체 구성</text><text x="262" y="96">2. 부품의 역할</text><text x="262" y="120">3. 놓는 위치</text></g></svg>`;
  const [w, d, h] = dimsOf(ids), im = (v, x, y, W, H) => `<image href="${shot(ids, { line: 1, v, w: W * 3, h: H * 3 })}" x="${x}" y="${y}" width="${W}" height="${H}"/>`, dim = (x0, y0, x1, y1, t, vt) => `<path d="M${x0} ${y0}L${x1} ${y1}" stroke="#1a1e22" stroke-width=".5"/><text ${vt ? `transform="translate(${x0 - 3} ${(y0 + y1) / 2}) rotate(-90)"` : `x="${(x0 + x1) / 2}" y="${y0 - 3}"`} text-anchor="middle">${t}</text>`;
  return `<svg class="shot" viewBox="0 0 420 297" role="img" aria-label="${esc(f.n)}"><g fill="none" stroke="#1a1e22"><rect x="8" y="8" width="404" height="281"/><path d="M262 249H412M262 269H412M262 249V289M330 249V289" stroke-width=".6"/></g>${im("front", 34, 36, 220, 92)}${im("side", 290, 36, 100, 92)}${im("top", 34, 150, 220, 118)}<g font-size="8" fill="#1a1e22">${dim(44, 28, 244, 28, w)}${dim(24, 44, 24, 120, h, 1)}${dim(24, 160, 24, 258, d, 1)}<text x="140" y="140" text-anchor="middle">정면도</text><text x="340" y="140" text-anchor="middle">측면도</text><text x="140" y="280" text-anchor="middle">평면도</text><text x="267" y="262">도면</text><text x="335" y="262">${esc(f.n.split("_")[0])}</text><text x="267" y="282">단위</text><text x="335" y="282">mm</text></g></svg>`;
}
const edOf = (u, id) => ({ ...ed0(), ...(u.st ? u.st[id] : null), ...(u.bad?.[id] || null) }), stMap = u => Object.fromEntries(u.ids.map(i => { const { v, col } = edOf(u, i); return [i, { v, col }]; }));
const uImg = u => u.live ? (u.rev ? `/api/units/${u.id}/thumb?rev=${u.rev}-${u.shot || 0}` : "") : u.ids.length ? shot(u.ids, { st: stMap(u), w: 180, h: 132 }) : "";

/* ---------- 도면과 비교: 도면에서 읽은 부품의 원래 치수와 지금 형상을 견준다 ---------- */
const thin = p => { const d = ["x", "y", "z"].map(a => p.gb.max[a] - p.gb.min[a]), i = d.indexOf(Math.min(...d)), m = [...d].sort((a, b) => a - b); return m[0] < m[1] * .35 ? i : -1; };
const r1 = n => +n.toFixed(1), KNOW = { base: "정면도", table: "평면도", supA: "정면도", supB: "정면도" };
function diffs(p, src = p.src) {
  const e = p.ed, o = [], gb = p.gb || cached(p.id).g.boundingBox, q = { ...p, gb }, add = (what, dr, is, view) => o.push({ id: p.id, name: p.def.name, what, dr, is, view, keep: !!e.keep, me: !!e.me }); if (src !== "draw" || e.off || p.todo || p.def.live) return o;
  if (e.v === 2) add("가운데 구멍 1개가 빠짐", "지름 26 구멍", "없음", "top"); const i = thin(q), ax = "xyz"[i];
  if (e.t !== 1 && i >= 0) { const w = gb.max[ax] - gb.min[ax]; add("두께가 다름", `${r1(w)} mm`, `${r1(w * e.t * e.s)} mm`, i === 0 ? "front" : "front"); } if (e.s !== 1) { const w = gb.max.x - gb.min.x; add("크기가 다름", `가로 ${r1(w)} mm`, `가로 ${r1(w * e.s)} mm`, "front"); }
  e.d.forEach((v, a) => { if (Math.abs(v) > .05) { const c = [gb.min.x + 300, gb.min.y + 130, gb.min.z][a]; add(`${["왼쪽 끝에서", "앞쪽 끝에서", "바닥에서"][a]} 거리가 다름`, `${r1(c)} mm`, `${r1(c + v)} mm`, a === 1 ? "top" : "front"); } }); return o;
}
const allD = u => u === S.u && S.parts.length ? S.parts.flatMap(p => diffs(p)) : u.ids.flatMap(id => diffs({ id, def: DEF(id), ed: edOf(u, id) }, srcOf(u, id)));
const badN = u => allD(u).filter(d => !d.keep).length, srcOf = (u, id) => DEF(id).live ? DEF(id).src : u.srcs?.[id] || (DEF(id).src === "draw" && !sheet(u) ? "guess" : DEF(id).src);

/* ---------- 읽은 내용과 정보 수준: 표의 있고 없음으로 정한다 ---------- */
const HID = { coup: ["모터와 볼스크류를 이어야 함", 1], stop: ["레일 끝에서 블록을 멈춰야 함", 1], sens: ["이송 판의 끝 위치를 알아야 함", 0], rkB: ["선반의 무게를 받쳐야 함", 1], cvM: ["롤러를 돌릴 힘이 필요함", 1] }, WHY2 = { bed: "레일을 받치는 판이 필요함", screw: "이송 판을 미는 축이 필요함", sens: "물건이 온 것을 알아야 함", duct: "제어 박스로 가는 배선이 지나야 함" }; // 안 보여도 있어야 하는 부품
const PH = { // 사진만 있을 때: 확신, 근거, 보임, 이름, 수량
  base: ["높음", "사진에 보임", 1], table: ["높음", "사진에 보임", 1], motor: ["높음", "사진에 보임", 1], rail: ["높음", "사진에 보임", 1], br: ["높음", "사진에 보임", 1], block: ["보통", "레일이 있으면 블록이 있음", 0, 0, "모름"], bed: ["보통", "레일을 받치는 판이 필요함", 0],
  screw: ["보통", "이송 판을 미는 축이 필요함. 벨트일 수도 있음", 0], supA: ["낮음", "사진에 보임. 주조물인지 가공품인지 모름", 1], supB: ["낮음", "일부만 보임. 뒤쪽 모양을 모름", 1], ctrl: ["낮음", "사진에 보임. 무엇인지 모름", 1, "오른쪽 상자"], coup: ["낮음", "모터와 축을 잇는 곳이 가려져 있음", 0, "구동부 (커플링, 감속기)"], sens: ["낮음", "작은 물체가 보임. 센서로 추정", 1, "작은 부품 묶음", "모름"] };
const QS = { coup: ["모터의 힘을 무엇으로 전하나요?", ["커플링", "벨트", "체인"]], ctrl: ["오른쪽 상자는 무엇인가요?", ["제어 박스", "안전 커버", "다른 설비"]], supA: ["축을 받치는 지지대는 어떻게 만든 것인가요?", ["주조물", "가공품", "판금"]] };
const modes = ["일체형", "유닛형", "부품형"];
function setMode(p, mode) {
  if (mode && !modes.includes(mode)) return;
  p.me = true;
  if (!mode) { delete p.mode; return; }
  p.mode = mode;
  p.group = mode === "유닛형";
  if (p.ask?.kind === "mode") { p.ask = null; delete p.pass; }
}
const askOf = r => r.ask ? [r.ask.q, r.ask.a] : QS[r.id], asks = u => u.live ? facts(u).filter(r => r.ask && !r.pass).slice(0, 3) : sheet(u) ? [] : facts(u).filter(r => r.conf === "낮음" && QS[r.id] && !r.pass).slice(0, 3);
function factsLive(u) { // 사내 모델이 쓴 부품 목록을 표의 줄로
  const any = sheet(u); return (u.plan?.parts || []).map(p => { const a = p.ask, q = a && typeof a === "object" && a.q ? { q: String(a.q), a: a.kind === "mode" ? modes : (Array.isArray(a.a) ? a.a : []).map(String) } : a ? { q: String(a), a: [] } : null; return { id: LIVE.ID(u, p.id), p, mode: modes.includes(p.mode) ? p.mode : "", conf: ["높음", "보통", "낮음"].includes(p.conf) ? p.conf : "보통", nm: String(p.name || p.id), qty: p.qty == null ? "모름" : String(p.qty), see: !!p.seen, why: String(p.why || ""), buy: false, stp: false, dw: !!p.dw, view: p.view ?? (p.seen ? (any ? "정면" : "입체 사진") : ""), dim: p.dim ?? (any ? "일부" : "없음"), len: p.len || "", ask: q, pass: !!p.pass, mv: DEF(LIVE.ID(u, p.id))?.mv }; });
}
const keepPlan = u => LIVE.later(() => LIVE.call("PUT", LIVE.unitUrl(u, "/plan"), u.plan)).then(s => { u.stale = s.stale; if (S.u === u && !S.busy) steps(); }).catch(e => toast(e.message));
function fillAsk(id, v) { const u = S.u, l = facts(u), r = l.find(r => r.id === id); if (u.live) { if (!v) r.p.pass = true; else if (r.p.ask?.kind === "mode") setMode(r.p, v); else Object.assign(r.p, { conf: "높음", why: `알려 주신 내용: ${r.ask.q} ${v}`, ask: null, me: true }); u.facts = null; keepPlan(u); return ui(); } if (!v) r.pass = true; else if (v === "다른 설비") { l.splice(l.indexOf(r), 1); toast("이 설비에서 뺐습니다. 만들지 않습니다"); } else for (const x of l) if (x === r || id === "supA" && x.id === "supB") { x.conf = "높음"; x.why = `알려 주신 내용: ${v}`; if (id === "coup") x.nm = `구동부 (${v})`; if (id === "ctrl") x.nm = v; } u.stale = u.ids.length > 0; ui(); }
function facts(u) { if (u.facts) return u.facts; if (u.live) return u.facts = factsLive(u); const ids = u.ids.length ? u.ids : u.plan || (u.files.length ? (sheet(u) ? MODEL.all : ["base", "bed", "rail", "block", "table", "screw", "supA", "supB", "motor", "coup", "br", "ctrl", "sens"]) : []), stp = fl(u).filter(f => KIND(f.n) === "STEP").flatMap(f => f.pv[1]), one = new Set(fl(u).filter(f => f.pv[0] === "sheet" && f.pv[1].length < 3).flatMap(f => f.pv[1].flatMap(i => i === "supA" ? ["supA", "supB"] : [i])));
  return u.facts = ids.map(id => { const d = DEF(id), dw = d.src === "draw" && sheet(u) && (one.has(id) || u.ids.length > 0 && !one.size), any = sheet(u); const h = HID[id], ph = !any && fl(u).length ? PH[id] : null; return { id, conf: ph ? ph[0] : dw || stp.includes(id) ? "높음" : h && (any || h[1]) || !any && WHY2[id] ? (id === "sens" ? "낮음" : "보통") : any ? "높음" : "보통", nm: ph?.[3], qty: ph?.[4], see: ph ? !!ph[2] : !(h && (any || h[1])) && !(!any && id in WHY2), why: ph ? ph[1] : dw ? `${d.no || "부품"} 부품도` : h && (any || h[1]) ? h[0] : !any && WHY2[id] ? WHY2[id] : any ? "조립도에 보임" : "사진에 보임", buy: d.src === "buy", stp: stp.includes(id), dw, view: dw ? d.view : any ? "정면" : fl(u).length ? "입체 사진" : "", dim: dw ? "있음" : any ? "일부" : "없음", len: dw && d.len ? String(d.len) : "" }; }); }
function level(u) {
  const f = facts(u), pt = r => r.buy ? (r.stp ? 1 : .4) : r.dw ? (r.dim === "있음" ? 1 : .7) : r.dim === "있음" ? .7 : r.dim === "일부" ? .4 : r.view ? .2 : 0, len = WHD.some(k => u[k]) || f.some(r => r.len), a = f.length ? f.reduce((s, r) => s + pt(r), 0) / f.length : 0, i = Math.max(0, (a >= .75 ? 2 : a >= .4 ? 1 : 0) - (len ? 0 : 1)), n = k => f.filter(k).length;
  const names = l => l.slice(0, 2).map(r => r.nm || DEF(r.id).name).join(", ") + (l.length > 2 ? ` 외 ${l.length - 2}개` : ""), vol = r => { if (!DEF(r.id)) return 0; const b = cached(r.id).g.boundingBox; return (b.max.x - b.min.x) * (b.max.y - b.min.y) * (b.max.z - b.min.z); }, no = f.filter(r => !r.buy && !r.dw).sort((x, y) => vol(y) - vol(x)), nb = f.filter(r => r.buy && !r.stp), tip = [];
  if (f.length && !len) tip.push(["설비의 실제 길이 하나", "모든 치수의 기준이 생겨 전체 크기가 맞습니다", "len"]); if (!sheet(u) && u.files.length) tip.push(["조립도 (DWG, DXF, PDF)", "부품의 위치와 수량이 도면대로 됩니다"]); if (no.length && sheet(u)) tip.push([`${names(no)}의 부품도`, `추론하는 부품이 ${no.length}개에서 줄어듭니다`]); if (nb.length) tip.push([`${names(nb)}의 STEP`, "구매품의 모양이 실제와 같아집니다"]); if (f.some(r => /사진|^정면$/.test(r.view))) tip.push(["뒤쪽과 옆쪽 사진", "가려진 곳을 덜 추론합니다"]); if (!u.files.length) tip.push(["조립도나 사진 한 장", "3D 만들기를 시작할 수 있습니다"]);
  return { i, name: ["낮음", "보통", "높음"][i], why: f.length ? `부품 ${f.length}개 중 부품도가 있는 것 ${n(r => r.dw)}개, 치수가 있는 것 ${n(r => r.dim === "있음")}개, 구매품 STEP이 있는 것 ${n(r => r.stp)}개입니다.${n(r => !r.see) ? ` 안 보이지만 있어야 해서 넣은 것이 ${n(r => !r.see)}개입니다.` : ""} ${len ? "실제 길이를 압니다." : "실제 길이를 모릅니다."}` : "아직 넣은 자료가 없습니다.", tip: tip.slice(0, 3) };
}
/* ---------- 설비 열기, 저장, 판 ---------- */
let toastT; const toast = (t, un1) => { $("toast").innerHTML = esc(t) + (un1 ? '<button>되돌리기</button>' : ""); $("toast").hidden = false; if (un1) $("toast").querySelector("button").onclick = () => { $("toast").hidden = true; un1(); }; clearTimeout(toastT); toastT = setTimeout(() => $("toast").hidden = true, un1 ? 8000 : 3600); };
function load(u, todo) { [...M3.keys()].forEach(drop); S.k = u.k || 1; root.scale.setScalar(S.k); S.parts = u.ids.map(id => ({ id, def: u.nm?.[id] ? { ...DEF(id), name: u.nm[id] } : DEF(id), src: srcOf(u, id), ed: edOf(u, id), todo: !!todo?.includes(id) })); S.parts.forEach(mesh); S.cut.ax = ""; S.mark = false; S.sel = S.df = null; S.undo = []; span(); drawLines(); }
const snap = () => Object.fromEntries(S.parts.map(p => [p.id, { ...p.ed, d: [...p.ed.d] }]));
const store = () => { const u = S.u; if (!u) return; if (u.live && S.busy) return; if (!S.parts.length) return u.live && LIVE.save(u); u.st = snap(); u.bad = null; u.k = S.k; u.srcs = Object.fromEntries(S.parts.map(p => [p.id, p.src])); u.todo = S.parts.filter(p => p.todo).map(p => p.id); if (u.live) LIVE.save(u); };
const ver = t => { const o = S.lay || S.u; if (o.live) { o.st = snap(); o.k = S.k; LIVE.save(o, t).then(s => { if (!s) return; o.vers = s.vers; o.d = s.d; if (S.u === o) { steps(); if (S.step === 6) ui(); } }); return; } o.d = now(); o.vers.unshift({ n: (o.vers[0]?.n || 0) + 1, d: o.d, t, st: S.lay ? S.lay.slots.map(s => ({ ...s })) : snap(), k: S.k }); store(); };
const stepsOf = u => { if (u.live) { const m = u.ids.length > 0; return [["자료 넣기", u.files.length > 0], ["읽은 내용", !!u.plan && !u.oldPlan], ["3D 만들기", m && !u.stale], ["도면과 비교", false, 0], ["고치기", m && u.vers.length > 1], ["저장", m]]; } const n = u.ids.length ? badN(u) : 0, m = u.ids.length && !u.todo?.length; return [["자료 넣기", u.files.length > 0], ["읽은 내용", u.files.length > 0 && (u.step > 1 || !!u.ids.length)], ["3D 만들기", !!m], ["도면과 비교", m && sheet(u) && !n && (u.step >= 4 || u.vers.length > 1), m && sheet(u) ? n : 0], ["고치기", m && !n && u.vers.length > 1], ["저장", !!m]]; };
const layStepsOf = l => [["배치도 넣기", !!l.file], ["자리 정하기", l.slots.length > 0], [l.aging?"유닛 조립":l.flow?"물류 시험":"설비 놓기", l.flow||l.slots.some(s => s.unit)], ["저장", l.slots.length > 0]];
const LOG = { u1: [["me", "커플링이 볼스크류보다 높아 보여. 맞춰 줘"], ["ai", "커플링을 볼스크류 높이에 맞췄습니다."]], u2: [["me", "모터를 파란색으로 해줘"], ["ai", "모터 색을 바꿨습니다."]] };
function openUnit(u, step, from = null) { if (S.u) store(); S.run++; S.busy = false; S.err = ""; S.lay = null; S.u = u; S.from = from; S.pf = u.files[0] || null; S.pts = []; S.g3 = []; S.dv = {}; S.g0 = null; S.t3 = ""; load(u, u.todo); S.msgs = u.msgs ||= (LOG[u.id] || []).map(([who, t]) => ({ who, t })); $("prog").hidden = true; goStep(step || u.step || 1); if (u.live) { getShape(u); LIVE.call("GET", LIVE.unitUrl(u, "/state")).then(s => { if (S.u === u && s.busy && !S.busy) follow(u, s.kind); }).catch(e => toast(e.message)); } }
function getShape(u) { // 3D 파일을 받아 상자 대신 진짜 모양을 보인다
  return LIVE.shape(u).then(on => { if (!on) return; GC.clear(); IM.clear(); if (S.u === u && !S.lay) { const s = S.sel, st = snap(), sh = S.parts.length; if (sh) u.st = st; load(u); S.sel = s && P(s) ? s : null; drawLines(); ui(); if (!sh) Object.assign(orb, home3()); } else if (S.lay) layMesh(); }).catch(e => toast(e.message));
}
function goStep(n) { if(S.lay?.factory)n=3; S.t3 = ""; S.more = []; const o = S.lay || S.u; S.step = n; if (o.live && n === 2 && o.files.length && !o.plan && !S.busy && !S.err) setTimeout(() => { if (S.u === o && S.step === 2 && !S.busy && !o.plan) start(o, "plan"); }); o.step = Math.max(n, S.lay ? 1 : 1); S.sel = S.df = null; S.cut.ax = ""; S.tool = ""; S.hold = null; S.pick = false; S.slot = S.lay ? S.slot : null; if (!S.lay) { S.view = n === 4 ? "front" : "iso"; } else if (n === 2) setDim("2d", true); drawLines(); ui(); size(); Object.assign(orb, home3()); tw++; if (!S.lay && n === 4 && S.parts.length) { const d = S.parts.flatMap(p => diffs(p)).find(d => !d.keep); if (d) S.df = d.id; ui(); } paint(); keep(); if (o.live) store(); }
function openTab(t) { if (S.tab==="assemblies" && t!==S.tab && !assembly.canLeave()) return; if (S.u) store(); S.run++; S.u = S.lay = S.from = null; S.tab = t; S.examples=false; if(t==="parts") partStore.load(); S.folder = S.dir = S.q = ""; if(t==="knowledge") shelf.sync().then(()=>{if(S.tab===t&&!S.u&&!S.lay)shelf.render();}).catch(e=>toast(e.message)); S.sort = S.row = S.ren = null; S.busy = false; $("prog").hidden = true; ui(); keep(); }

/* ---------- 관리 표 ---------- */
const BAR = (u) => { const s = u.slots ? layStepsOf(u) : stepsOf(u); return `<span class="pg" aria-hidden="true">${s.map(x => `<i class="${x[1] ? "f" : ""}"></i>`).join("")}</span>`; };
const acts = (id, open = true) => `<td class="nw">${open ? `<button class="lk" data-open="${id}">열기</button>` : ""}${S.tab==="layouts"?"":`<button class="lk" data-movefolder="${esc(id)}">폴더 이동</button>`}<button class="lk" data-ren="${id}">이름 바꾸기</button><button class="lk" data-copy="${id}" title="같은 설비를 하나 더 만듭니다">사본 만들기</button><button class="lk del" data-del="${id}">삭제</button></td>`;
const nameTd = (o, id, open) => S.ren === id ? `<td><input id="ren" aria-label="이름" value="${esc(o.name || o.n)}"></td>` : `<td>${open ? `<button class="n" data-open="${id}">${esc(o.name)}</button>` : `<span class="n">${esc(o.name || o.n)}</span>`}${o.live ? "" : EXM}</td>`;
const TH = c => `<tr>${c.map(([t, k]) => `<th>${k ? `<button data-sort="${k}">${t}${S.sort?.[0] === k ? (S.sort[1] > 0 ? " ▲" : " ▼") : ""}</button>` : t}</th>`).join("")}</tr>`;
const sorted = (l, f) => S.sort ? [...l].sort((a, b) => (f[S.sort[0]](a) > f[S.sort[0]](b) ? 1 : -1) * S.sort[1]) : l;
const img = (s, id) => `<td class="im">${s && id ? `<button data-zoom="${id}" aria-label="크게 보기" title="크게 보기"><img alt="" src="${s}"></button>` : s ? `<img alt="" src="${s}">` : "<i>3D 없음</i>"}</td>`;
const WHO = l => l.length ? l.join(", ") : '<span class="m">없음</span>';
function lib() {
  if(S.tab==="assemblies")return assembly.open();
  if(S.tab==="parts"&&!S.examples) return partStore.render();
  if(S.tab==="knowledge") return shelf.render();
  const t = S.tab, q = S.q.trim(), hit = n => n.includes(q); let side = [], rows = [], head, title, btn, pv = "", all;
  if (t === "units" || t === "layouts") {
    all = t === "units" ? U : L; side = [["", "전체", all.length], ...[...new Set([...all.map(u => u.dir), ...(S.dirs || [])])].sort().map(d => [d, d, all.filter(u => u.dir === d).length])];
    const l = sorted(all.filter(u => (t === "units" ? shelf.within(u.dir,S.dir) : !S.dir || u.dir === S.dir) && hit(u.name)), { name: u => u.name, d: u => u.d, step: u => u.step });
    if (t === "units") { title = "설비 보관함"; btn = "새 설비"; head = TH([[""], ["설비 이름", "name"], ["폴더"], ["자료"], ["단계", "step"], ["도면과 다른 곳"], ["판"], ["토큰 (입력 / 출력)"], ["고친 날", "d"], ["관리"]]);
      rows = l.map(u => { const n = u.ids.length ? badN(u) : 0; return `<tr>${img(uImg(u), u.id)}${nameTd(u, u.id, true)}<td class="nw">${esc(u.dir)}</td><td class="nw">${u.files.length}개</td><td class="nw">${u.job ? `<span class="job"><i class="spin" aria-hidden="true"></i><b>${u.job.kind === "plan" ? "자료 읽는 중" : "만드는 중"}</b> <span data-job="${u.id}">${esc(jobT(u.job))}</span></span>` : BAR(u) + stepsOf(u)[u.step - 1][0]}</td><td class="nw">${!u.ids.length ? '<span class="m">-</span>' : u.live && sheet(u) ? '<span class="m">준비 중</span>' : !sheet(u) ? '<span class="m">도면 없음</span>' : n ? `<span class="bad">${n}곳</span>` : "없음"}</td><td class="nw">${u.vers[0]?.n || "-"}</td><td class="nw">${u.tok?.[0] ? `${N0(u.tok[0])} / ${N0(u.tok[1])}` : '<span class="m">-</span>'}</td><td class="nw">${u.d}</td>${acts(u.id)}</tr>`; });
    } else { title = "레이아웃"; btn = "새 레이아웃"; head = TH([[""], ["레이아웃 이름", "name"], ["폴더"], ["배치도"], ["단계", "step"], ["놓은 설비"], ["판"], ["고친 날", "d"], ["관리"]]); rows = l.map(u => `<tr>${img(u.slots.length ? "data:image/svg+xml;utf8," + encodeURIComponent(planSvg(u).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')) : "", u.id)}${nameTd(u, u.id, true)}<td class="nw">${esc(u.dir)}</td><td>${u.file ? esc(F[u.file].n) : '<span class="m">없음</span>'}</td><td class="nw">${BAR(u)}${layStepsOf(u)[u.step - 1][0]}</td><td class="nw">${u.slots.filter(s => s.unit).length} / ${u.slots.length}</td><td class="nw">${u.vers[0]?.n || "-"}</td><td class="nw">${u.d}</td>${acts(u.id)}</tr>`); }
  } else if (t === "parts") {
    title = "부품 보관함"; const g = b => SRC[DEF(b.id).src]; side = [["", "모든 설비의 부품", B.length], [null, "설비별"], ...U.map(u => ["u:" + u.id, u.name, B.filter(b => u.ids.includes(b.id)).length]).filter(x => x[2]), [null, "근거"], ...["도면", "구매품"].map(k => [k, k === "도면" ? "도면으로 만든 부품" : "구매품", B.filter(b => g(b) === k).length])]; head = TH([[""], ["부품 이름", "name"], ["도면번호"], ["크기 (mm)"], ["근거"], ["쓰는 설비"], ["넣은 날", "d"], ["관리"]]);
    const l = sorted(B.filter(b => shelf.within(b.dir,S.folder) && (!S.dir || (S.dir.startsWith("u:") ? U.find(u => u.id === S.dir.slice(2))?.ids.includes(b.id) : g(b) === S.dir)) && hit(b.name)), { name: b => b.name, d: b => b.d }); S.row = l.find(b => key(b) === S.row) ? S.row : l[0] && key(l[0]); const inU = b => U.filter(u => u.ids.includes(b.id)).map(u => u.name);
    rows = l.map(b => `<tr data-row="${key(b)}" class="${S.row === key(b) ? "on" : ""}">${img(shot([b.id], { w: 180, h: 132 }), key(b))}${nameTd(b, key(b))}<td class="nw">${DEF(b.id).no || '<span class="m">없음</span>'}</td><td class="nw">${dimsOf([b.id]).join(" × ")}</td><td class="nw">${g(b)}</td><td>${WHO(inU(b))}</td><td class="nw">${b.d}</td>${acts(key(b), false)}</tr>`); const b = l.find(b => key(b) === S.row);
    if (b) pv = `<h2>${esc(b.name)}</h2><img class="shot" alt="" src="${shot([b.id], { w: 580, h: 420 })}"><dl><dt>크기</dt><dd>${dimsOf([b.id]).join(" × ")} mm</dd><dt>도면번호</dt><dd>${DEF(b.id).no || "없음"}</dd><dt>근거</dt><dd>${esc(DEF(b.id).why)}</dd><dt>쓰는 설비</dt><dd>${WHO(inU(b))}</dd></dl><button class="btn main" data-do="putpart">설비에 넣기</button>`;
  } else {
    title = "자료함"; btn = "자료 추가"; const ids = Object.keys(F), ks = ["도면", "PDF", "사진과 그림", "PPT", "STEP"]; side = [["", "전체", ids.length], ...ks.map(k => [k, k, ids.filter(i => KIND(F[i].n) === k).length])]; head = TH([["파일 이름", "name"], ["형식"], ["크기", "kb"], ["설명"], ["쓰는 곳"], ["넣은 날", "d"], ["관리"]]);
    const l = sorted(ids.filter(i => shelf.within(F[i].dir,S.folder) && (!S.dir || KIND(F[i].n) === S.dir) && hit(F[i].n)), { name: i => F[i].n, d: i => F[i].d, kb: i => F[i].kb }); S.row = l.includes(S.row) ? S.row : l[0];
    rows = l.map(i => { const f = F[i]; return `<tr data-row="${i}" class="${S.row === i ? "on" : ""}">${nameTd(f, i)}<td class="nw">${EXT(f.n).toUpperCase()}</td><td class="nw">${f.kb.toLocaleString()} KB</td><td>${esc(f.note) || '<span class="m">-</span>'}</td><td>${WHO(useOf(i))}</td><td class="nw">${f.d}</td><td class="nw"><button class="lk" data-movefolder="${i}">폴더 이동</button><button class="lk" data-ren="${i}">이름 바꾸기</button><button class="lk del" data-del="${i}">삭제</button></td></tr>`; });
    const f = F[S.row]; if (f) pv = `<h2>${esc(f.n)}</h2>${preview(f)}<dl><dt>형식</dt><dd>${EXT(f.n).toUpperCase()}, ${KIND(f.n)}</dd><dt>쓰는 곳</dt><dd>${WHO(useOf(S.row))}</dd></dl><label class="m">설명<textarea data-note="${S.row}">${esc(f.note)}</textarea></label><p style="margin-top:10px">${f.pv[0] === "plan" ? '<button class="btn main" data-do="planto">이 배치도로 레이아웃 만들기</button>' : '<button class="btn main" data-do="fileto">이 자료로 설비 만들기</button>'}</p>`;
  }
  const y = $("list")?.scrollTop || 0, ph = { units: "설비 이름 찾기", parts: "부품 이름 찾기", files: "파일 이름 찾기", layouts: "레이아웃 이름 찾기" }[t];
  const paths = t==="files" ? Object.values(F).map(x=>x.dir) : (t==="parts"?B:U).map(x=>x.dir);
  const tree = t==="layouts" ? "" : shelf.folders(t,paths,t==="units"?S.dir:S.folder);
  if(t==="units")side=[];
  $("lib").innerHTML = `<aside id="side">${tree}<h3 ${t==="units"?"hidden":""}>${t === "parts" ? "보기" : t === "files" ? "형식" : "폴더"}</h3>${side.map(([k, n, c]) => k === null ? `<h3>${n}</h3>` : `<button data-dir="${esc(k)}" aria-current="${S.dir === k}">${esc(n)}<span>${c}</span></button>`).join("")}${t === "layouts" ? '<button data-do="newdir" class="m">+ 새 폴더</button>' : ""}</aside><section id="list" class="${pv ? "pv" : ""}"><div class="bar"><h1>${title}</h1>${t==="parts"?'<button class="btn" data-part="examples">내 보관함</button>':""}${btn ? `<button class="btn main" data-do="new">+ ${btn}</button>` : ""}<input id="q" type="search" placeholder="${ph}" aria-label="${ph}" value="${esc(S.q)}"><span class="sp">${t === "parts" || t === "layouts" ? "이 화면은 아직 예시입니다. 저장되지 않습니다" : `${rows.length}개`}</span></div><table><thead>${head}</thead><tbody>${rows.join("") || '<tr><td colspan="10" class="m" style="padding:24px 8px">찾는 것이 없습니다</td></tr>'}</tbody></table></section>${pv ? `<aside id="prev">${pv}</aside>` : ""}`;
  $("list").scrollTop = y; if (S.ren) { $("ren")?.focus(); $("ren")?.select?.(); }
}
const key = b => b.id + "/" + (b.u || "") + (b.c || "");

/* ---------- 작업 화면 ---------- */
const EYE = o => `<svg viewBox="0 0 24 24"><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>${o ? '<path d="M4 4l16 16"/>' : ""}</svg>`;
const seg = (at, l, v) => `<div class="seg">${l.map(([k, n]) => `<button data-${at}="${k}" aria-pressed="${k === v}">${n}</button>`).join("")}</div>`;
const motion = createMotion({S,T,camera:()=>live(),select:id=>tap(id,false),infer:()=>teaching.infer(),getRoot:()=>root,M3,P,picked,moOf: i=>moOf(i),axAt:(p,o)=>axAt(p,o),cylOf:(p,o)=>cylOf(p,o),toS:v=>toS(v),esc,toast:(...args)=>toast(...args),redraw:()=>{dirty=true;}});
function steps() {
  const o = S.lay || S.u, l = S.lay ? layStepsOf(o) : stepsOf(o);
  if (o.live && !S.lay && o.ids.length) l.push(["동작", false]);
  $("steps").innerHTML = (S.from ? `<button class="btn bk" data-do="back">← ${esc(S.from.l.name)}</button>` : "") + `<input class="nm" id="nm" aria-label="이름" value="${esc(o.name)}">` + l.map(([t, ok, n], i) => o.factory&&i!==2?"": `<button class="st ${n ? "num" : ok ? "did" : ""}" data-st="${i + 1}" aria-current="${S.step === i + 1}" title="${n ? `다른 곳 ${n}` : ok ? "됨" : "아직"}"><i>${n ? n : ok ? "✓" : i + 1}</i>${t}</button>`).join("") + `<span class="r">${o.aging?"가상 조립 예시 · 변경은 임시":o.factory?"물류 배치는 왼쪽에서 브라우저에 저장":!o.live ? "예시입니다. 저장되지 않습니다" : o.vers[0] ? `${o.vers[0].n}판, ${o.d}에 저장됨` : "아직 저장된 판이 없음"}</span>`;
}
function left() {
  const u = S.u, l = S.lay, y = $("left").scrollTop;
  if (l) $("left").innerHTML = `<div class="hd">배치도<button class="lk" data-pick>바꾸기</button></div>${l.file ? `<div class="it"><button data-st="1"><b>${esc(F[l.file].n)}</b></button></div>` : '<div class="fd m">아직 없습니다</div>'}<div class="hd">자리<span>${l.slots.length}</span><button class="lk" data-do="adds">더하기</button></div>` + l.slots.map(s => `<div class="it" aria-current="${S.slot === s.id}"><button data-slot="${s.id}"><b>${esc(s.name)}</b><small class="${uOf(s) ? "ok" : "guess"}">${uOf(s) ? (uOf(s).ids.length ? "놓음" : "만드는 중") : "빈 자리"}</small></button></div>`).join("");
  else $("left").innerHTML = `<div class="hd">자료<span>${fl(u).length}</span><button class="lk" data-pick>+ 더 넣기</button></div>${u.files.map(i => `<div class="it" aria-current="${S.step === 1 && S.pf === i}"><button data-pf="${i}"><b>${esc(F[i].n)}</b></button></div>`).join("") || '<div class="fd m">아직 없습니다</div>'}<div class="hd">부품<span>${S.parts.length}</span>${S.parts.some(p => p.src === "guess") ? `<button class="lk" data-do="mark" aria-pressed="${S.mark}">${S.mark ? "표시 끄기" : "추론만 표시"}</button>` : ""}</div>` + (S.parts.length ? S.parts.map(p => { const n = diffs(p).filter(d => !d.keep).length; return `<div class="it ${p.ed.off || p.todo ? "off" : ""}" aria-current="${picked().includes(p.id)}"><button data-id="${p.id}"><b>${esc(p.def.name)}</b><small class="${n ? "bad" : p.src === "guess" ? "guess" : "m"}">${p.todo ? "대기" : n ? "도면과 다름" : p.src === "guess" && !p.def.live && facts(u).find(r => r.id === p.id)?.see ? "치수 추론" : SRC[p.src]}</small></button><button class="eye" data-eye="${p.id}" aria-label="${esc(p.def.name)} ${p.ed.off ? "보이기" : "숨기기"}">${EYE(p.ed.off)}</button></div>`; }).join("") : '<div class="fd m">3D를 만들면 나옵니다</div>');
  $("left").scrollTop = y;
}
function ui() {
  partStore.clear();
  if(S.tab!=="assemblies"||S.u||S.lay)assembly.leave();
  stopPreview();
  if (S.step !== 7 || !S.u || S.lay) motion.leave();
  const u = S.u, l = S.lay, wk = u || l; $("lib").hidden = !!wk; $("work").hidden = $("steps").hidden = !wk; for (const b of $("menu").children) b.setAttribute("aria-current", b.dataset.tab === (l ? "layouts" : u ? "units" : S.tab)); if (!wk) return lib();
  root.visible = !l; LR.visible = !!l; steps(); left(); const n = S.step, made = S.parts.length > 0; let page = "", info = "", empty = "", chat = false;
  if (u) {
    if (n === 1) { page = pFiles(u); info = pvFile(u); } else if (n === 2) page = pFacts(u); else if (n === 6) page = made ? pSave(u) : ""; else if (n === 7 && made && u.live) info = '<div id="motionPanel" aria-label="동작 설정">경로를 읽는 중…</div>'; else if (made) { info = n === 3 ? iMake(u) : n === 4 ? iDiff(u) : iPart(); chat = n > 3; if (u.live && (n === 3 || n === 5)) info = (n === 5 && !S.busy ? teaching.panel() : "") + iMarks() + (n === 3 && !S.sel ? info.replace('<div class="hd">만든 순서</div>', iDims(u) + '<div class="hd">만든 순서</div>') : info + iDims(u)) + iKnow(u); }
    if (!made && n > 2) empty = S.busy ? `<h2>${S.kind === "build" ? "3D를 만들고 있습니다" : "자료를 읽고 있습니다"}</h2><p class="m">보통 5분에서 10분 걸립니다. 다른 화면을 봐도 계속 만듭니다</p>${S.u.live ? `<div class="mk">${srcImg(u)}<ol class="plog">${plog(S.log)}</ol></div>` : ""}` : S.err ? `<h2>만들지 못했습니다</h2><p class="bad" style="max-width:620px;margin:auto">${esc(S.err)}</p><button class="btn main" data-do="build">다시 만들기</button><button class="btn" data-st="2">읽은 내용 보기</button>` : n === 3 ? `<h2>${u.files.length ? `자료 ${u.files.length}개로 만들 수 있습니다` : "자료나 설명이 있으면 만들 수 있습니다"}</h2><p class="m">${u.files.length ? (u.live && !u.plan ? "사내 모델이 부품 목록을 만든 뒤 3D를 그립니다. 없는 부분은 추론하고 표시합니다" : `정보 수준은 ${level(u).name}입니다. 없는 부분은 추론하고 표시합니다`) : "도면 한 장, 사진 한 장으로도 시작합니다"}</p>${u.files.length ? '<button class="btn main" data-do="build">3D 만들기</button><button class="btn" data-st="2">읽은 내용 보기</button>' : '<button class="btn main" data-pick>자료 넣기</button>'}` : `<h2>3D를 만들면 볼 수 있습니다</h2><button class="btn main" data-st="3">3D 만들기로 가기</button>`;
  } else { layMesh(); if (n === 1) page = pPlan(l); else if (n === 4) page = pSave(l); else if(l.aging){info=aging.ui();$("left").innerHTML=aging.left();} else if(l.factory&&n===3){info=factory.ui();$("left").innerHTML=factory.left();} else if(l.flow&&n===3){info=flow.ui();$("left").innerHTML='<div class="hd">물류 시험 라인</div><div class="p">직선 구간 4개<br>방향 전환 4곳<br>검사 게이트 1곳</div>';} else info = iLay(l); if (n > 1 && n < 4 && !(l.flow&&n===3) && !l.file && !l.slots.length) empty = '<h2>배치도를 넣으면 자리를 찾습니다</h2><button class="btn main" data-st="1">배치도 넣기</button><button class="btn" data-do="blank">배치도 없이 자리 그리기</button>'; }
  $("page").hidden = !page; $("stage").hidden = !!page; $("page").innerHTML = page; $("work").classList.toggle("wide", !info); $("work").classList.toggle("paged", !!page); $("right").hidden = !info; const y = $("info").scrollTop; $("info").innerHTML = info; $("info").scrollTop = y; $("chat").hidden = !chat; $("chat").classList.toggle("big", n === 5);
  if (!S.busy || !S.u?.live) $("plog").hidden = true; $("empty").hidden = !empty; $("empty").innerHTML = empty; vbar(); if (chat) { log(); chatTools(); const k = picked(); $("chip").hidden = !k.length && !S.pts.length && !S.g3.length; $("chip").innerHTML = S.g3.map((m, i) => `<span>3D ${i + 1}번 ${m.z ? "화살표" : "점"}<button data-g3x="${i}" aria-label="3D ${i + 1}번 빼기">×</button></span>`).join("") + S.pts.map((p, i) => `<span>그림 ${i + 1}번<button data-unp="${i}" aria-label="그림 ${i + 1}번 빼기">×</button></span>`).join("") + k.map(i => `<span>${esc(P(i).def.name)}<button data-un="${i}" aria-label="${esc(P(i).def.name)} 빼기">×</button></span>`).join(""); $("text").placeholder = k.length ? S.u.live ? "예: 프레임에 닿게 받침을 아래로 늘려줘" : "예: 두께를 4mm 줄여줘" : S.u.live ? "예: 그림과 다른 곳이 어디야?" : "예: 전체 크기가 얼마야?"; $("text").disabled = S.busy; }
  ref(u && !page && n > 2 && n !== 7 && made); setPins(); paint();
  if(S.lay?.aging)aging.draw();
  if ($("motionPanel")) motion.enter();
}
function vbar() {
  const l = S.lay, n = S.step, on = $("empty").hidden && !$("stage").hidden && !S.busy; $("vbar").hidden = !on; $("key").hidden = !(on && cmp()); if (!on) return;
  if (n === 7) { $("vbar").innerHTML = seg("v", Object.entries(VN), S.view) + '<button class="btn" data-do="fit">전체 보기</button>'; return; }
  if (l) { $("vbar").innerHTML = seg("dim", [["2d", "2D 배치도"], ["3d", "눕혀서 3D로 보기"]], S.dim) + '<button class="btn" data-do="fit" style="height:28px">전체 보기</button>'; return; }
  $("vbar").innerHTML = seg("v", Object.entries(VN), S.view) + (n === 4 ? (sheet(S.u) && !S.u.live ? seg("mix", [["both", "겹치기"], ["draw", "도면만"], ["3d", "3D만"]], S.mix) : "") : seg("c", [["", "단면 끔"], ["x", "옆"], ["y", "앞"], ["z", "위"]], S.cut.ax) + (S.cut.ax ? `<input type="range" id="cutr" min="0" max="1" step=".005" value="${S.cut.at}" aria-label="단면 위치" style="width:130px">` : "")) + '<button class="btn" data-do="fit" style="height:28px">전체 보기</button>';
  if (n === 3 || n === 5) $("vbar").innerHTML += `<button class="btn" data-axon aria-pressed="${S.axon !== false}" style="height:28px">축 보기</button>`;
  if ((n === 3 || n === 5) && S.u.live) $("vbar").innerHTML += seg("t3", T3, S.t3) + `<button class="btn" data-do="rul" aria-pressed="${S.rul !== false}" style="height:28px">눈금</button>`;
  if (S.ref === false && refs(S.u).length) $("vbar").innerHTML += '<button class="btn" data-do="ref" style="height:28px">넣은 그림 같이 보기</button>';
  if (n === 4) $("key").innerHTML = sheet(S.u) && S.u.live ? "도면과 비교는 아직 준비 중입니다" : sheet(S.u) ? '<i></i>도면 선<i class="b"></i>도면과 다른 부품' : "비교할 도면이 없습니다";
}
/* 1 자료 넣기 */
const READ = f => f.live ? f.read : ({ sheet: () => { const n = f.pv[1].reduce((a, i) => a + (DEF(i).dims || 2), 0); return KIND(f.n) === "PDF" ? `그림과 글자 ${n * 3}개` : `선 ${Math.round(60 + f.kb * 1.24)}개, 치수 ${n}개${f.pv[1].length > 4 ? ", 부품표 15줄" : ""}`; }, photo: () => "그림으로 읽음", slide: () => "글 3줄, 그림 1장", solid: () => "구매품 모양 2개", plan: () => "선 214개, 글자 9개" })[f.pv[0]]();
const dropBox = (t, ex) => `<div class="drop"><p>${t}</p><button class="btn main" data-pick>파일 고르기</button>${ex}</div>`;
const pFiles = u => `<div class="bar"><h1>자료 넣기</h1>${referenceButton(u)}</div>${dropBox(u.live ? '<b>여기에 파일을 놓으세요.</b> <span class="m">PNG, JPG, DXF, DWG. PDF, PPTX, STEP은 준비 중입니다</span>' : '<b>예시 설비입니다.</b> <span class="m">실제 자료는 설비 보관함의 [+ 새 설비]에 넣어 주세요</span>', u.live || u.files.length ? "" : '<button class="btn" data-ex="A">예시 도면 6개</button><button class="btn" data-ex="C">예시 사진 1장</button>')}<table><thead><tr><th>파일 이름</th><th>형식</th><th>읽은 결과</th><th>설명 (만들 때 함께 씁니다)</th><th>넣은 날</th><th>관리</th></tr></thead><tbody>${u.files.map(i => [F[i], i]).filter(([f]) => f).map(([f], i) => `<tr data-pf="${u.files[i]}" data-row="1" class="${S.pf === u.files[i] ? "on" : ""}"><td><b>${esc(f.n)}</b></td><td class="nw">${EXT(f.n).toUpperCase()}</td><td>${READ(f)}</td><td><input data-note="${u.files[i]}" aria-label="${esc(f.n)} 설명" value="${esc(f.note)}" placeholder="없음"></td><td class="nw">${f.d}</td><td><button class="lk del" data-fdel="${u.files[i]}">빼기</button></td></tr>`).join("") || '<tr><td colspan="6" class="m" style="padding:20px 8px">아직 넣은 자료가 없습니다</td></tr>'}</tbody></table>${u.files.length ? `<p style="margin-top:14px"><button class="btn" data-st="2">읽은 내용 보기</button> <button class="btn main" data-st="3">${u.ids.length ? "3D 보기" : "3D 만들기"}</button></p>` : ""}`;
/* 그림에 표시하기: 만들 범위와 캐드 기호 */
const MT = { sel: "고르기", b: "만들 범위", rot: "회전축", lin: "직선 이동", drv: "구동원", lnk: "동력 연결", fix: "고정" }, MO = { drv: ["모터", "실린더"], lnk: ["벨트", "체인", "기어", "직결"] }, mkOf = i => F[i].mk ||= { b: null, s: [] };
const mkN = i => { const k = F[i]?.mk; return k ? k.s.length + (k.b ? 1 : 0) : 0; }, mkAll = u => u.files.flatMap(i => F[i].mk?.s || []);
const boxOf = f => f.live ? [560, Math.round(560 * f.h / f.w)] : ({ photo: [560, 420], slide: [560, 315] })[f.pv[0]] || [560, 396];
function sym(m, W, H, on, n) { // 기호 하나를 그림 좌표로
  const [x, y] = [m.a[0] * W, m.a[1] * H], [X, Y] = m.z ? [m.z[0] * W, m.z[1] * H] : [x, y], L = Math.hypot(X - x, Y - y) || 1, u = (X - x) / L, v = (Y - y) / L, tip = (px, py, a, b) => `M${px - a * 11 - b * 5} ${py - b * 11 + a * 5}L${px} ${py}L${px - a * 11 + b * 5} ${py - b * 11 - a * 5}`; let d = "", t = "";
  if (m.k === "rot") { d = `<path class="ax" d="M${x - u * 14} ${y - v * 14}L${X + u * 14} ${Y + v * 14}"/><path d="M${X - v * 13 + u * 2} ${Y + u * 13 + v * 2}A6 13 ${Math.atan2(v, u) * 57.3} 1 1 ${X + v * 13 + u * 2} ${Y - u * 13 + v * 2}"/><path d="${tip(X + v * 13 + u * 2, Y - u * 13 + v * 2, -u * .9 + v * .3, -v * .9 - u * .3)}"/>`; }
  if (m.k === "lin") d = `<path d="M${x} ${y}L${X} ${Y}"/><path d="${tip(X, Y, u, v)}${tip(x, y, -u, -v)}"/>`;
  if (m.k === "lnk") { d = `<path d="M${x} ${y}L${X} ${Y}"/><circle class="f" cx="${x}" cy="${y}" r="4.5"/><circle class="f" cx="${X}" cy="${Y}" r="4.5"/>`; t = `<text x="${(x + X) / 2}" y="${(y + Y) / 2 - 8}" font-size="14">${m.o}</text>`; }
  if (m.k === "drv") m.o === "실린더" ? d = `<path class="w" d="M${x - 17} ${y - 8}h24v16h-24zM${x + 1} ${y - 8}v16M${x + 1} ${y}h20"/>` : (d = `<circle class="w" cx="${x}" cy="${y}" r="13"/>`, t = `<text x="${x}" y="${y + 5}" font-size="14">M</text>`);
  if (m.k === "fix") d = `<path d="M${x - 16} ${y}h32M${x - 12} ${y}l-6 9M${x - 4} ${y}l-6 9M${x + 4} ${y}l-6 9M${x + 12} ${y}l-6 9"/>`;
  return `<g class="sy${on ? " on" : ""}">${on && m.z ? `<circle class="h" cx="${x}" cy="${y}" r="6"/><circle class="h" cx="${X}" cy="${Y}" r="6"/>` : ""}<g class="hl">${d.replace(/class="(ax|f|w)"/g, "")}</g>${d}${t}${n ? `<text font-size="14" class="n" x="${Math.min(x, X) - 14}" y="${Math.min(y, Y) - 10}">${n}</text>` : ""}</g>`;
}
function marked(i, ed) { const f = F[i], k = f.mk, [W, H] = boxOf(f); return `<div class="mk${ed ? " ed" : ""}" data-mk="${i}">${preview(f)}${k || ed ? `<svg viewBox="0 0 ${W} ${H}">${k?.b ? `<rect class="bx${S.mi === "b" && ed ? " on" : ""}" x="${k.b[0] * W}" y="${k.b[1] * H}" width="${k.b[2] * W}" height="${k.b[3] * H}"/>` : ""}${(k?.s || []).map((m, n) => sym(m, W, H, ed && S.mi === n, ed ? n + 1 : 0)).join("")}</svg>` : ""}</div>`; }
const HINT = { sel: "기호를 끌면 옮겨집니다. 끝의 동그라미를 끌면 방향이 바뀝니다.", b: "만들 설비를 네모로 감싸세요. 네모가 없으면 가장 크게 보이는 설비를 만듭니다.", rot: "축을 따라 끌어 그으세요. 중심선과 회전 화살표가 그려집니다.", lin: "움직이는 방향으로 끌어 그으세요.", drv: "모터나 실린더가 있는 곳을 누르세요.", lnk: "힘을 주는 곳에서 받는 곳까지 끌어 이으세요.", fix: "움직이지 않게 고정된 곳을 누르세요." };
function markUi(i) {
  S.mf = i; S.mt ||= "sel"; const k = mkOf(i), body = `<div class="zb">${Object.entries(MT).map(([t, n]) => `<button class="btn${S.mt === t ? " main" : ""}" data-mt="${t}" aria-pressed="${S.mt === t}">${n}</button>`).join("")}<button class="btn" data-mu ${S.mh?.length ? "" : "disabled"} style="margin-left:auto">되돌리기</button></div><p class="m" style="margin-bottom:8px">${HINT[S.mt]}</p><div class="mg"><div>${marked(i, true)}</div><div class="ml">${k.b ? `<div class="mt${S.mi === "b" ? " on" : ""}"><b>범위</b><span>네모 안의 설비만 만듭니다</span><button class="lk" data-mkd="b">지우기</button></div>` : ""}${k.s.map((m, n) => `<div class="mt${S.mi === n ? " on" : ""}"><b>${n + 1}. ${MT[m.k]}</b>${MO[m.k] ? `<select data-mko="${n}" aria-label="${n + 1}번 종류">${MO[m.k].map(o => `<option ${o === m.o ? "selected" : ""}>${o}</option>`).join("")}</select>` : "<span></span>"}<button class="lk" data-mkd="${n}">지우기</button><input data-mkt="${n}" aria-label="${n + 1}번 메모" value="${esc(m.t)}" placeholder="메모 (예: 주조물, 이 롤러만 구동)"></div>`).join("") || (k.b ? "" : '<p class="m">표시한 것이 없습니다. 표시하지 않아도 만들 수 있습니다.</p>')}</div></div><div class="zf"><span class="m">표시한 것은 모델의 추론보다 먼저 씁니다</span><button class="btn main" data-mend>다 했습니다</button></div>`;
  dlg(`${F[i].n}에 표시하기`, body, true);
}
const mkSave = () => { (S.mh ||= []).push(JSON.stringify(F[S.mf].mk || { b: null, s: [] })); }, mkEnd = () => { $("dlg").close(); const u = S.u, f = F[S.mf]; if (f?.live) { LIVE.saveFile(f.id, { mk: f.mk && (f.mk.b || f.mk.s.length) ? f.mk : null }).then(() => u && LIVE.call("GET", LIVE.unitUrl(u))).then(s => { if (s) { u.oldPlan = s.old_plan; u.stale = s.stale; if (S.u === u && !S.busy) ui(); } }).catch(() => {}); } S.mf = S.mi = null; S.mh = []; if (!u || u.live) return ui(); if (u.ids.length) u.stale = true; applyMk(u); ui(); };
function applyMk(u) { const l = mkAll(u).find(m => m.k === "lnk"), r = u.files.length && facts(u).find(r => r.id === "coup"); if (l && r && !sheet(u)) Object.assign(r, { conf: "높음", why: `그림에 표시하신 내용: ${l.o}`, nm: `구동부 (${l.o})` }); }
{ let o = null; const at = (e, el) => { const r = el.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height].map(v => Math.round(Math.max(0, Math.min(1, v)) * 1000) / 1000); };
  const near = (p, W, H) => { const k = mkOf(S.mf), D = (a, b) => Math.hypot((a[0] - b[0]) * W, (a[1] - b[1]) * H); for (let n = k.s.length - 1; n >= 0; n--) { const m = k.s[n]; if (m.z && S.mi === n) { if (D(p, m.a) < 12) return [n, "a"]; if (D(p, m.z) < 12) return [n, "z"]; } const z = m.z || m.a, L = ((z[0] - m.a[0]) * W) ** 2 + ((z[1] - m.a[1]) * H) ** 2, t = L ? Math.max(0, Math.min(1, ((p[0] - m.a[0]) * (z[0] - m.a[0]) * W * W + (p[1] - m.a[1]) * (z[1] - m.a[1]) * H * H) / L)) : 0; if (D(p, [m.a[0] + (z[0] - m.a[0]) * t, m.a[1] + (z[1] - m.a[1]) * t]) < (m.z ? 12 : 18)) return [n, "m"]; } const b = k.b; return b && p[0] > b[0] && p[0] < b[0] + b[2] && p[1] > b[1] && p[1] < b[1] + b[3] ? ["b", "m"] : null; };
  const re = () => { const el = document.querySelector("#dlgb .mk.ed"); if (el) el.outerHTML = marked(S.mf, true); };
  document.addEventListener("pointerdown", e => { const el = e.target.closest?.(".mk.ed"); if (!el) return; e.preventDefault(); const k = mkOf(S.mf), p = at(e, el), [W, H] = boxOf(F[S.mf]), t = S.mt, r = el.getBoundingClientRect(), box = { getBoundingClientRect: () => r };
    if (t === "sel") { const h = near(p, W, H); S.mi = h ? h[0] : null; if (h) { mkSave(); o = { box, p, h, was: JSON.parse(JSON.stringify(h[0] === "b" ? k.b : k.s[h[0]])) }; } return re(); }
    mkSave(); if (t === "b") { o = { box, p, t }; S.mi = "b"; } else { k.s.push({ k: t, a: p, ...(t === "drv" || t === "fix" ? null : { z: p }), ...(MO[t] && { o: MO[t][0] }), t: "" }); S.mi = k.s.length - 1; if (t === "drv" || t === "fix") return markUi(S.mf); o = { box, p, t }; } });
  document.addEventListener("pointermove", e => { if (!o) return; const q = at(e, o.box), k = mkOf(S.mf), c = v => Math.max(0, Math.min(1, v)), dx = q[0] - o.p[0], dy = q[1] - o.p[1]; o.mv = true;
    if (o.t === "b") k.b = [Math.min(o.p[0], q[0]), Math.min(o.p[1], q[1]), Math.abs(dx), Math.abs(dy)]; else if (o.t) k.s[S.mi].z = q; else if (o.h[0] === "b") k.b = [Math.max(0, Math.min(1 - o.was[2], o.was[0] + dx)), Math.max(0, Math.min(1 - o.was[3], o.was[1] + dy)), o.was[2], o.was[3]]; else { const m = k.s[o.h[0]]; if (o.h[1] !== "m") m[o.h[1]] = q; else { m.a = [c(o.was.a[0] + dx), c(o.was.a[1] + dy)]; if (m.z) m.z = [c(o.was.z[0] + dx), c(o.was.z[1] + dy)]; } } re(); });
  const end = () => { if (!o) return; const k = mkOf(S.mf), m = k.s[S.mi]; if (!o.mv || o.t && (o.t === "b" ? k.b[2] < .03 || k.b[3] < .03 : Math.hypot(m.z[0] - m.a[0], m.z[1] - m.a[1]) < .03)) { const b = S.mh.pop(); if (o.t) { F[S.mf].mk = JSON.parse(b); S.mi = null; } } o = null; markUi(S.mf); }; document.addEventListener("pointerup", end); document.addEventListener("pointercancel", end); }
const pvFile = u => { const f = F[S.pf], n = mkN(S.pf); return f && u.files.includes(S.pf) ? `<div class="hd">미리 보기</div><div class="p"><p style="margin-bottom:8px"><b>${esc(f.n)}</b> <span class="m">${READ(f)}</span></p>${f.pv[0] === "solid" ? preview(f) : `<button class="pvb" data-mopen="${S.pf}" aria-label="크게 열어 표시하기">${marked(S.pf)}</button><p style="margin-top:8px"><button class="btn" data-mopen="${S.pf}">그림에 표시하기</button> <span class="m">${n ? `표시 ${n}개` : "만들 범위와 회전축, 구동 위치"}</span></p>`}</div>` : '<div class="hd">미리 보기</div><div class="p m">파일을 고르면 나옵니다</div>'; };
/* 3D의 축: 모델이 이해한 움직임을 같은 기호로 보여 준다 */
const MV = { screw: ["rot", "x"], coup: ["rot", "x"], table: ["lin", "x"], cvR: ["rot", "y"] }, AXN = { x: "좌우", y: "앞뒤", z: "위아래" }, moOf = id => { const u = S.u; return u?.mo?.[id] || DEF(id)?.mv || (MV[id] ? { k: MV[id][0], ax: MV[id][1] } : { k: "", ax: "x" }); }, AXG = new T.Group();
const toS = a => V3(...a).add(V3(...(S.u.shift || [0, 0, 0]))), toM = v => [0, 1, 2].map(k => Math.round((v.getComponent(k) - (S.u.shift || [0, 0, 0])[k]) * 10) / 10); // 모델 좌표와 화면 좌표
const AX3 = d => "xyz"[d.map(Math.abs).indexOf(Math.max(...d.map(Math.abs)))];
const cylOf = (p, o) => (p.def.cyl || []).find(c => AX3(c.d) === o.ax); // 그 방향의 가장 넓은 원통
const RUL = new T.Group(), GM = new T.Group(), empt = G => { while (G.children.length) { const c = G.children[0]; G.remove(c); c.geometry.dispose(); c.material.dispose(); } };
function ruler() { // XYZ축과 눈금: 설비의 왼쪽 앞 아래 모서리를 따라 그린다. 숫자는 모델 좌표(mm)
  root.add(RUL, GM); empt(RUL); empt(GM); $("tk").innerHTML = ""; const on = S.u && !S.lay && (S.step === 3 || S.step === 5) && S.parts.length; if (!on || !gl) return; const w = SZ / 700 / S.k;
  if (S.rul !== false) { const b = bounds(null, true), lo = b.min.clone(), hi = b.max.clone(), off = 34 * w, L = Math.max(...hi.clone().sub(lo).toArray()), raw = L / 6, e = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 5, 10].map(n => n * e).find(n => n >= raw), sh = V3(...(S.u.shift || [0, 0, 0])), base = V3(lo.x - off, lo.y - off, lo.z); let h = "";
    ["x", "y", "z"].forEach((a, k) => { const col = [0xd23b2f, 0x2a8a4f, 0x2461c9][k], dir = V3().setComponent(k, 1), tk = V3().setComponent(k === 0 ? 1 : 0, -10 * w), end = hi.getComponent(k) + 60 * w, P0 = [], add = (p, q) => P0.push(...p.toArray(), ...q.toArray()), at = v => base.clone().setComponent(k, v);
      add(at(lo.getComponent(k)), at(end)); const t0 = Math.ceil((lo.getComponent(k) - sh.getComponent(k)) / st - 1e-6) * st; for (let v = t0; v + sh.getComponent(k) <= hi.getComponent(k) + 1e-6; v += st) { const p = at(v + sh.getComponent(k)); add(p, p.clone().add(tk)); h += `<span data-p="${p.clone().addScaledVector(tk, 2.4).toArray()}" class="${a}">${Math.round(v * S.k)}</span>`; }
      h += `<b data-p="${at(end + 22 * w).toArray()}" class="${a}">${a.toUpperCase()}</b>`; const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(P0, 3)); RUL.add(new T.LineSegments(g, new T.LineBasicMaterial({ color: col }))); const c = new T.Mesh(new T.ConeGeometry(6 * w, 20 * w, 12), new T.MeshBasicMaterial({ color: col })); c.position.copy(at(end)); c.quaternion.setFromUnitVectors(V3(0, 1, 0), dir); RUL.add(c); });
    $("tk").innerHTML = h; }
  const M = () => new T.MeshBasicMaterial({ color: 0xd9480f, depthTest: false, transparent: true }), put = m => { m.renderOrder = 11; GM.add(m); }, dot = p => { const m = new T.Mesh(new T.SphereGeometry(6 * w, 16, 12), M()); m.position.copy(p); put(m); };
  for (const m of [...S.g3, ...(S.g0 ? [{ k: "pt", a: S.g0.a }] : [])]) { const a = toS(m.a); dot(a); if (!m.z) continue; const b = toS(m.z), d = b.clone().sub(a), n = d.length(); if (n < 1) continue; d.normalize(); const hd = Math.min(n * .5, 34 * w), rod = new T.Mesh(new T.CylinderGeometry(2.6 * w, 2.6 * w, n - hd, 10), M()), tip = new T.Mesh(new T.ConeGeometry(9 * w, hd, 16), M()); for (const [o, q] of [[rod, (n - hd) / 2], [tip, n - hd / 2]]) { o.position.copy(a).addScaledVector(d, q); o.quaternion.setFromUnitVectors(V3(0, 1, 0), d); put(o); } }
}
function ticks() { const w = $("stage").clientWidth, H = $("stage").clientHeight; for (const e of $("tk").children) { const v = V3(...e.dataset.p.split(",").map(Number)).multiplyScalar(S.k).project(live()), x = (v.x + 1) / 2 * w, y = (1 - v.y) / 2 * H; e.hidden = v.z > 1 || x < 8 || y < 44 || x > w - 8 || y > H - 8; e.style.transform = `translate(${Math.round(x)}px,${Math.round(y)}px) translate(-50%,-50%)`; } }
/* 3D에 짚기: 부품의 표면을 누르면 그 점의 좌표가 나온다 */
const T3 = [["", "고르기"], ["pt", "점"], ["arr", "화살표"], ["ax", "축 놓기"]], HINT3 = { pt: "3D에서 짚을 곳을 누르세요", arr: "화살표가 시작하는 곳을 누르세요", ax: "회전축을 놓을 부품의 둥근 면을 누르세요" };
function point3(e) {
  aimR(e); const h = ray.intersectObjects(S.parts.filter(seen).map(p => M3.get(p.id)?.face).filter(Boolean), false).find(h => !S.cut.ax || plane.distanceToPoint(h.point) >= 0), q = h ? h.point : ray.ray.intersectPlane(floor, V3()); if (!q) return; const v = q.clone().divideScalar(S.k), a = toM(v), id = h?.object.userData.id;
  if (motion.pickPoint(v)) return;
  if (S.t3 === "ax") { if (!id) return toast(HINT3.ax); const p = P(id), o = moOf(id), pd = V3(...p.ed.d), l = p.def.cyl || [], far = c => Math.abs(V3(...c.p).add(pd).sub(v).cross(V3(...c.d)).length() - c.r), c = [...l].sort((x, y) => far(x) - far(y))[0], m = c ? { k: "rot", ax: AX3(c.d), dir: c.d, at: toM(V3(...c.p).add(pd)) } : { k: "rot", ax: o.ax || "x", at: toM(p.box.getCenter(V3())) }; setMo(id, m, "회전축을 놓음"); S.t3 = ""; $("toast").hidden = true; S.sel = id; S.more = []; if (!c) toast("둥근 면이 없는 부품이라 가운데에 놓았습니다. 오른쪽에서 옮길 수 있습니다"); return ui(); }
  if (S.g3.length > 8) return toast("표시는 9개까지 놓을 수 있습니다"); const pid = id ? P(id).def.pid : ""; if (S.t3 === "arr" && !S.g0) { S.g0 = { a, pid }; toast("화살표가 끝나는 곳을 누르세요"); return ui(); }
  S.g3.push(S.t3 === "arr" ? { k: "arr", a: S.g0.a, z: a, pid: S.g0.pid, to: pid } : { k: "pt", a, pid }); S.g0 = null; S.t3 = ""; $("toast").hidden = true; if (S.step !== 5) S.step = S.u.step = 5; ui(); $("text").focus({ preventScroll: true });
}
const setMo = (id, m, t) => { (S.u.mo ||= {})[id] = { ...m, me: true }; ver(`${P(id).def.name}의 ${t}`); };
const g3Text = () => S.g3.map((m, i) => ({ n: i + 1, kind: m.z ? "화살표" : "점", ...(m.z ? { from: m.a, to: m.z } : { at: m.a }), ...(m.pid ? { part: m.pid } : {}), ...(m.to && m.to !== m.pid ? { to_part: m.to } : {}) }));
const iMarks = () => S.g3.length ? `<div class="hd">3D에 표시한 것<button class="lk" data-do="g3clear">모두 지우기</button></div><div class="p g3">${S.g3.map((m, i) => `<p><b>${i + 1}번 ${m.z ? "화살표" : "점"}</b> <button class="lk del" data-g3x="${i}">빼기</button></p>${[["a", m.z ? "시작" : "자리"], ...(m.z ? [["z", "끝"]] : [])].map(([f, t]) => `<div>${t}${[0, 1, 2].map(k => `<label>${"XYZ"[k]}<input data-g3="${i}" data-f="${f}" data-k="${k}" inputmode="decimal" value="${m[f][k]}"></label>`).join("")}</div>`).join("")}`).join("")}<p class="m">숫자를 바꾸면 공간의 아무 곳에나 놓을 수 있습니다.</p></div>` : "";
function axes() {
  root.add(AXG); while (AXG.children.length) { const c = AXG.children[0]; AXG.remove(c); c.geometry.dispose(); } const on = S.u && !S.lay && S.axon !== false && (S.step === 3 || S.step === 5) && !S.busy; AXG.visible = !!on; if (!on) return;
  const w = SZ / 700, M = new T.MeshBasicMaterial({ color: 0x1d5bbf, depthTest: false, transparent: true }), rod = (a, b) => { const d = b.clone().sub(a), g = new T.CylinderGeometry(1.7 * w, 1.7 * w, d.length(), 8), m = new T.Mesh(g, M); m.position.copy(a).addScaledVector(d, .5); m.quaternion.setFromUnitVectors(V3(0, 1, 0), d.normalize()); m.renderOrder = 9; AXG.add(m); };
  for (const p of S.parts) { const o = S.sel===p.id ? teaching.display(p) : moOf(p.id); if (!o.k || p.todo || p.ed.off || p.id === "coup" && P("screw")) continue; if (p.def.live && S.sel && S.sel !== p.id) continue; const q0 = p.def.live && p.def.boxes?.length > 1 && o.k === "rot" ? new T.Box3(V3(...p.def.boxes[0][0]), V3(...p.def.boxes[0][1])) : p.gb.clone(), b = q0.translate(V3(...p.ed.d)), c = b.getCenter(V3()), h = b.getSize(V3()), cy = o.k === "rot" && p.def.live && cylOf(p, o), e = o.dir ? V3(...o.dir) : cy ? V3(...cy.d) : V3(+(o.ax === "x"), +(o.ax === "y"), +(o.ax === "z")), L = Math.max(60 * w, h[o.ax]), f = V3(Math.abs(e.x) < .7 ? 1 : 0, Math.abs(e.x) < .7 ? 0 : 1, 0).cross(e).normalize(), g = e.clone().cross(f), at = (s, q, r) => c.clone().addScaledVector(e, s).addScaledVector(f, q).addScaledVector(g, r);
    if (o.k === "rot") { if (o.at) c.copy(toS(o.at)); else if (cy) c.copy(V3(...cy.p)).add(V3(...p.ed.d)); }
    if (p.id === "cvR") { c.x = b.min.x + 20; } if (o.k === "rot") { let s = -L / 2 - 60 * w; const E = L / 2 + 90 * w; while (s < E) { rod(at(s, 0, 0), at(Math.min(E, s + 34 * w), 0, 0)); if (s + 44 * w < E) rod(at(s + 41 * w, 0, 0), at(s + 46 * w, 0, 0)); s += 53 * w; } const q = E - 24 * w, r = 30 * w, N = 20; let z = null; for (let i = 0; i <= N; i++) { const t = i / N * 4.9, n = at(q, Math.cos(t) * r, Math.sin(t) * r); if (z) rod(z, n); z = n; } const bk = k => at(q, Math.cos(4.9 - .42) * (r + k), Math.sin(4.9 - .42) * (r + k)); rod(bk(9 * w), z); rod(bk(-9 * w), z); }
    else { if (o.at) c.copy(toS(o.at)); else c.z = b.max.z + (p.id === "table" ? 100 : 24) * w; const E = L / 2 + 30 * w; rod(at(-E, 0, 0), at(E, 0, 0)); for (const s of [-1, 1]) for (const k of [-1, 1]) rod(at(s * (E - 20 * w), k * 11 * w, 0), at(s * E, 0, 0)); } }
}
const axAt = (p, o) => { if (o.at) return o.at; const c = o.k === "rot" && cylOf(p, o); return toM(c ? V3(...c.p).add(V3(...p.ed.d)) : p.box.getCenter(V3())); };
let axisRun = null;
function stopPreview() {
  if (!axisRun) return;
  cancelAnimationFrame(axisRun.frame);
  for (const m of axisRun.groups) {
    m.position.set(0, 0, 0); m.quaternion.identity(); m.updateMatrix();
  }
  axisRun = null; dirty = true;
}
function previewAxis() {
  stopPreview();
  const p = P(S.sel);
  if (!p || S.busy) return;
  const o = teaching.display(p);
  if (!o.k) return;
  const cy = o.k === "rot" && cylOf(p, o);
  const axis = V3(...(o.dir || cy?.d || ["x","y","z"].map(k => +(k === o.ax)))).normalize();
  const pivot = toS(axAt(p, o)), start = performance.now();
  const groups = picked().map(id => M3.get(id)?.mv).filter(Boolean);
  axisRun = { groups };
  function frame(now) {
    const phase = (now - start) / 3200;
    if (phase >= 1) return stopPreview();
    const f = Math.sin(2 * Math.PI * phase) ** 3;
    for (const m of groups) {
      if (o.k === "lin") m.position.copy(axis).multiplyScalar(40 * f / S.k);
      else {
        m.quaternion.setFromAxisAngle(axis, f * Math.PI / 3);
        m.position.copy(pivot).applyQuaternion(m.quaternion).negate().add(pivot);
      }
      m.updateMatrix();
    }
    dirty = true; axisRun.frame = requestAnimationFrame(frame);
  }
  axisRun.frame = requestAnimationFrame(frame);
}
$("info").addEventListener("click", e => {
  if (e.target.id === "previewAxis") previewAxis();
  if (e.target.id === "resetAxis") stopPreview();
});
const teaching = createTeaching({S,P,moOf,axAt,toM,esc,toast,goStep});
$("info").addEventListener("change",e=>{
  if(e.target.id!=="teachRole" || !S.sel || S.busy) return;
  const role=e.target.value, u=S.u, m={...moOf(S.sel)};
  if(role==="auto") delete m.role;
  else m.role=role;
  (u.mo ||= {})[S.sel]=m;
  store();ui();
});
function iMove(p) { const o = teaching.display(p), mk = mkAll(S.u), k = o.k && mk.some(m => m.k === o.k), l = mk.find(m => m.k === "lnk"), d = mk.find(m => m.k === "drv"), s = (n, l, v) => `<select data-mo="${n}" aria-label="${n === "k" ? "움직임" : "방향"}">${l.map(([a, b]) => `<option value="${a}" ${a === v ? "selected" : ""}>${b}</option>`).join("")}</select>`; return `<div class="hd">움직임</div><div class="p"><dl><dt>종류</dt><dd>${s("k", [["", "고정"], ["rot", "회전"], ["lin", "직선"]], o.k)}</dd>${o.k ? `<dt>축의 방향</dt><dd>${s("ax", Object.entries(AXN), o.ax)}</dd>${p.def.live ? (a => `<dt>축의 자리</dt><dd class="g3"><div>${[0, 1, 2].map(k => `<label>${"XYZ"[k]}<input data-mat="${k}" inputmode="decimal" value="${a[k]}"></label>`).join("")}</div><button class="lk" data-t3="ax">3D에서 누르기</button>${o.me ? ' <button class="lk" data-do="axauto">자동으로</button>' : ""}</dd>`)(axAt(p, o)) : ""}<dt>구동원</dt><dd>${d ? d.o : p.def.live ? esc(p.def.mv?.driver || "모름") : P("motor") ? "모터" : "모름"}</dd><dt>연결</dt><dd>${l ? l.o : p.def.live ? esc(p.def.mv?.by || "모름") : sheet(S.u) ? "직결 (커플링)" : "모름"}</dd>` : ""}<dt>근거</dt><dd class="${k || o.me ? "" : "guess"}">${o.me ? "여기서 고침" : k ? "그림에 표시함" : "추론"}</dd></dl>${o.k && !S.busy ? `<button class="btn" id="previewAxis">축 미리보기</button> <button class="btn" id="resetAxis">원위치</button><p class="m">선택한 부품 함께 · ${o.k === "lin" ? "±40 mm" : "±60°"} · 실제 한계 미적용</p>` : ""}</div>`; }
/* 2 읽은 내용 */
const WHD = ["real", "realY", "realZ"];
function sizeBox(u) { // 전체 크기의 가이드. 넣지 않아도 만든다. 3D가 있으면 지금 크기를 추천값으로 보인다
  const set = WHD.some(k => u[k]), made = u.ids.length && !sheet(u);
  return `<div class="g3" style="margin-top:8px"><b>전체 크기 (mm)</b> <span class="${set ? "ok" : "guess"}">${set ? "직접 입력" : made ? "추천값" : "모르면 비워 두세요"}</span>${set ? ' <button class="lk" data-do="nosize">지우기</button>' : ""}<div>${WHD.map((k, i) => `<label style="white-space:nowrap">${["가로", "폭", "높이"][i]}<input data-sz="${k}" inputmode="decimal" aria-label="전체 ${["가로", "폭", "높이"][i]} mm" value="${u[k] || made && u.want?.[i] || ""}"></label>`).join("")}</div>${made ? `<p>${set ? "넣지 않은 값은 지금 3D의 비율로 채웠습니다. 다시 만들면 이 크기에 맞춥니다." : "사진에서 어림한 크기입니다. 아는 값만 고치면 됩니다."}</p>` : ""}</div>`;
}
const setSize = (u, o) => { Object.assign(u, o); if (!u.live) return ui(); LIVE.save(u).then(() => { if (S.u === u) ui(); }); };
function pFacts(u) {
  if (u.live && (S.busy || !u.plan)) return `<div class="bar"><h1>읽은 내용</h1>${referenceButton(u)}</div>${S.busy ? `<div class="drop"><p><b id="pgt">자료를 읽는 중</b> <span class="m">사내 모델이 보이는 부품과 안 보여도 있어야 하는 부품의 목록을 씁니다. 1분쯤 걸립니다</span></p><button class="btn" data-do="halt">멈춤</button></div>` : !u.files.length ? '<div class="drop"><p>자료를 넣으면 부품 목록이 나옵니다</p><button class="btn main" data-st="1">자료 넣기</button></div>' : `<div class="drop"><p>${S.err ? `<span class="bad">${esc(S.err)}</span>` : "아직 부품 목록이 없습니다"}</p><button class="btn main" data-do="read">부품 목록 만들기</button></div>`}`;
  const f = facts(u), v = level(u), sel = (r, k, o) => `<select data-fk="${k}" data-fi="${r.id}" aria-label="${esc(r.nm || DEF(r.id).name)}">${o.map(x => `<option ${String(r[k]) === x[0] ? "selected" : ""} value="${x[0]}">${x[1]}</option>`).join("")}</select>`, yn = [["true", "있음"], ["false", "없음"]], q = asks(u), low = f.filter(r => r.conf === "낮음").length, pic = u.files.find(i => ["photo", "slide"].includes(F[i].pv[0])), box = u.files.find(i => F[i].mk?.b), pts = mkAll(u).length;
  return `<div class="bar"><h1>읽은 내용</h1>${referenceButton(u)}<span class="m">틀린 곳은 표에서 고칠 수 있습니다</span></div>${u.live && u.oldPlan ? '<div class="drop"><p class="guess">자료가 바뀌었습니다. 아래는 바뀌기 전의 목록입니다</p><button class="btn main" data-do="read">부품 목록 다시 만들기</button></div>' : ""}${u.live && u.plan?.machine ? `<p style="margin-bottom:12px"><b>모델이 이해한 설비</b> ${esc(u.plan.machine)}</p>` : ""}<div class="two"><div><h3 style="margin-bottom:6px">정보 수준</h3><div class="lvl">${["낮음", "보통", "높음"].map((n, i) => `<span class="${i === v.i ? "on" : ""}">${n}</span>`).join("")}</div><p style="margin-top:8px">${v.why}</p><p class="m">아래 표의 있고 없음으로 정한 참고 값입니다. 낮아도 만들 수 있습니다.</p>${pic ? `<p style="margin-top:6px"><b>만들 설비</b> ${box ? `${esc(F[box].n)}의 네모 안` : "네모가 없어 가장 크게 보이는 설비로 정했습니다"}${pts ? `, 표시 ${pts}개` : ""} <button class="lk" data-mopen="${box || pic}">그림에 표시하기</button></p>` : ""}</div><div><h3>더 주면 좋아지는 것</h3><ol>${v.tip.map(([a, b, k]) => `<li><b>${esc(a)}</b> <span class="m">${esc(b)}</span>${k ? `` : ""}</li>`).join("") || "<li>더 필요한 자료가 없습니다</li>"}</ol>${sizeBox(u)}<p style="margin-top:8px"><button class="btn" data-pick>자료 더 넣기</button> <button class="btn main" data-st="3">${u.ids.length ? "3D 보기" : "이대로 3D 만들기"}</button></p></div></div>
  ${q.length ? `<div class="qs"><h3>확인해 주세요 <span class="m">답하지 않아도 추론으로 만듭니다</span></h3>${q.map((r, n) => `<p><span>${n + 1}. ${esc(askOf(r)[0])}${r.nm && r.ask ? ` <span class="m">(${esc(r.nm)})</span>` : ""}</span>${askOf(r)[1].map(v => `<button class="btn" data-ans="${r.id}" data-av="${esc(v)}">${esc(v)}</button>`).join("")}${r.ask && !r.ask.a.length ? `<input data-anst="${r.id}" aria-label="답" placeholder="답을 쓰고 Enter" style="width:200px">` : ""}<button class="lk" data-ans="${r.id}" data-av="">모름</button></p>`).join("")}</div>` : ""}${low ? `<p class="guess" style="margin-bottom:8px">확신이 낮은 부품이 ${low}개 있습니다. 모델이 추론한 것이라 틀릴 수 있습니다.</p>` : ""}
  ${u.live ? '<p class="m">이 목록은 초안입니다. 3D는 사진 전체를 기준으로 만들며, 사진과 다른 항목은 빠지거나 바뀔 수 있습니다. 표에서 직접 고친 항목은 그대로 지킵니다. 분리 수준은 필요할 때만 고르세요. 일체형은 한 형상, 유닛형은 함께 다루는 묶음, 부품형은 따로 고를 부품으로 만듭니다.</p>' : ""}
  <table><thead><tr><th>부품</th>${u.live ? "<th>분리 수준</th>" : ""}<th>수량</th><th>보임/추론</th><th>확신</th><th>근거</th><th>부품도</th><th>보는 방향</th><th>치수</th><th>실제 길이 (mm)</th><th>구매품 STEP</th></tr></thead><tbody>${f.map(r => { const d = DEF(r.id) || { name: r.nm, qty: "" }, mk = u.mo?.[r.id]?.k ?? r.mv?.k ?? MV[r.id]?.[0]; return `<tr><td><b>${esc(r.nm || d.name)}</b>${mk ? ` <span class="m">${{ rot: "회전", lin: "직선" }[mk] || ""}</span>` : ""}</td>${u.live ? `<td>${sel(r, "mode", [["", "맡김"], ...modes.map(m => [m,m])])}</td>` : ""}<td class="nw">${esc(r.qty || d.qty)}</td><td>${sel(r, "see", [["true", "보임"], ["false", "추론"]])}</td><td class="nw ${r.conf === "낮음" ? "bad" : r.conf === "보통" ? "guess" : ""}">${r.conf}</td><td class="${r.see ? "" : "guess"}">${esc(r.why)}</td><td>${r.buy ? '<span class="m">-</span>' : sel(r, "dw", yn)}</td><td>${sel(r, "view", [...new Set(["정면, 평면", "정면, 측면", "평면, 측면", "정면", "입체 사진", "", r.view])].map(x => [x, x || "없음"]))}</td><td>${sel(r, "dim", [["있음", "있음"], ["일부", "일부"], ["없음", "없음"]])}</td><td><input class="sh" data-fk="len" data-fi="${r.id}" inputmode="decimal" aria-label="${esc(d.name)} 실제 길이" value="${esc(r.len)}" placeholder="모름"></td><td>${r.buy ? sel(r, "stp", yn) : '<span class="m">-</span>'}</td></tr>`; }).join("") || '<tr><td colspan="10" class="m" style="padding:20px 8px">자료를 넣으면 부품마다 읽은 내용이 나옵니다</td></tr>'}</tbody></table>`;
}
/* 3 3D 만들기 */
function iMake(u) { const c = k => S.parts.filter(p => p.src === k).length, done = S.parts.filter(p => !p.todo).length, all = S.parts.length; return `<div class="hd">3D 만들기</div><div class="p"><dl><dt>부품</dt><dd>${done} / ${all}개</dd>${u.live ? `<dt>${sheet(u) ? "자료에 보임" : "그림에 보임"}</dt><dd>${c("draw") + c("pic")}개</dd>` : `<dt>도면대로</dt><dd>${c("draw")}개</dd><dt>구매품</dt><dd>${c("buy")}개</dd>`}<dt>추론</dt><dd class="guess">${c("guess")}개</dd><dt>전체 크기</dt><dd>${size3(bounds())}${u.rough || u.live && !WHD.some(k => u[k]) && !sheet(u) ? ", 어림" : ""}</dd><dt>정보 수준</dt><dd>${level(u).name} <button class="lk" data-st="2">자세히</button></dd>${u.tok?.[0] ? `<dt>쓴 토큰</dt><dd>입력 ${N0(u.tok[0])}<br>출력 ${N0(u.tok[1])}<br><span class="m">지금까지 모델 호출 ${u.tok[2]}번</span></dd>` : ""}</dl>${u.live && S.err ? `<p class="bad" style="margin-bottom:8px">${esc(S.err)}</p>` : ""}${u.lost?.length ? `<p class="bad" style="margin-bottom:8px">직접 정했지만 만들지 못한 부품: ${esc(u.lost.join(", "))}</p>` : ""}${(m => m.length ? `<p class="guess" style="margin-bottom:8px">목록에 있지만 3D에 없는 부품: ${esc(m.join(", "))}</p>` : "")((u.miss || []).filter(n => !u.lost?.includes(n)))}${u.added?.length ? `<p style="margin-bottom:8px">목록에 없었지만 더한 부품: ${esc(u.added.join(", "))}</p>` : ""}${u.off?.length ? `<p class="guess" style="margin-bottom:8px">개수가 목록과 다른 부품: ${esc(u.off.map(o => `${o.name} (목록 ${o.want}, 3D ${o.got})`).join(", "))}</p>` : ""}${S.busy || !u.live || !u.ids.length || sheet(u) ? "" : sizeBox(u)}${S.busy ? "" : done < all ? '<button class="btn main" data-do="going">이어서 만들기</button>' : `${u.stale ? '<p class="guess" style="margin-bottom:8px">자료가 바뀌었습니다. 다시 만들면 반영됩니다.</p>' : ""}${sheet(u) ? '<button class="btn main" data-st="4">도면과 비교</button> ' : '<button class="btn main" data-st="5">고치기</button> '}<button class="btn" data-do="build">다시 만들기</button>${u.live && u.files.some(i => F[i]?.pv[0] === "photo") ? '<p style="margin-top:8px"><button class="btn" data-do="look">사진과 비교해 한 번 고치기</button><br><span class="m">모델이 사진과 지금 3D를 비교해 한 번 고칩니다. 출력 약 1만 토큰, 1~2분. 되돌릴 수 있습니다</span></p>' : ""}`}</div>${S.sel ? iPart() : `<div class="hd">만든 순서</div>${S.parts.map(p => `<div class="it ${p.todo ? "off" : ""}"><button data-id="${p.id}"><b>${esc(p.def.name)}</b><small class="${p.src === "guess" ? "guess" : "m"}">${p.todo ? "대기" : p.src === "guess" ? "추론" : "됨"}</small></button></div>`).join("")}`}`; }
/* 4 도면과 비교 */
function iDiff(u) {
  if (u.live && sheet(u)) return `<div class="hd">도면과 비교</div><div class="p"><p>설비 전체를 도면과 재서 비교하는 기능은 아직 준비 중입니다. 지금은 나란히 놓고 눈으로 비교해 주세요.</p>${fl(u).filter(f => f.pv[0] === "sheet").map(preview).join("")}</div>`;
  if (!sheet(u)) return `<div class="hd">도면과 비교</div><div class="p"><p>넣은 자료가 그림뿐이라 치수를 잴 수 없습니다. 그림을 보며 눈으로 비교해 주세요.</p>${u.live ? fl(u).map(preview).join("") : fl(u)[0] ? preview(fl(u)[0]) : ""}<button class="btn main" data-pick>도면 넣기</button></div>`;
  const ds = S.parts.flatMap(p => diffs(p)), op = ds.filter(d => !d.keep), kp = ds.filter(d => d.keep), dr = S.parts.filter(p => p.src === "draw"), tot = dr.reduce((a, p) => a + p.def.dims, 0), miss = Math.round(tot * .1), v = b => ["x", "y", "z"].map(a => Math.round((b.max[a] - b.min[a]) * S.k)).join(" × "), A = v(bounds(null, true)), Z = v(bounds()), c = cad(u), okc = (b, t) => `<td class="${b ? "ok" : "bad"}">${t}</td>`;
  return `<table><thead><tr><th>비교한 것</th><th>도면</th><th>3D</th><th>결과</th></tr></thead><tbody><tr><td>전체 크기</td><td>${A}</td><td>${Z}</td>${okc(A === Z, A === Z ? "맞음" : "다름")}</tr><tr><td>부품 수</td><td>${S.parts.length}</td><td>${S.parts.filter(p => !p.ed.off).length}</td>${okc(!S.parts.some(p => p.ed.off), S.parts.some(p => p.ed.off) ? "다름" : "맞음")}</tr><tr><td>치수</td><td>${tot}개</td><td>${c ? `${tot - miss - op.length}개 맞음` : "-"}</td>${c ? okc(!op.length, `${op.length} 다름, ${miss} 못 잼`) : '<td class="m">DXF, DWG가 있으면 잼</td>'}</tr></tbody></table>
  <div class="hd">도면과 다른 곳<span>${op.length}</span>${op.length ? '<button class="btn main" data-do="fixall">모두 고치기</button>' : ""}</div>${op.map((d, i) => `<div class="df" data-df="${d.id}" data-dv="${d.view}" aria-current="${S.df === d.id}"><b>${esc(d.name)}</b> ${d.what}${d.me ? ' <span class="m">(대화로 바꿈)</span>' : ""}<div class="v">도면 ${d.dr} <span class="m">/</span> <span class="bad">3D ${d.is}</span></div><button class="lk" data-fix="${d.id}">도면대로 고치기</button><button class="lk" data-keep="${d.id}">그대로 두기</button></div>`).join("") || '<div class="p ok">도면과 다른 곳이 없습니다</div>'}${kp.length ? `<div class="hd">그대로 둔 곳<span>${kp.length}</span></div>${kp.map(d => `<div class="fd">${esc(d.name)} ${d.what} <button class="lk" data-keep="${d.id}">다시 비교</button></div>`).join("")}` : ""}<div class="fd m">추론한 부품 ${S.parts.filter(p => p.src === "guess").length}개는 비교할 도면이 없어 뺐습니다</div>`;
}
/* 5 고치기 */
function iPart() {
  const saveButton = '<button class="btn main" data-part="store">보관함에 넣기</button>';
  const k = picked(), p = S.sel && P(S.sel); if (!p) return `<div class="hd">고른 부품</div><div class="p m">3D나 왼쪽 목록에서 부품을 누르면 바로 고칠 수 있습니다. Shift를 누르고 누르면 여러 개를 고릅니다.</div>`;
  if (k.length > 1) return `<div class="hd">고른 부품<span>${k.length}</span></div>${k.map(i => `<div class="fd">${esc(P(i).def.name)}</div>`).join("")}<div class="p m">첫 부품 ${esc(p.def.name)}의 축을 기준으로 함께 움직입니다.${p.def.live ? saveButton : ""}</div>${iMove(p)}`; const inB = B.some(b => b.id === p.id);
  return `<div class="hd">고른 부품</div><div class="p"><b>${esc(p.def.name)}</b><dl><dt>크기</dt><dd>${size3(p.box)}</dd><dt>만든 방법</dt><dd class="${p.src === "guess" ? "guess" : ""}">${SRC[p.src]}</dd>${(r => r && !p.def.live ? `<dt>확신</dt><dd class="${r.conf === "낮음" ? "bad" : ""}">${r.conf}</dd><dt>근거</dt><dd>${esc(sheet(S.u) ? p.def.why : r.why)}</dd>` : `<dt>근거</dt><dd>${esc(p.def.why)}</dd>`)(facts(S.u).find(r => r.id === p.id))}${p.def.no ? `<dt>도면번호</dt><dd>${p.def.no}</dd>` : ""}</dl>${p.def.live ? '<button class="btn" disabled>부품도로 정밀하게 (준비 중)</button> '+saveButton : (p.src === "buy" ? "" : '<button class="btn" data-do="prec">부품도로 정밀하게</button> ') + `<button class="btn" data-do="tolib" ${inB ? "disabled" : ""}>${inB ? "보관함에 있음" : "보관함에 넣기"}</button>`}</div>${iMove(p)}`;
}
/* 숫자로 고치기: 모델을 부르지 않고 코드의 숫자만 바꿔 다시 만든다 */
function iDims(u) {
  if (!u.live || !S.parts.length) return ""; const on = picked().map(i => P(i).def.pid), l = u.dims.filter(d => !on.length || d.parts.some(i => on.includes(i))), ch = Object.keys(S.dv).length;
  if (!u.dims.length) return `<div class="hd">숫자로 고치기</div><div class="p"><p class="m" style="margin-bottom:8px">길이나 개수를 숫자로 바로 고치려면, 모델이 코드의 치수에 이름을 한 번 붙여야 합니다. 모양은 바뀌지 않습니다.</p><button class="btn" data-do="dname" ${S.busy ? "disabled" : ""}>치수에 이름 붙이기 (모델 호출 1~2번)</button></div>`;
  return `<div class="hd">숫자로 고치기<span>${on.length ? `이 부품 ${l.length}` : l.length}</span></div><div class="p dims">${l.map(d => `<label><span>${esc(d.label)}</span><input data-dv="${esc(d.name)}" inputmode="decimal" class="${d.name in S.dv ? "ch" : ""}" value="${S.dv[d.name] ?? d.value}"><small>${esc(d.unit)}</small></label>`).join("") || '<p class="m">이 부품에 이어진 숫자가 없습니다. 말로 고쳐 주세요.</p>'}${ch ? `<p style="margin-top:8px"><button class="btn main" data-do="dset" ${S.busy ? "disabled" : ""}>숫자 ${ch}개 바꾸기</button> <button class="btn" data-do="dback">취소</button> <span class="m">토큰을 쓰지 않습니다</span></p>` : ""}</div>`;
}
/* 설비 지식: 사람이 확인한 한 줄. 관련된 줄만 모델에 간다 */
let KN = []; const know = async more => { KN = (await LIVE.call(more ? "POST" : "GET", "/api/knowledge", more)).rows; };

function referenceButton(u) {
  if(!u.live)return "";
  const label=x=>Array.isArray(x)?"지정 "+x.length:x==="off"?"끄기":"자동";
  const opts=u.references||{};
  return `<button class="btn" id="refSetup" ${S.busy?"disabled":""}>생성 참고 · 지식 ${label(opts.knowledge)} / 부품 ${label(opts.parts)}</button>`;
}
document.addEventListener("click",async e=>{
  if(!e.target.closest("#refSetup"))return;
  const u=S.u;
  try{
    const [notes,assets]=await Promise.all([LIVE.call("GET","/api/knowledge"),LIVE.call("GET","/api/parts")]);
    if(u!==S.u||S.busy)return;
    const groups=[["knowledge","확인된 지식",notes.rows.map(r=>[r.id,r.t]),6],
      ["parts","보관 부품",assets.map(r=>[r.id,[r.dir,r.name,r.size.join(" × ")+" mm"].filter(Boolean).join(" · ")]),3]];
    dlg("생성 참고 설정",`<p class="m">이 설비의 다음 목록 작성과 3D 생성에 적용합니다. 자동은 관련 후보만 찾고, 직접 지정은 선택한 항목만 보냅니다. 부품은 요약만 전달합니다. 고치기 대화는 별도입니다.</p>
      ${groups.map(([key,title,rows,limit])=>{
        const value=u.references?.[key]??"auto", ids=Array.isArray(value)?value:[];
        const missing=ids.filter(id=>!rows.some(r=>r[0]===id));
        return `<section class="sEdit"><label>${title}<select id="opt_${key}">
        ${[["auto","자동"],["manual","직접 지정"],["off","끄기"]].map(([k,t])=>`<option value="${k}" ${(ids.length?"manual":value)===k?"selected":""}>${t}</option>`).join("")}</select></label>
        <div id="list_${key}"><small>최대 ${limit}개</small>
        ${missing.length?'<p class="bad">이전에 선택한 항목 중 사용할 수 없는 항목이 있습니다.</p>':""}
        <input type="search" placeholder="목록 검색" aria-label="${title} 검색">
        <div style="max-height:165px;overflow:auto">${rows.map(([id,t])=>`<label style="display:block"><input style="width:auto" type="checkbox" value="${esc(id)}" ${ids.includes(id)?"checked":""}> ${esc(t)}</label>`).join("")||"선택할 항목이 없습니다."}</div></div></section>`;
      }).join("")}
      <div class="bad" role="alert" id="refError"></div><button class="btn main" id="saveRefs">설정 저장</button>`);
    for(const [k] of groups){
      const opt=$("opt_"+k),list=$("list_"+k),search=list.querySelector("input");
      opt.onchange=()=>list.hidden=opt.value!=="manual";opt.onchange();
      search.oninput=()=>list.querySelectorAll("label").forEach(el=>el.style.display=el.textContent.toLowerCase().includes(search.value.trim().toLowerCase())?"block":"none");
    }
    const btn=$("saveRefs"),err=$("refError");
    btn.onclick=async()=>{
      const references={};
      for(const [k,title,,limit] of groups){
        const v=$("opt_"+k).value;
        references[k]=v==="manual"?Array.from($("list_"+k).querySelectorAll(":checked"),el=>el.value):v;
        if(v==="manual"&&(!references[k].length||references[k].length>limit)){
          err.textContent=title+" 항목을 1~"+limit+"개 선택하세요.";return;
        }
      }
      btn.disabled=true;
      try{
        const result=await LIVE.later(()=>LIVE.call("PATCH",LIVE.unitUrl(u),{references}));
        u.references=result.references;
        if(u===S.u&&btn.isConnected){$("dlg").close();ui();}
      }catch(error){err.textContent=error.message;btn.disabled=false;}
    };
  }catch(error){toast(error.message);}
});
function iKnow(u) {
  if (!u.live) return ""; const on = u.know || [], l = [...KN].sort((a, b) => on.includes(b.t) - on.includes(a.t));
  return `${u.usedParts?.length?`<div class="hd">전달한 부품 요약</div><div class="p">${u.usedParts.map(p=>esc(p.name)).join(", ")}</div>`:""}<div class="hd">설비 지식<span>${KN.length}</span></div><div class="p know">${l.map(r => `<div><span class="${on.includes(r.t) ? "on" : ""}">${esc(r.t)}${on.includes(r.t) ? "<small>방금 모델에 줌</small>" : r.mine ? "" : `<small>${esc(r.src)}</small>`}</span>${r.mine ? `<button class="lk" data-do="kdel" data-t="${esc(r.t)}" aria-label="지우기">지우기</button>` : ""}</div>`).join("") || '<p class="m">다른 설비에도 쓸 것을 한 줄씩 저장합니다. 만들거나 고칠 때 관련된 줄만 모델에 줍니다.</p>'}<p class="m" style="margin-top:6px">대화에 "기억해: 내용"이라고 쓰면 저장됩니다.</p></div>`;
}
const learn = async (t, off) => { try { await know({ text: t, drop: !!off, refs: !off && S.u?.live ? [{id:S.u.id}] : undefined }); toast(off ? "지식을 지웠습니다" : "설비 지식에 저장했습니다"); } catch (e) { toast(e.message); } ui(); };
/* 6 저장 */
function pSave(o) {
  const lay = !!o.slots; return `<div class="bar"><h1>저장</h1><span class="m">바꿀 때마다 자동으로 저장됩니다</span></div><div class="two"><div><h3 style="margin-bottom:6px">보관</h3><dl style="grid-template-columns:60px 220px"><dt>이름</dt><dd>${esc(o.name)}</dd><dt>폴더</dt><dd><select id="mvdir" aria-label="폴더">${[...new Set(["1라인", "2라인", "공용", ...(S.dirs || []), ...shelf.allDirs("units",U.map(x=>x.dir)), o.dir])].map(d => `<option ${d === o.dir ? "selected" : ""}>${esc(d)}</option>`).join("")}</select></dd></dl><button class="btn" data-do="dup">사본 만들기</button></div><div><h3 style="margin-bottom:8px">파일로 내보내기</h3><button class="btn" data-do="png">그림 (PNG)</button> ${lay ? "" : '<button class="btn" data-out="step">STEP</button> '}<button class="btn" data-out="glb">glb</button> ${lay ? '<button class="btn" data-out>배치도 (DXF)</button>' : '<button class="btn" data-do="adv">코드와 토큰 기록</button>'}</div></div><h3 style="margin:4px 0 8px">이전 판</h3><table><thead><tr><th>판</th><th>저장한 때</th><th>바뀐 내용</th><th>관리</th></tr></thead><tbody>${o.vers.map((v, i) => `<tr class="${i ? "" : "on"}"><td>${v.n}</td><td class="nw">${v.d}</td><td>${esc(v.t)}</td><td class="nw">${i ? `<button class="lk" data-back="${i}">이 판으로 되돌리기</button>` : "지금 판"}</td></tr>`).join("") || '<tr><td colspan="4" class="m">아직 없습니다</td></tr>'}</tbody></table>`;
}
/* ---------- 만들기 ---------- */
const N0 = n => (n || 0).toLocaleString(), jobT = s => `${s.text} (${clock(s.seconds)})${s.tok?.[0] ? ` 토큰 입력 ${N0(s.tok[0])}, 출력 ${N0(s.tok[1])}` : ""}`, clock = s => s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`;
const tokT = (a, b) => a ? `<small>입력 ${N0(a)} 출력 ${N0(b)}</small>` : "";
const plog = l => (l || []).map(([t, s, a, b], i) => i < l.length - 1 ? `<li class="f">${esc(t.replace("만드는 중", "만들기").replace("는 중", "기"))}<span>${tokT(a, b)}${clock(s)}</span></li>` : `<li><i class="spin" aria-hidden="true"></i>${esc(t)}<span>${tokT(a, b)}${clock(s)}</span></li>`).join("");
const srcImg = u => { const i = u.files.find(i => F[i]?.live); return i ? `<img alt="넣은 자료" src="/api/files/${i}/view">` : ""; };
function showLog(s) { // 지나온 일과 지금 하는 일
  S.log = s.log; const made = S.parts.length > 0; for (const e of document.querySelectorAll(".plog")) e.innerHTML = plog(e.id ? s.log.slice(-6) : s.log); $("plog").hidden = !made;
}
async function watch() { // 설비 보관함을 보는 동안 만드는 중인 설비를 따라간다
  for (let dirty = false; ; await nap(1500)) {
    if (S.u || S.lay || S.tab !== "units" || document.hidden) continue;
    try {
      const jobs = await LIVE.call("GET", "/api/jobs");
      for (const id in jobs) if (!U.some(u => u.id === id)) { await LIVE.adopt(id); dirty = true; }
      for (const u of U) { if (!u.live) continue; const j = jobs[u.id], was = u.job; if (!j && !was) continue; if (S.u) break;
        if (!j || !was || j.rev !== was.rev) { dirty = true; await renew(u); if (!j) { const s = await LIVE.call("GET", LIVE.unitUrl(u, "/state")); toast(s.error ? `${u.name}: ${s.error}` : `${u.name}: 끝났습니다`); } }
        u.job = j || null; const e = document.querySelector(`[data-job="${u.id}"]`); if (j && e) e.textContent = jobT(j); }
      if (dirty && !S.u && !S.lay && S.tab === "units" && !S.ren && document.activeElement?.id !== "q") { dirty = false; ui(); }
    } catch {}
  }
}
const nap = ms => new Promise(r => setTimeout(r, ms));
const part = k => ["fix", "dims", "name", "look"].includes(k); // 앞의 3D를 두고 일부만 바꾸는 일
async function start(u, kind, more) { // 서버에 일을 맡기고 진행을 따라간다
  if (S.busy) return; S.err = ""; S.busy = true; S.kind = kind; ui(); try { await LIVE.save(u);
    if (!u.references && ["plan","build"].includes(kind)) {
      const saved=await LIVE.later(()=>LIVE.call("PATCH",LIVE.unitUrl(u),{references:{knowledge:"auto",parts:"auto"}}));
      u.references=saved.references;
    }
    await LIVE.call("POST", LIVE.unitUrl(u, "/" + kind), more); } catch (e) { S.busy = false; S.err = e.message; if (part(kind)) say("ai", e.message); return ui(); } if (S.u !== u) return; S.busy = false; return follow(u, kind);
}
async function renew(u) { const s = await LIVE.call("GET", LIVE.unitUrl(u)), st = u.step, had = u.msgs; LIVE.apply(u, s); u.step = st; if (had) u.msgs = had; return s; }
async function follow(u, kind) {
  const run = ++S.run, seen0 = u.rev, first = !u.ids.length; let rev = u.rev, s; S.busy = true; S.kind = kind; S.err = ""; S.mark = false; S.fix = S.fixk = null; S.log = []; $("prog").hidden = false; $("progt").textContent = "시작하는 중"; ui();
  for (;;) {
    try { s = await LIVE.call("GET", LIVE.unitUrl(u, "/state")); } catch (e) { if (S.run !== run) return; $("progt").textContent = e.message; await nap(2500); continue; }
    if (S.run !== run) return; const t = jobT(s); $("progt").textContent = t; if ($("pgt")) $("pgt").textContent = t; if (part(kind) && S.fixk !== s.ids.join()) { S.fixk = s.ids.join(); S.fix = s.ids.map(i => LIVE.ID(u, i)).filter(P); setPins(); paint(); } if (s.busy) showLog(s);
    if (s.rev !== rev) { rev = s.rev; await renew(u); await LIVE.shape(u).catch(e => toast(e.message)); if (S.run !== run) return; GC.clear(); IM.clear(); await reveal(u, run, part(kind) ? s.ids.map(i => LIVE.ID(u, i)) : null); if (S.run !== run) return; }
    if (!s.busy) break; await nap(1200);
  }
  try { await renew(u); } catch (e) { toast(e.message); } if (S.run !== run) return; S.busy = false; u.job = S.fix = null; $("prog").hidden = $("plog").hidden = true; S.err = s.error || ""; if (s.know && !["dims", "name"].includes(kind)) u.know = s.know; if (["plan","build"].includes(kind)) u.usedParts = s.references||[]; const kn = () => { if (s.learn && !KN.some(r => r.t === s.learn)) Object.assign(S.msgs[S.msgs.length - 1], {kn:s.learn, candidate:s.candidate}); };
  if (kind === "plan" && !s.error && !s.note) toast(`부품 ${u.plan?.parts.length || 0}개의 목록을 만들었습니다`); if (s.note) toast(s.note); if (u.question?.ids?.length && kind === "fix" && !s.error) {
    const targets = u.question.ids.map(id => LIVE.ID(u, id)).filter(P);
    if (targets.length) { S.sel = targets[0]; S.more = targets.slice(1); }
  }
  if (s.hold && !s.error) { goStep(2); toast("부품 목록을 만들었습니다. 보고 고친 뒤 [이대로 3D 만들기]를 누르세요"); }
  if (u.rev !== seen0) { S.msgs = u.msgs; if (s.did) { say("ai", s.did); kn(); store(); photo(u); return ui(); } const g = S.parts.filter(p => p.src === "guess").length; say("ai", `부품 ${S.parts.length}개로 만들었습니다.${g ? ` ${g}개는 자료에 없어 추론했습니다.` : ""}${u.miss.length ? ` 목록에 있던 부품 중 ${u.miss.length}개는 3D에 없습니다.` : ""}`); store(); photo(u); } else if (part(kind)) { say("ai", s.did || s.error || s.note || "바뀐 것이 없습니다."); kn(); store(); }
  ui();
}
async function reveal(u, run, only) { // 만든 부품을 하나씩 나타낸다. only가 있으면 그 부품만 바꿔 끼우고 나머지와 보는 방향은 그대로 둔다
  if (only) { const s = S.sel, m = S.more; load(u, u.ids.filter(i => only.includes(i))); S.sel = P(s) ? s : null; S.more = m.filter(P); ui(); for (const p of S.parts) if (p.todo) { await wait(160); if (S.run !== run) return; p.todo = false; paint(); left(); } return ui(); }
  load(u, u.ids); S.view = "iso"; if (S.step !== 3) S.step = 3; ui(); size(); Object.assign(orb, home3()); const n = Math.max(1, Math.ceil(S.parts.length / 40));
  for (let i = 0; i < S.parts.length; i += n) { for (const p of S.parts.slice(i, i + n)) p.todo = false; paint(); left(); await wait(45); if (S.run !== run) return; } ui();
}
function photo(u) { // 목록에 쓰는 작은 그림을 화면과 같은 모양으로 바꾼다
  const s = shot(u.ids, { w: 480, h: 352 }); if (!s) return; fetch(s).then(r => r.blob()).then(b => LIVE.call("PUT", LIVE.unitUrl(u, "/thumb"), b, true)).then(() => { u.shot = (u.shot || 0) + 1; if (!S.u && !S.lay) ui(); }).catch(() => {});
}
async function advLive(u) {
  const NM = { plan: "부품 목록", code: "설비 코드", exec_fix: "실행 오류 고치기", look_fix: "그림을 보고 고치기", part_fix: "말한 부품 고치기", talk: "말 알아듣기", name_dims: "치수에 이름 붙이기" }; try { const r = await LIVE.call("GET", LIVE.unitUrl(u, "/record")), n = v => (v || 0).toLocaleString();
    dlg("코드와 토큰 기록", `<h3>사내 모델이 쓴 설비 코드</h3><textarea readonly spellcheck="false" aria-label="코드" style="height:260px;font:12px/1.5 monospace;margin:6px 0 12px;white-space:pre">${esc(r.code)}</textarea><h3>쓴 토큰</h3><table><thead><tr><th>한 일</th><th class="num">입력</th><th class="num">출력</th></tr></thead>${r.calls.slice(-20).map(c => `<tr><td>${NM[c.stage] || esc(c.stage)}${c.ok ? "" : ' <span class="bad">실패</span>'}</td><td class="num">${n(c.in)}</td><td class="num">${n(c.out)}</td></tr>`).join("")}<tr><td>합계, ${r.calls.length}번</td><td class="num">${n(r.total.in_tokens)}</td><td class="num">${n(r.total.out_tokens)}</td></tr></table>`, true); } catch (e) { toast(e.message); }
}
async function build() {
  if (S.u.live) { if (S.step !== 3) goStep(3); return start(S.u, "build"); }
  const u = S.u, c = sheet(u), again = u.ids.length > 0, ids = again && !sheet(u) || !again ? facts(u).map(r => r.id) : u.ids; if (!ids.length) return; if (/^새 설비/.test(u.name)) u.name = "이송 유닛 " + (U.filter(x => x.name.startsWith("이송 유닛")).length + 1);
  u.st = null; u.srcs = null; u.stale = false; u.nm = Object.fromEntries(facts(u).filter(r => r.nm).map(r => [r.id, r.nm])); u.ids = ids; u.bad = c && ids.includes("table") ? { base: { t: 1.25 }, table: { v: 2 }, supB: { d: [6, 0, 0] } } : null; const len = +u.real || 0; u.rough = !c && !len && !u.fit; u.k = u.fit ? Math.min(u.fit[0] / 640, u.fit[1] / 280) : len ? len / dimsOf(ids)[0] : 1;
  load(u, ids); S.step = u.step = 3; S.view = "iso"; ui(); size(); Object.assign(orb, home3()); await making();
}
async function making() { // 멈춘 곳부터 이어서 만든다
  const run = ++S.run; S.busy = true; $("prog").hidden = false; ui();
  for (let i = 0; i < S.parts.length; i++) { if (S.run !== run) return; const p = S.parts[i]; if (!p.todo) continue; $("progt").textContent = `부품 ${i + 1} / ${S.parts.length} 만드는 중`; p.todo = false; S.tok.push([p.def.name + " 만들기", 3600 + i * 97]); ui(); await wait(210); }
  if (S.run !== run) return; $("progt").textContent = sheet(S.u) ? "도면과 비교하는 중" : "그림을 보며 어색한 곳을 고치는 중"; await wait(900); if (S.run !== run) return; S.tok.push(["그림으로 확인", 5980]); S.busy = false; $("prog").hidden = true; drawLines(); ver(S.u.vers.length ? "다시 만듦" : "처음 만듦");
  const g = S.parts.filter(p => p.src === "guess").length, n = badN(S.u); say("ai", `부품 ${S.parts.length}개로 만들었습니다.${g ? ` ${g}개는 자료에 없어 추론했습니다.` : ""}${n ? ` 도면과 다른 곳이 ${n}곳 있습니다.` : ""}`); ui();
}
function halt() { if (S.u?.live) { $("progt").textContent = "멈추는 중"; LIVE.call("POST", LIVE.unitUrl(S.u, "/stop")).catch(e => toast(e.message)); return; } S.run++; S.busy = false; $("prog").hidden = true; store(); ui(); }
function restore(i) { const o = S.lay || S.u, v = o.vers[i]; if (o.live) return void LIVE.later(() => LIVE.call("POST", LIVE.unitUrl(o, "/restore"), { n: v.n })).then(s => { const st = o.step; LIVE.apply(o, s); o.step = st; if (S.u !== o) return; load(o); ui(); getShape(o); toast(`${v.n}판으로 되돌렸습니다`); }).catch(e => toast(e.message)); if (S.lay) { if (v.st) o.slots = v.st.map(s => ({ ...s })); ver(`${v.n}판으로 되돌림`); } else { if (v.st) { o.st = v.st; o.k = v.k; } else { o.st = null; } o.bad = null; load(o); ver(`${v.n}판으로 되돌림`); } toast(`${v.n}판으로 되돌렸습니다`); ui(); }
const fixOne = id => { const p = P(id); S.undo.push({ e: [[id, p.ed]] }); p.ed = { ...p.ed, s: 1, t: 1, d: [0, 0, 0], v: 1, me: false, keep: false }; mesh(p); };
async function upload(list) {
  const u = S.u, got = []; toast(`파일 ${list.length}개를 읽는 중입니다`); for (const f of list) try { const r = LIVE.file(await LIVE.call("POST", `/api/files?name=${encodeURIComponent(f.name)}`, f, true)); F[r.id] = r; got.push(r.id); } catch (e) { toast(e.message); await nap(list.length > 1 ? 1500 : 0); if (e.lost) return; }
  if (!got.length) return; if (S.u !== u) return ui(); if (u) { u.files.push(...got); u.facts = null; if (u.plan) u.oldPlan = true; if (u.ids.length) u.stale = true; S.pf = got[0]; if (S.step !== 1) goStep(1); LIVE.save(u); toast(`자료 ${got.length}개를 읽었습니다`); return ui(); }
  if(S.tab==="files" && S.folder) for(const i of got){
    const dir=S.folder;
    try{await LIVE.call("PATCH","/api/files/"+i,{dir});F[i].dir=dir;}catch(e){toast(e.message);S.folder="";}
  }
  S.tab = "files"; S.row = got[0]; S.dir = ""; toast(`자료 ${got.length}개를 넣었습니다`); ui();
}
function addFiles(names) { // 놓거나 고른 파일
  if (names.length && typeof names[0] !== "string") { if (S.busy) return toast("만드는 중입니다. 끝난 뒤에 넣어 주세요"); if (S.lay) return toast("실제 배치도를 읽는 기능은 아직 준비 중입니다. 예시 배치도로 볼 수 있습니다"); if (S.u && !S.u.live) return toast("예시 설비입니다. 설비 보관함의 [+ 새 설비]에 넣어 주세요"); return upload(names); }
  const ok = names.filter(n => KIND(n)); if (names.length > ok.length) toast("DWG, DXF, PDF, PNG, JPG, PPTX, STEP만 받습니다"); if (!ok.length) return; const mk = n => { const old = Object.keys(F).find(i => F[i].n === n); if (old) return old; const k = KIND(n), id = "n" + ++un; F[id] = { n, kb: 400 + un * 37, d: now().slice(0, 5), note: "", pv: [S.lay ? "plan" : { "도면": "sheet", PDF: "sheet", STEP: "solid", PPT: "slide" }[k] || "photo", k === "STEP" ? ["rail", "block"] : MODEL.all] }; return id; }, ids = ok.map(mk);
  if (S.lay) return planIn(ids[0]); if (S.u) { const u = S.u; for (const i of ids) if (!u.files.includes(i)) u.files.push(i); u.facts = null; u.stale = u.ids.length > 0; S.pf = ids[0]; u.d = now(); if (S.step > 2 || S.step === 1) { S.step = u.step = 1; } toast(`자료 ${ids.length}개를 읽었습니다`); return ui(); } S.tab = "files"; S.row = ids[0]; S.dir = ""; toast(`자료 ${ids.length}개를 넣었습니다`); ui();
}
const EXS = { A: ["a1", "a2", "a3", "a4", "a5", "a6"], C: ["a8"] };

/* ---------- 레이아웃 ---------- */
const uOf = s => s.unit && U.find(u => u.id === s.unit), slot = () => S.lay.slots.find(s => s.id === S.slot), LG = new Map();
function unitPlayer(u,program){
  const {axes,points}=program;
  const total=points.slice(1).reduce((s,p)=>s+p.seconds,0);
  function sample(t){
    for(let i=1;i<points.length;i++){
      const p=points[i];if(t>p.seconds){t-=p.seconds;continue;}
      let f=t/p.seconds;
      if(program.mode==="smooth")f=f*f*(3-2*f);
      const list=p.samples?.length>1?p.samples:[points[i-1].values,p.values];
      const v=f*(list.length-1),j=Math.min(list.length-2,Math.floor(v));
      return list[j].map((x,k)=>x+(list[j+1][k]-x)*(v-j));
    }
    return points.at(-1).values;
  }
  const scale=u.k||1;
  return {total,apply(moving,t){
    const q=sample(t),mats=[];
    axes.forEach((a,j)=>{
      const dir=V3(...a.dir).normalize(),m=new T.Matrix4();
      if(a.kind==="rot"){
        const pivot=V3(...a.pivot).add(V3(...(u.shift||[0,0,0])));
        m.makeRotationAxis(dir,q[j]*Math.PI/180);
        m.setPosition(pivot.clone().sub(pivot.clone().applyMatrix4(m)));
      }else m.makeTranslation(...dir.multiplyScalar(q[j]/scale).toArray());
      if(a.parent>=0)m.premultiply(mats[a.parent]);mats.push(m);
      const g=moving[j];m.decompose(g.position,g.quaternion,g.scale);
    });
  }};
}
function lineMachines(u,program,nodes){
  const {axes}=program,scale=u.k||1,player=unitPlayer(u,program);
  const groups=[4,8].map(i=>{
    const parent=new T.Group(),moving=axes.map(()=>new T.Group());
    parent.position.set(nodes[i][0]*1000,nodes[i][1]*1000+2200,0);
    parent.scale.setScalar(scale);LR.add(parent);parent.add(...moving);
    for(const id of u.ids){
      const e=edOf(u,id);if(e.off||u.todo?.includes(id))continue;
      const {g}=cached(id,e.v),obj=new T.Group();fixUp(obj,{gb:g.boundingBox},e);
      obj.add(new T.Mesh(g,new T.MeshStandardMaterial({color:e.col??DEF(id).color,roughness:.6})));
      const j=axes.findIndex(a=>a.members.some(pid=>LIVE.ID(u,pid)===id));
      (moving[j]||parent).add(obj);
    }
    return moving;
  });
  return gates=>groups.forEach((moving,i)=>player.apply(moving,gates[i]?player.total-gates[i].wait:0));
}
const factory=factoryLine({T,root:LR,refresh:()=>{dirty=true;},units:U,esc,toast:(...a)=>toast(...a),loadRig:lineMachines,
  rebuild:dim=>{
    if(!S.lay?.factory||S.step!==3)return;
    if(dim)setDim(dim,true);
    ui();if(dim){size();Object.assign(orb,home3());}dirty=true;
  }});
function agingPhotos(groups,shots,title){
  if(!groups)return (async()=>{
    const files=[];
    for(const [i,src] of shots.entries()){
      const blob=await (await fetch(src)).blob();
      const name=encodeURIComponent(title+"_"+(i+1)+".png");
      const f=LIVE.file(await LIVE.call("POST","/api/files?name="+name,blob,true));
      F[f.id]=f;files.push(f.id);
    }
    await newLive({name:title+" 사진 복원",dir:"에이징 시험",files},u=>openUnit(u,1));
  })();
  if(!gl)throw Error("3D 렌더러를 확인하세요.");
  const stage=new T.Scene(),light=new T.DirectionalLight(0xffffff,2.2);
  stage.background=new T.Color(0xeaf0f3);light.position.set(-6,-8,12);
  stage.add(light,new T.HemisphereLight(0xffffff,0x8f979e,1.85));
  const pr=R.getPixelRatio(),w=1440,h=960;
  try{
    stage.add(...groups);
    const b=new T.Box3().setFromObject(stage);
    R.setPixelRatio(1);R.setSize(w,h,false);
    return [[-1.18,1.19],[-2.27,1.31],[.97,.62]].map(([th,ph])=>{
      const f=fitBox(b,1,th,ph,w/h,false,1.12),c=new T.PerspectiveCamera(28,w/h,1,1000000);
      c.position.copy(f.c).addScaledVector(dirV(th,ph),f.r);c.up.copy(upV(ph));c.lookAt(f.c);
      R.render(stage,c);return R.domElement.toDataURL("image/png");
    });
  }finally{
    LR.add(...groups);R.setPixelRatio(pr);size();dirty=true;
  }
}
function agingSubstitute(g,swap,station){
  const {u,offset}=swap;swap.faces=[];
  g.updateWorldMatrix(true,true);
  const b=new T.Box3().setFromObject(g),p=g.worldToLocal(b.getCenter(V3()).setZ(b.min.z));
  g.children.forEach(o=>o.visible=false);
  const a=new T.Group(),inner=new T.Group();
  for(const id of u.ids){
    const e=edOf(u,id);if(e.off||u.todo?.includes(id))continue;
    const data=cached(id,e.v),obj=new T.Group();fixUp(obj,{gb:data.g.boundingBox},e);
    obj.userData.def=DEF(id);
    obj.add(new T.Mesh(data.g,new T.MeshStandardMaterial({color:e.col??DEF(id).color,roughness:.6})));inner.add(obj);
  }
  const bb=new T.Box3().setFromObject(inner);
  if(bb.isEmpty()){g.children.forEach(o=>o.visible=true);return;}
  const centre=bb.getCenter(V3()).setZ(bb.min.z);
  inner.position.copy(centre).negate();
  if(station===4||station===5){
    const target=V3(station===4?3600:7700,-4020,1000);
    for(const obj of inner.children){
      const box=new T.Box3().setFromObject(obj),part=obj.userData.def;
      const top=box.getCenter(V3()).setZ(box.max.z).sub(centre);
      if(top.z<=.01)continue;
      const scale=target.z/top.z;
      const delta=target.clone().sub(p).sub(top.clone().multiplyScalar(scale));
      const placed=top.clone().multiplyScalar((u.k||1)*offset[4]).applyAxisAngle(V3(0,0,1),offset[3]*Math.PI/180).add(p).add(V3(...offset)).sub(target);
      swap.faces.push({id:part.pid,name:part.name,offset:[delta.x,delta.y,-p.z,0,scale/(u.k||1)],error:placed.length()});
    }
  }
  a.add(inner);a.position.copy(p).add(V3(...offset.slice(0,3)));
  a.scale.setScalar((u.k||1)*offset[4]);a.rotation.z=offset[3]*Math.PI/180;g.add(a);
}
const aging=agingCell({T,root:LR,units:U,photos:agingPhotos,substitute:agingSubstitute,esc,
  toast:(...args)=>toast(...args),dirty:()=>{dirty=true;},refresh:fit=>{
    if(!S.lay?.aging)return;
    ui();if(fit){size();Object.assign(orb,home3());}dirty=true;
  }});
const flow=trayFlow(T,LR,()=>{dirty=true;});
function layMesh() { // 바닥에 깔린 배치도, 자리, 놓은 설비
  LR.traverse(o => { if(o.isInstancedMesh)o.dispose(); o.material?.dispose(); if (o.userData.own) o.geometry.dispose(); }); LR.clear(); LG.clear(); const l = S.lay; if (!C.ink) return;
  const own = o => { o.userData.own = 1; return o; }, fl = own(new T.Mesh(new T.PlaneGeometry(l.W + 240, l.D + 240), new T.MeshBasicMaterial({ color: css("--bg") }))); fl.position.z = -2; LR.add(fl); const sh = own(new T.Mesh(new T.PlaneGeometry(l.W + 240, l.D + 240), new T.ShadowMaterial({ opacity: .18 }))); sh.receiveShadow = true; sh.position.z = 1; LR.add(sh);
  const seg = (a, col, o = 1) => { const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(a, 3)); return own(new T.LineSegments(g, new T.LineBasicMaterial({ color: col, transparent: true, opacity: o }))); }; LR.add(seg(planSegs(l).flatMap(s => [s[0], s[1], 3, s[2], s[3], 3]), C.ink, .8));
  if(l.aging)aging.build();
  else if(l.factory&&S.step===3)factory.build();
  else if(l.flow&&S.step===3)flow.build();
  for (const s of l.slots) { const G = new T.Group(), on = S.slot === s.id, u = uOf(s); if (u?.live && u.rev && !u.shape) getShape(u); const w = s.w / 2, d = s.d / 2; G.position.set(s.x, s.y, 0); G.rotation.z = s.r * Math.PI / 2; G.userData.slot = s.id; G.add(seg([-w, -d, 5, w, -d, 5, w, -d, 5, w, d, 5, w, d, 5, -w, d, 5, -w, d, 5, -w, -d, 5], on ? C.acc : C.ink)); const f = own(new T.Mesh(new T.PlaneGeometry(s.w, s.d), new T.MeshBasicMaterial({ color: C.acc, transparent: true, opacity: on ? .2 : .001, depthWrite: false }))); f.position.z = 4; G.add(f);
    const up = new T.Group(); up.name = "up"; up.scale.z = Math.max(.002, S.h); G.add(up); if (u?.ids.length) { const I = new T.Group(); I.scale.setScalar((u.k || 1) * (s.z || 1)); I.position.z = 6; up.add(I); for (const id of u.ids) { const e = edOf(u, id); if (e.off || u.todo?.includes(id)) continue; const { g, e: E } = cached(id, e.v), X = new T.Group(); fixUp(X, { gb: g.boundingBox }, e); const m = new T.Mesh(g, new T.MeshStandardMaterial({ color: e.col ?? DEF(id).color, roughness: .6, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1, transparent: e.op * (DEF(id).op ?? 1) < 1, opacity: e.op * (DEF(id).op ?? 1) })); m.castShadow = m.receiveShadow = true; X.add(m, new T.LineSegments(E, new T.LineBasicMaterial({ color: C.ink, transparent: true, opacity: .3 }))); I.add(X); } }
    else if (S.h > .01) { const g = UNIT.box(s.w, s.d, 420, 0, 0, 5); up.add(own(new T.Mesh(g, new T.MeshBasicMaterial({ color: C.acc, transparent: true, opacity: .1, depthWrite: false }))), own(new T.LineSegments(new T.EdgesGeometry(g), new T.LineBasicMaterial({ color: C.acc, transparent: true, opacity: .6 })))); } LR.add(G); LG.set(s.id, G); } dirty = true;
}
function setDim(d, quiet) { // 2D 배치도를 눕히며 설비를 세운다
  if (S.dim === d && quiet) return; S.dim = d; const to = d === "3d" ? 1 : 0, from = S.h; if (calm || quiet) { S.h = to; if (!quiet) { ui(); Object.assign(orb, home3()); } return; } if (to) S.h = .02; ui(); go(home3()); const t0 = performance.now(); (function f(t) { const k = Math.min(1, Math.max(0, (t - t0) / 520)); S.h = from + (to - from) * k; for (const G of LG.values()) G.getObjectByName("up").scale.z = Math.max(.002, S.h); dirty = true; if (k < 1 && S.dim === d) requestAnimationFrame(f); else if (S.dim === d) { layMesh(); setPins(); } })(t0);
}
function openLay(l, st) { if (S.u) store(); S.run++; S.busy = false; $("prog").hidden = true; S.u = S.from = null; S.parts = []; [...M3.keys()].forEach(drop); S.k = 1; root.scale.setScalar(1); S.lay = l; span(); S.slot = null; S.dim = (st || l.step) === 3 ? "3d" : "2d"; S.h = S.dim === "3d" ? 1 : 0; goStep(st || l.step || 1); }
function planIn(id) { const l = S.lay; l.file = id; l.ask = KIND(F[id].n) === "사진과 그림"; if (!l.slots.length) l.slots = MODEL.plan.slots.map(s => ({ ...s, z: 1 })); if (/^새 레이아웃/.test(l.name)) l.name = "시험실 " + (L.length) + "층"; ver(`배치도에서 자리 ${l.slots.length}개를 찾음`); toast(`자리 ${l.slots.length}개를 찾았습니다`); l.ask ? ui() : goStep(2); }
const pPlan = l => `<div class="bar"><h1>배치도 넣기</h1></div>${dropBox('<b>배치도를 여기에 놓으세요.</b> <span class="m">DWG, DXF, PDF, 그림</span>', l.file ? "" : '<button class="btn" data-ex="plan">예시 배치도 (DWG)</button><button class="btn" data-ex="pimg">예시 배치도 (그림)</button>')}${l.ask ? '<div class="two"><div><h3>실제 거리 하나</h3><p>그림에는 크기가 없습니다. 배치도 전체의 가로 길이를 알면 넣어 주세요.</p></div><div><input id="planw" class="sh" inputmode="decimal" placeholder="예: 4600" aria-label="배치도 가로 mm" style="width:120px"> mm <button class="btn main" data-do="planw">확인</button> <button class="btn" data-do="planskip">모르면 건너뛰기</button></div></div>' : ""}${l.file ? `<table><thead><tr><th>파일 이름</th><th>읽은 결과</th><th>찾은 자리</th><th>실제 크기</th></tr></thead><tbody><tr><td><b>${esc(F[l.file].n)}</b></td><td>${READ(F[l.file])}</td><td>${l.slots.length}개</td><td>${l.rough ? "모름, 어림으로 놓음" : `${l.W} × ${l.D} mm`}</td></tr></tbody></table><div style="max-width:720px">${planSvg(l)}</div><button class="btn main" data-st="2">자리 정하기</button>` : '<p class="m">배치도가 없으면 자리를 직접 그릴 수도 있습니다. <button class="lk" data-do="blank">빈 바닥에서 시작</button></p>'}`;
const same = () => S.lay.slots.filter(s => !s.unit && U.some(u => u.name === s.name && u.ids.length));
const uRows = (l, at, nm) => [...U].filter(x => x.ids.length).sort((a, b) => (b.name === nm) - (a.name === nm)).map(x => { const c = l.slots.filter(s => s.unit === x.id).length; return `<tr data-${at}="${x.id}" data-row="1" class="${S.hold === x.id ? "on" : ""}">${img(uImg(x))}<td><b>${esc(x.name)}</b>${x.name === nm ? ' <span class="ok">이름 같음</span>' : ""}<br><span class="m">${dimsOf(x.ids).map(v => Math.round(v * (x.k || 1))).join(" × ")} mm${c ? `, ${c}곳에 놓음` : ""}</span></td></tr>`; }).join("");
function iLay(l) {
  const s = S.slot && slot(), u = s && uOf(s), n = S.step, g = (k, t, v) => `<dt>${t}</dt><dd><input class="sh" data-ls="${k}" inputmode="decimal" aria-label="${t}" value="${v}" style="width:90px;height:24px"> mm</dd>`;
  if (!s) { const m = same(); return `<div class="hd">${n === 2 ? "자리 정하기" : "설비 놓기"}</div><div class="p">${S.hold ? `<b>${esc(U.find(x => x.id === S.hold).name)}</b>${has(U.find(x => x.id === S.hold).name) ? "을" : "를"} 놓을 자리를 누르세요. <button class="lk" data-do="unhold">취소</button>` : S.tool === "add" ? "배치도에서 새 자리의 가운데를 누르세요." : n === 2 ? "자리를 누르면 이름, 위치, 크기를 고칩니다. 끌면 옮겨집니다." : `놓은 설비 ${l.slots.filter(s => s.unit).length} / ${l.slots.length}. 자리를 눌러 설비를 고르세요. 빈 자리는 그대로 두어도 됩니다.`}</div>${m.length && n === 3 ? `<div class="fd">이름이 같은 설비가 있습니다: ${esc(m.map(s => s.name).join(", "))}<br><button class="btn" data-do="putall" style="margin-top:6px">${m.length}개 한꺼번에 놓기</button></div>` : ""}<div class="p">${n === 2 ? '<button class="btn main" data-st="3">설비 놓기</button> <button class="btn" data-do="adds">자리 더하기</button>' : '<button class="btn" data-st="2">자리 고치기</button>'}</div>${n === 3 ? `<div class="hd">설비 보관함<span>${U.filter(x => x.ids.length).length}</span></div><table><tbody>${uRows(l, "hold")}</tbody></table>` : ""}`; }
  if (S.pick) return `<div class="hd">${esc(s.name)}에 놓을 설비<button class="lk" data-do="unpick">취소</button></div><table><tbody>${uRows(l, "put", s.name)}</tbody></table>`;
  return `<div class="hd">고른 자리<button class="lk" data-do="noslot">닫기</button></div><div class="p"><input data-ls="name" aria-label="자리 이름" value="${esc(s.name)}" style="font-weight:600">${n === 3 ? (u ? `<table style="margin:10px 0"><tbody><tr>${img(uImg(u))}<td><b>${esc(u.name)}</b><br><span class="m">${u.ids.length ? dimsOf(u.ids).join(" × ") + " mm" : "아직 만들지 않음"}</span></td></tr></tbody></table><button class="btn main" data-do="openu">설비 열기</button> <button class="btn" data-do="pick">바꾸기</button> <button class="btn" data-do="clear">비우기</button><dl style="margin-top:12px"><dt>배치 배율</dt><dd><input type="range" data-ls="z" min=".5" max="2" step=".05" value="${s.z}" aria-label="배치 배율" style="width:150px"> ${Math.round(s.z * 100)}%</dd></dl><p class="m">배치할 때만 쓰는 크기입니다. 설비의 치수는 그대로입니다.</p>` : `<p style="margin:10px 0 8px">빈 자리입니다.</p><textarea data-ls="desc" aria-label="설명" placeholder="설명 (예: 카메라가 위에서 내려다보는 설비)">${esc(s.desc)}</textarea><p style="margin-top:8px"><button class="btn main" data-do="pick">보관함에서 고르기</button> <button class="btn" data-do="here">새로 만들기</button></p>`) : ""}<dl style="margin-top:12px">${g("x", "가로 위치", s.x + l.W / 2)}${g("y", "세로 위치", s.y + l.D / 2)}${g("w", "폭", s.w)}${g("d", "깊이", s.d)}</dl><button class="btn" data-do="turn">90도 돌리기</button> <button class="lk del" data-do="dels">자리 지우기</button></div>`;
}
/* 이름표 */
function setPins() {
  let h = ""; if (S.step === 7 || $("stage").hidden || !$("empty").hidden) return $("pins").innerHTML = "";
  if(S.lay?.aging)h=aging.pins();
  else if(S.lay?.factory)h=factory.pins();
  else if (S.lay) h = S.lay.slots.filter(s => S.dim === "2d" || !uOf(s) || s.id === S.slot || s.z !== 1).map(s => `<button class="pin ${s.id === S.slot ? "on" : ""}" data-slot="${s.id}" data-z="${S.dim === "2d" ? 0 : uOf(s) ? 330 : 430}">${esc(s.name)}${s.z !== 1 ? ` ${Math.round(s.z * 100)}%` : ""}${!uOf(s) && S.step === 3 ? " (빈 자리)" : ""}</button>`).join("");
  else if (cmp()) h = [...new Set(S.parts.flatMap(p => diffs(p)).filter(d => !d.keep).map(d => d.id))].map(i => `<button class="pin bad" data-id="${i}">${esc(P(i).def.name)}</button>`).join("");
  else if (S.busy && S.fix) h = S.fix.filter(P).map(i => `<span class="pin on"><i class="spin"></i>${esc(P(i).def.name)} 고치는 중</span>`.replace("<span ", `<span data-id="${i}" `)).join("");
  else if (S.sel && !S.busy) h = picked().map(i => `<span class="pin on" data-id="${i}">${esc(P(i).def.name)}</span>`).join(""); if (S.u && !S.lay && !cmp()) h += S.g3.map((m, i) => `<span class="pin g3" data-at="${m.z || m.a}">${i + 1}</span>`).join(""); $("pins").innerHTML = h; pins();
}
function pins() {
  const w = $("stage").clientWidth, H = $("stage").clientHeight, used = []; for (const e of $("pins").children) { let v, two = false; if(e.dataset.floor)v=V3(...e.dataset.floor.split(",").map(Number)).multiplyScalar(LK); else if (e.dataset.at) v = toS(e.dataset.at.split(",").map(Number)).multiplyScalar(S.k); else if (e.dataset.slot) { const s = S.lay.slots.find(x => x.id === e.dataset.slot); if (!s) continue; two = S.dim === "2d"; v = V3(s.x, two ? rectOf(s)[3] : s.y, +e.dataset.z).multiplyScalar(LK); } else { const b = P(e.dataset.id)?.box; if (!b) continue; v = V3((b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2, b.max.z).multiplyScalar(S.k); }
    v.project(live()); const half = (e.offsetWidth || 80) / 2, x = Math.round(Math.min(w - half - 6, Math.max(half + 6, (v.x + 1) / 2 * w))); let y = Math.round(Math.max(46, Math.min(H - 60, (1 - v.y) / 2 * H - (two ? 25 : 34)))); while (used.some(([a, b, c]) => Math.abs(a - x) < c + half + 4 && Math.abs(b - y) < 24)) y -= 26; used.push([x, y, half]); e.style.transform = `translate(calc(${x}px - 50%),${y}px)`; }
}

/* ---------- 대화 ---------- */
const say = (who, t, un1) => { S.msgs.forEach(m => m.un = false); S.msgs.push({ who, t, un: un1 }); };
const log = () => { $("log").innerHTML = S.msgs.map(m => `<div class="${m.who}"><p>${esc(m.t)}</p>${(Array.isArray(m.photos) ? m.photos : []).filter(id => /^f-[a-f0-9]{8}$/.test(id) && F[id]).map(id => `<img alt="첨부 사진" src="/api/files/${id}/view">`).join("")}${m.un ? '<button class="lk" data-do="undo" style="padding:0">되돌리기</button>' : ""}${m.kn ? `<button class="lk" data-do="learn" data-candidate="${esc(m.candidate||"")}" data-t="${esc(m.kn)}" style="padding:0">검토 대기 · 확인 후 사용하기 · ${esc(m.kn)}</button>` : ""}</div>`).join("") || `<div class="m">${S.u?.live ? "그림과 3D를 보며 편하게 말하세요. 부품을 누르거나 그림의 자리를 눌러 짚을 수 있습니다." : "크기를 묻거나, 부품을 고르고 고칠 내용을 쓰세요."}</div>`; $("log").scrollTop = 1e6; };
const COL = { 빨간: 0xc93a30, 빨강: 0xc93a30, 파란: 0x2f66c4, 파랑: 0x2f66c4, 노란: 0xe8b92e, 노랑: 0xe8b92e, 초록: 0x3f9562, 녹색: 0x3f9562, 검은: 0x24272a, 검정: 0x24272a, 흰: 0xf4f5f5, 하얀: 0xf4f5f5, 회색: 0x9aa0a6, 주황: 0xe07b2c };
const whoIs = t => { let b = null, n = 0; for (const p of S.parts) for (const w of p.def.words) if (t.includes(w) && w.length > n) { b = p; n = w.length; } return b; };
const size3 = b => ["x", "y", "z"].map(a => Math.round((b.max[a] - b.min[a]) * S.k)).join(" × ") + " mm";
function answer(t, ps) { // 묻는 말: 3D 형상에서 잰 값으로 답한다
  const all = S.parts.filter(p => !p.ed.off), g = all.filter(p => p.src === "guess"); if (/무게|중량|가격/.test(t)) return "자료에 없어 답할 수 없습니다."; if (/추론/.test(t)) return g.length ? `추론한 부품은 ${g.length}개입니다. ${g.map(p => p.def.name).join(", ")}입니다.` : "추론한 부품이 없습니다."; if (/몇\s*개|부품\s*수/.test(t)) return `부품은 ${all.length}개입니다.`; if (/어디서|근거|왜/.test(t) && ps[0]) return ps[0].def.why + "입니다.";
  if (ps.length) return ps.map(p => `${J(p.def.name, "은", "는")} 가로 × 세로 × 높이가 ${size3(p.box)}입니다.${p.src === "guess" ? " 추론한 치수입니다." : ""}`).join("\n"); return `전체 가로 × 세로 × 높이는 ${size3(bounds())}입니다.` + (S.u.rough || S.u.live && !WHD.some(k => S.u[k]) && !sheet(S.u) ? " 실제 길이를 몰라 어림한 값입니다." : g.length ? " 추론한 부품의 치수가 섞여 있습니다." : "");
}
function talk(t) { // 이해한 내용을 바로 적용하고 한 줄로 답한다
  const kn = S.u.live && t.match(/^기억\S*\s*[:：]\s*(.+)/s); if (kn) { say("ai", "설비 지식에 저장합니다. 토큰을 쓰지 않습니다."); return void learn(kn[1]); }
  if (S.u.live) { if (/^(되돌|취소)\S*(\s\S+)?$/.test(t)) return S.undo.length || S.u.vers.length < 2 ? undo() : backLive(); if (S.pts.length || S.g3.length || !(t.length < 22 && (/^전체 ?크기가? ?얼마|크기가 얼마|^부품이? 몇/.test(t) || picked().length && (/색으로|투명하게|숨겨|^빼 ?줘/.test(t) || /\d\s*(mm|밀리)\S*\s*(위로|아래로|오른쪽으로|왼쪽으로|앞으로|뒤로)|(위로|아래로|오른쪽으로|왼쪽으로|앞으로|뒤로)\s*\d+\s*(mm|밀리)/.test(t))))) return fixLive(t); }
  if (/되돌|취소/.test(t)) return undo(); const w = !(S.u.live && S.sel) && whoIs(t), whole = /전체|통째|설비를/.test(t), ps = whole ? [] : w ? [w] : picked().map(P), ai = x => say("ai", x), did = r => { say("ai", r, true); ver(r.split("\n")[0].replace(/(했|웠|였|꿨|겼|뺐|췄)습니다.*$/, (m, a) => a + "음")); };
  if (/얼마|몇|\?|알려|뭐야|무엇|어디서|왜/.test(t)) return ai(answer(t, ps)); if (/도면대로|도면에 맞|맞춰/.test(t) && ps.length) { ps.forEach(p => fixOne(p.id)); return did(`${J(ps[0].def.name, "을", "를")} 도면대로 바꿨습니다.`); }
  const mm = +(t.match(/(\d+(?:\.\d+)?)\s*(?:mm|밀리|미리)/i) || [])[1], pct = +(t.match(/(\d+)\s*(?:%|퍼센트)/) || [])[1], x = +(t.match(/(\d+(?:\.\d+)?)\s*배/) || [])[1], up = /크게|키워|키우|늘려|확대/.test(t) || x > 1, dn = /작게|줄여|축소/.test(t) || x < 1, f = x || (up ? 1 + (pct || 20) / 100 : 1 - Math.min(90, pct || 20) / 100);
  if (whole && (up || dn || mm)) { const b = bounds(), W = (b.max.x - b.min.x) * S.k; S.undo.push({ e: [], k: S.k, r: S.u.rough }); S.k *= mm ? mm / W : f; if (mm) S.u.rough = false; root.scale.setScalar(S.k); Object.assign(orb, home3()); return did(`전체 크기를 바꿨습니다. ${size3(bounds())}입니다.`); }
  if (!ps.length) return ai("어느 부품인지 3D나 왼쪽 목록에서 눌러 주세요."); const one = ps.length === 1, n = one ? J(ps[0].def.name, "을", "를") : `부품 ${ps.length}개를`, c = Object.keys(COL).find(k => t.includes(k)), dir = [[/위로|올려|높/, 2, 1, "위로"], [/아래|내려|낮/, 2, -1, "아래로"], [/오른/, 0, 1, "오른쪽으로"], [/왼/, 0, -1, "왼쪽으로"], [/앞으로/, 1, -1, "앞으로"], [/뒤로/, 1, 1, "뒤로"]].find(d => d[0].test(t)), N = ps.map(p => ({ ...p.ed, d: [...p.ed.d] })), Q = pct || 20; let r = "", sz = false;
  if (/두께|두껍|얇/.test(t)) { const p = ps.find(q => thin(q) >= 0); if (!p) return ai("판 모양 부품만 두께를 바꿀 수 있습니다."); const T_ = q => { const a = "xyz"[thin(q)]; return (q.gb.max[a] - q.gb.min[a]) * S.k; }, less = /얇|줄/.test(t), was = T_(p) * p.ed.t; N.forEach((e, i) => { const q = ps[i]; if (thin(q) < 0) return; const o = T_(q) * e.t, to = mm ? (/로/.test(t) ? mm : o + (less ? -mm : mm)) : o * (less ? 1 - Q / 100 : 1 + Q / 100); e.t = Math.max(.5, to) / T_(q); }); r = `${one ? ps[0].def.name + " " : ""}두께를 ${r1(was)} mm에서 ${r1(T_(p) * N[ps.indexOf(p)].t)} mm로 바꿨습니다.`; sz = true; }
  else if (up || dn) { N.forEach(e => e.s *= f); r = `${n} ${x ? `${x}배로` : `${Q}%`} ${up ? "키웠" : "줄였"}습니다.`; sz = true; } else if (/불투명/.test(t)) { N.forEach(e => e.op = 1); r = `${n} 불투명하게 바꿨습니다.`; } else if (/투명/.test(t)) { N.forEach(e => e.op = .4); r = `${n} 반투명하게 바꿨습니다.`; } else if (c) { N.forEach(e => e.col = COL[c]); r = `${one ? ps[0].def.name : `부품 ${ps.length}개`} 색을 바꿨습니다.`; }
  else if (/빼|지워|없애|삭제|숨/.test(t)) { N.forEach(e => e.off = true); r = `${n} 뺐습니다.`; } else if (dir) { N.forEach(e => e.d[dir[1]] += dir[2] * (mm || 20) / S.k); r = `${n} ${dir[3]} ${mm || 20} mm 옮겼습니다.`; sz = true; } else if (S.u.live) return fixLive(t); else return ai("예시는 크기, 두께, 위치, 색, 투명, 빼기만 알아듣습니다.");
  S.undo.push({ e: ps.map(p => [p.id, p.ed]) }); ps.forEach((p, i) => { p.ed = N[i]; if (sz && p.src === "draw") p.ed.me = true; setEd(p); }); if (N[0].off) S.sel = null; if (sz && !S.u.live && ps.some(p => p.src === "draw")) r += "\n도면 치수와 달라졌습니다. 도면과 비교에 표시됩니다."; did(r); S.tok.push([(one ? ps[0].def.name : `부품 ${ps.length}개`) + " 고치기", 1840]);
}
function fixLive(t, photos) { // 모델과 말한다. 고치라는 말이면 그 부품이 든 함수만 다시 쓴다
  const u = S.u, pts = S.pts.map(p => [p.f, p.x, p.y]); const marks = g3Text(); S.pts = []; S.g3 = []; S.g0 = null; store(); start(u, "fix", { text: t, photos, ids: picked().map(i => P(i).def.pid), pts, marks });
}
function backLive() { restore(1); say("ai", "앞의 판으로 되돌렸습니다."); LIVE.save(S.u); }
/* 넣은 그림을 3D 옆에 놓는다. 누른 자리는 번호로 표시해 말과 함께 보낸다 */
const refs = u => u?.live ? u.files.filter(i => F[i]?.live) : [];
function ref(on) {
  const l = refs(S.u); on = on && l.length > 0; const open = on && S.ref !== false; $("ref").hidden = !open; $("mid").classList.toggle("ref", open); if (!open) return;
  if (!l.includes(S.rf)) S.rf = l[0]; const k = l.join() + "/" + S.rf; if ($("ref").dataset.k !== k) { $("ref").dataset.k = k; $("ref").innerHTML = `<div class="hd">${l.length > 1 ? `<select id="rf" aria-label="그림 고르기">${l.map(i => `<option value="${i}" ${i === S.rf ? "selected" : ""}>${esc(F[i].n)}</option>`).join("")}</select>` : "넣은 그림"}<button class="lk" data-do="ref">접기</button></div><div class="pic"><div><img alt="${esc(F[S.rf].n)}" src="/api/files/${S.rf}/view" draggable="false"><b></b></div></div><p class="m">그림을 누르면 번호가 붙습니다. "1번처럼 고쳐줘"라고 말할 수 있습니다.</p>`; }
  $("ref").querySelector("b").innerHTML = S.pts.map((p, i) => p.f === S.rf ? `<i style="left:${p.x * 100}%;top:${p.y * 100}%">${i + 1}</i>` : "").join("");
}
$("ref").addEventListener("click", e => { if (e.target.tagName !== "IMG" || S.busy) return; const r = e.target.getBoundingClientRect(); if (S.pts.length < 9) S.pts.push({ f: S.rf, x: +((e.clientX - r.left) / r.width).toFixed(3), y: +((e.clientY - r.top) / r.height).toFixed(3) }); if (S.step !== 5) goStep(5); else ui(); $("text").focus({ preventScroll: true }); });
$("ref").addEventListener("change", e => { if (e.target.id === "rf") { S.rf = e.target.value; ui(); } });
function undo() { const u = S.undo.pop(); if (!u) return say("ai", "되돌릴 것이 없습니다."); for (const [i, e] of u.e) { const p = P(i); p.ed = e; mesh(p); } if (u.k) { S.k = u.k; S.u.rough = u.r; root.scale.setScalar(S.k); Object.assign(orb, home3()); } say("ai", "되돌렸습니다."); ver("되돌림"); ui(); }
function chatTools() {
  const u = S.u, q = u?.question;
  $("photoAdd").hidden = !u?.live;
  $("photoAdd").disabled = S.busy;
  const panel = $("chatTools");
  panel.replaceChildren();
  if (!u?.live) return;
  const button = (label, fn) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn"; b.textContent = label;
    b.disabled = S.busy; b.onclick = fn; panel.append(b); return b;
  };
  button("부품 참고", () => partStore.choose(u));
  if (q && !S.busy) {
    const title = document.createElement("div");
    title.textContent = q.reply;
    if (S.msgs.at(-1)?.t !== q.reply) panel.append(title);
    for (const a of q.choices) button(a, () => { $("text").value = a; $("text").focus(); });
    const help = document.createElement("div");
    help.className = "m";
    help.textContent = "설명이나 예시로 답해 주세요. 필요하면 사진도 첨부할 수 있어요.";
    panel.append(help);
    button("질문 닫기", async () => {
      try {
        await LIVE.call("DELETE", LIVE.unitUrl(u, "/question"));
        u.question = null; delete u.draftPhotos;
        if (S.u === u) ui();
      } catch (e) { toast(e.message); }
    });
  }
  for (const id of u.draftPhotos ?? q?.photos ?? []) {
    const b = button("×", () => {
      u.draftPhotos = (u.draftPhotos ?? q.photos).filter(f => f !== id);
      chatTools();
    });
    const im = document.createElement("img"); im.src = "/api/files/" + id + "/view";
    im.alt = "참고 사진 빼기"; b.prepend(im);
  }
}
async function attachPhotos(list) {
  const u = S.u;
  if (!u?.live || S.busy || u.uploading) return;
  u.draftPhotos ??= [...(u.question?.photos || [])];
  if (list.length + u.draftPhotos.length > 3) return toast("대화 사진은 3장까지 넣을 수 있습니다");
  u.uploading = true;
  try {
    for (const f of list) {
      if (!/\.(png|jpe?g)$/i.test(f.name)) { toast("PNG, JPG 사진을 넣어 주세요"); continue; }
      const row = LIVE.file(await LIVE.call("POST", "/api/files?name=" + encodeURIComponent(f.name), f, true));
      F[row.id] = row; u.draftPhotos.push(row.id);
    }
  } catch (e) { toast(e.message); }
  finally { u.uploading = false; if (S.u === u) chatTools(); }
}
$("photoAdd").onclick = () => $("chatPick").click();
$("chatPick").onchange = e => { attachPhotos([...e.target.files]); e.target.value = ""; };
$("chat").addEventListener("paste", e => {
  if (e.clipboardData.files.length && S.u?.live) { e.preventDefault(); attachPhotos([...e.clipboardData.files]); }
});
$("chat").addEventListener("drop", e => {
  if (S.u?.live && e.dataTransfer.files.length) {
    e.preventDefault(); e.stopPropagation(); attachPhotos([...e.dataTransfer.files]);
  }
});
async function send() {
  const u = S.u;
  if (!u || S.busy || u.uploading) return;
  const photos = u.draftPhotos ?? u.question?.photos ?? [];
  const t = $("text").value.trim() || (photos.length ? "첨부한 사진을 참고해 주세요" : "");
  if (!t) return;
  $("text").value = ""; say("me", t);
  if (photos.length || u.question || u.draftPhotos) {
    S.msgs[S.msgs.length - 1].photos = photos;
    delete u.draftPhotos;
    fixLive(t, photos);
  } else talk(t);
  if (!S.busy) store();
  ui(); $("text").focus({ preventScroll: true });
}


/* ---------- 누르고 끌기 ---------- */
const ray = new T.Raycaster(), aimR = e => { place(); const r = $("cv").getBoundingClientRect(); ray.setFromCamera(new T.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), live()); }, floor = new T.Plane(V3(0, 0, 1), 0), aim = e => { aimR(e); const q = ray.ray.intersectPlane(floor, V3()); return q ? [q.x / LK, q.y / LK] : null; };
const hit = e => { aimR(e); return ray.intersectObjects(S.parts.filter(seen).map(p => M3.get(p.id)?.face).filter(Boolean), false).find(h => !S.cut.ax || cmp() || plane.distanceToPoint(h.point) >= 0)?.object.userData.id; };
function layHit(e) { const at = aim(e); let o = ray.intersectObjects([...LG.values()], true).find(x => x.object.isMesh)?.object; while (o && !o.userData.slot) o = o.parent; return { id: o?.userData.slot, at }; }
function layTap({ id, at }) { if(S.lay?.aging)return; if(S.lay?.factory&&S.step===3)return factory.tap(at); const l = S.lay; if (S.tool === "add" && at) { const s = { id: "s" + ++un + "n", name: `자리 ${l.slots.length + 1}`, x: Math.round(at[0] / 20) * 20, y: Math.round(at[1] / 20) * 20, w: 700, d: 400, r: 0, unit: null, z: 1, desc: "" }; l.slots.push(s); S.tool = ""; S.slot = s.id; ver(`${s.name}을 더함`); return ui(); } S.pick = false; S.slot = id || null; if (S.hold && id) return drop2(id); ui(); }
function drop2(id) { const s = S.lay.slots.find(x => x.id === id); s.unit = S.hold; S.hold = null; S.slot = id; ver(`${s.name}에 설비를 놓음`); ui(); }
function tap(id, add) { if (S.busy) return; if (add && id && S.sel) { if (id === S.sel) { const r = S.more; S.sel = r[0] || null; S.more = r.slice(1); } else { const i = S.more.indexOf(id); i < 0 ? S.more.push(id) : S.more.splice(i, 1); } return ui(); } S.sel = id || null; if (cmp()) S.df = id && diffs(P(id)).length ? id : S.df; ui(); }
{ const pt = new Map(), cv = $("cv"); let mv = 0, grab = null; const pan = (dx, dy) => { const c = live(), s = (c === oc ? .5 : 2 * Math.tan(cam.fov * Math.PI / 360)) * orb.r / $("stage").clientHeight; orb.c.addScaledVector(V3().setFromMatrixColumn(c.matrixWorld, 0), -dx * s).addScaledVector(V3().setFromMatrixColumn(c.matrixWorld, 1), dy * s); }, zoom = k => { orb.r = Math.min(11.4 * SZ, Math.max(.11 * SZ, orb.r * k)); };
  cv.addEventListener("pointerdown", e => { tw++; if (S.lay && e.button === 0 && !pt.size && !S.tool) { const h = layHit(e), s = S.lay.slots.find(x => x.id === h.id); if (s && (S.dim === "2d" || S.slot === s.id)) { const x = s.x, y = s.y; grab = ev => { const b = aim(ev); if (!b) return; s.x = Math.round((x + b[0] - h.at[0]) / 20) * 20; s.y = Math.round((y + b[1] - h.at[1]) / 20) * 20; LG.get(s.id).position.set(s.x, s.y, 0); S.slot = s.id; pins(); dirty = true; }; } } try { cv.setPointerCapture(e.pointerId); } catch {} pt.set(e.pointerId, [e.clientX, e.clientY]); if (pt.size === 1) mv = 0; });
  cv.addEventListener("pointermove", e => { const o = pt.get(e.pointerId); if (!o) return; const dx = e.clientX - o[0], dy = e.clientY - o[1]; mv += Math.abs(dx) + Math.abs(dy);
    if (grab && pt.size === 1) { if (mv > 4) grab(e); } else if (pt.size === 2) { const gap = () => { const [a, b] = [...pt.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) || 1; }, a = gap(); pt.set(e.pointerId, [e.clientX, e.clientY]); zoom(a / gap()); pan(dx / 2, dy / 2); }
    else if (e.buttons & 6 || e.shiftKey || (S.lay && S.dim === "2d")) pan(dx, dy); else if (mv > 4) { orb.th -= dx * .007; orb.ph = Math.min(3, Math.max(.001, orb.ph - dy * .007)); if (S.view) { S.view = ""; vbar(); } }
    pt.set(e.pointerId, [e.clientX, e.clientY]); dirty = true; });
  const up = e => { const g = grab; grab = null; if (g && mv > 5) { ver(`${slot()?.name || "자리"} 위치를 옮김`); ui(); } if (pt.delete(e.pointerId) && mv < 6 && e.type === "pointerup" && !pt.size) S.lay ? layTap(layHit(e)) : (motion.pointMode() || S.t3) && !S.busy ? point3(e) : tap(hit(e), e.shiftKey || e.ctrlKey); };
  cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up); cv.addEventListener("contextmenu", e => e.preventDefault()); cv.addEventListener("wheel", e => { e.preventDefault(); tw++; zoom(Math.exp(e.deltaY * .0011)); dirty = true; }, { passive: false }); }

/* ---------- 단추 연결 ---------- */
let DL = null; window.claude?.use?.("downloads").then(d => { DL = d; }).catch(() => {});
function zoom(id, v = "") { // 표의 작은 그림을 크게
  { const o = S.tab === "units" && U.find(x => x.id === id); if (o?.live && !o.shape) return void LIVE.shape(o).then(() => { GC.clear(); IM.clear(); if (o.shape) zoom(id, v); }).catch(e => toast(e.message)); }
  const o = pool().find(x => (S.tab === "parts" ? key(x) : x.id) === id), part = S.tab === "parts", lay = !!o.slots, ids = part ? [o.id] : o.ids, st = part || lay ? null : stMap(o);
  const n = lay ? `${o.slots.length}자리` : `${dimsOf(ids).join(" × ")} mm${part ? "" : `, 부품 ${ids.length}개`}`, src = lay ? "" : shot(ids, { ...(st && { st }), v, w: 1080, h: 700 });
  dlg(o.name, `${lay ? planSvg(o) : `<div class="zb">${[["", "입체"], ["front", "정면"], ["top", "평면"], ["side", "측면"]].map(([k, t]) => `<button class="btn${k === v ? " main" : ""}" data-zoom="${id}" data-zv="${k}" aria-pressed="${k === v}">${t}</button>`).join("")}</div><img class="big" alt="${esc(o.name)}" src="${src}">`}<div class="zf"><span class="m">${n}</span>${part ? "" : `<button class="btn main" data-zopen="${id}">열기</button>`}</div>`, true);
}
const dlg = (t, h, wide) => { $("dlg").classList.toggle("wide", !!wide); $("dlgt").textContent = t; $("dlgb").innerHTML = h; if (!$("dlg").open) $("dlg").showModal(); }; let askF = null; const ask = (t, b, f) => { askF = f; dlg(b, `<p style="margin-bottom:12px">${esc(t)}</p><button class="btn main" data-do="yes">${b}</button>`); };
async function png() { $("page").hidden = true; $("stage").hidden = false; size(); Object.assign(orb, home3()); dirty = true; draw(); const c = $("cv"), src = c.toDataURL("image/png"), b = await new Promise(r => c.toBlob(r, "image/png")); ui(); if (DL) try { await DL.save({ filename: `${(S.lay || S.u).name}.png`, data: b }); return toast("저장했습니다"); } catch { return; } dlg("그림 저장", `<img alt="지금 보이는 3D" style="width:100%" src="${src}"><p style="margin-top:10px"><a class="btn main" style="display:inline-block;line-height:26px;text-decoration:none" download="${esc((S.lay || S.u).name)}.png" href="${src}">파일로 저장</a></p>`); }
const nameOf = (n, l) => { let i = 2, m = n + " 사본"; while (l.some(x => x.name === m)) m = `${n} 사본 ${i++}`; return m; };
async function newLive(o, go) { // 진짜 설비를 하나 만들고 연다
  try { const s = await LIVE.call("POST", "/api/units", { name: "새 설비", dir: S.dir && S.tab === "units" ? S.dir : "1라인", files: [], ...o }), u = LIVE.apply({}, s); U.unshift(u); go(u); } catch (e) { toast(e.message); }
}
const newUnit = o => { const u = { id: "n" + ++un, name: "새 설비", dir: S.dir && S.tab === "units" ? S.dir : "1라인", ids: [], files: [], step: 1, d: now(), vers: [], ...o }; U.unshift(u); return u; }, newLay = o => { const l = { id: "m" + ++un, name: "새 레이아웃", dir: "1라인", W: MODEL.plan.W, D: MODEL.plan.D, file: null, step: 1, d: now(), slots: [], vers: [], ...o }; L.unshift(l); return l; };
const pool = id => S.tab === "units" ? U : S.tab === "layouts" ? L : B;
function copy(id) { const l = pool(), i = l.findIndex(x => (S.tab === "parts" ? key(x) : x.id) === id), o = l[i]; if (o.live) { LIVE.later(() => LIVE.call("POST", LIVE.unitUrl(o, "/copy"), { name: nameOf(o.name, l) })).then(s => { const c = LIVE.apply({}, s); U.splice(U.indexOf(o) + 1, 0, c); toast(`${c.name}을 만들었습니다`); if (S.u === o) openUnit(c, 6); else ui(); }).catch(e => toast(e.message)); return null; } const c = JSON.parse(JSON.stringify({ ...o, msgs: undefined })); c.name = nameOf(o.name, l); if (S.tab === "parts") c.c = ++un; else c.id = "c" + ++un; c.d = S.tab === "parts" ? now().slice(0, 5) : now(); l.splice(i + 1, 0, c); toast(`${c.name}을 만들었습니다`); return c; }
function del(id) { if (S.tab === "files") { const f = F[id], use = useOf(id), rm = async () => { if (f.live) try { await LIVE.later(() => LIVE.call("DELETE", `/api/files/${id}`)); } catch (e) { return toast(e.message); } else LIVE.hide(id); delete F[id]; for (const u of U) if (u.files.includes(id)) { u.facts = null; if (u.live) { u.oldPlan = !!u.plan; u.stale = u.ids.length > 0; } } for (const u of U) u.files = u.files.filter(i => i !== id); for (const l of L) if (l.file === id) l.file = null; $("dlg").open && $("dlg").close(); toast(`${f.n}을 지웠습니다`); ui(); }; return use.length ? ask(`${use.join(", ")}에서 쓰는 자료입니다. 지우면 그곳에서도 빠집니다.`, "지우기", rm) : rm(); }
  const l = pool(), i = l.findIndex(x => (S.tab === "parts" ? key(x) : x.id) === id), o = l[i], inL = S.tab === "units" ? L.filter(y => y.slots.some(s => s.unit === id)) : [], rm = async () => { if (o.live) try { await LIVE.later(() => LIVE.call("DELETE", LIVE.unitUrl(o))); } catch (e) { return toast(e.message); } else if (S.tab !== "parts") LIVE.hide(id); l.splice(l.indexOf(o), 1); $("dlg").open && $("dlg").close(); toast(`${o.name}을 지웠습니다`, async () => { if (o.live) try { await LIVE.call("POST", `/api/trash/${id}/restore`); } catch (e) { return toast(e.message); } else LIVE.hide(id, false); l.splice(i, 0, o); ui(); }); ui(); }; inL.length ? ask(`${inL.map(y => y.name).join(", ")}에 놓인 설비입니다. 지우면 그 자리가 비어 보입니다.`, "지우기", rm) : rm(); }
const CODE = p => { const b = p.gb, d = ["x", "y", "z"].map(a => r1(b.max[a] - b.min[a])); return `import cadquery as cq\n\n# ${p.def.name}, 단위 mm\nW, D, H = ${d.join(", ")}\n\nbody = cq.Workplane("XY").box(W, D, H, centered=(True, True, False))\nbody = body.edges("|Z").fillet(2)\nresult = body`; };
const DO = {
  look: () => start(S.u, "look"),
  nosize: () => setSize(S.u, { real: 0, realY: 0, realZ: 0 }),
  read: () => start(S.u, "plan"), new: () => { if (S.tab === "units") newLive({}, u => openUnit(u, 1)); else if (S.tab === "layouts") openLay(newLay()); else $("pick").click(); }, newdir: () => dlg("새 폴더", '<input id="dirn" placeholder="폴더 이름" aria-label="폴더 이름" style="margin-bottom:10px"><button class="btn main" data-do="mkdir">만들기</button>'), mkdir: () => { const n = $("dirn").value.trim(); if (n) { (S.dirs ||= []).push(n); S.dir = n; } $("dlg").close(); ui(); }, yes: () => askF?.(), back: () => { const { l, s } = S.from; if (!$("prog").hidden && !S.u.live) halt(); store(); openLay(l, 3); S.slot = s; ui(); },
  fit: () => go(home3()), halt, build, learn: async b => {
    if(!b.candidate)return learn(b.t);
    try {
      await know({op:"confirm",id:b.candidate,text:b.t});
      S.msgs.forEach(m=>{if(m.candidate===b.candidate)delete m.kn;});
      ui();toast("지식을 확인했습니다. 다음 검색부터 사용합니다.");
    } catch(e){toast(e.message);}
  }, kdel: b => learn(b.t, true), dback: () => { S.dv = {}; ui(); }, dset: () => { const v = S.dv, u = S.u, D = Object.fromEntries(u.dims.map(d => [d.name, d])); S.dv = {}; say("me", Object.entries(v).map(([k, n]) => `${D[k].label} ${D[k].value} → ${n}`).join(", ")); start(u, "dims", { values: v }); }, dname: () => start(S.u, "name"), rul: () => { S.rul = S.rul === false; ui(); }, g3clear: () => { S.g3 = []; ui(); }, axauto: () => { delete S.u.mo[S.sel]; ver(`${P(S.sel).def.name}의 축을 자동으로`); ui(); }, ref: () => { S.ref = S.ref === false; ui(); }, going: making, mark: () => { S.mark = !S.mark; ui(); }, undo, fixall: () => { const e = []; for (const d of allD(S.u)) if (!d.keep && !e.some(x => x[0] === d.id)) { e.push([d.id, P(d.id).ed]); fixOne(d.id); S.undo.pop(); } S.undo.push({ e }); S.df = null; say("ai", `도면과 다른 부품 ${e.length}개를 도면대로 고쳤습니다.`, true); ver(`도면과 다른 부품 ${e.length}개를 고침`); ui(); },
  prec: () => { const p = P(S.sel); dlg(`${p.def.name}, 부품도로 정밀하게`, `<p style="margin-bottom:8px">${p.def.no ? `${p.def.no} 부품도의 치수로 이 부품만 다시 만듭니다.` : "이 부품의 부품도를 넣으면 치수대로 다시 만들어 바꿔 끼웁니다."}</p>${preview({ n: (p.def.no || p.def.name) + "_부품도.dxf", pv: ["sheet", [p.id]] })}<button class="btn main" data-do="precgo">${p.def.no && p.src === "draw" ? "다시 만들기" : "예시 부품도로 만들기"}</button>`); }, precgo: () => { const p = P(S.sel); fixOne(p.id); p.src = "draw"; $("dlg").close(); drawLines(); say("ai", `${J(p.def.name, "을", "를")} 부품도 치수로 다시 만들었습니다.`); ver(`${J(p.def.name, "을", "를")} 부품도로 정밀하게 만듦`); ui(); }, tolib: () => { const p = P(S.sel); B.unshift({ id: p.id, u: S.u.id, d: now().slice(0, 5), name: p.def.name }); toast("부품 보관함에 넣었습니다"); ui(); },
  putpart: () => dlg("어느 설비에 넣을까요", `<table><tbody>${U.filter(u => u.ids.length && !u.live).map(u => `<tr data-putu="${u.id}" data-row="1">${img(uImg(u))}<td><b>${esc(u.name)}</b></td></tr>`).join("")}</tbody></table>`), fileto: () => { if (F[S.row].live) return newLive({ files: [S.row] }, u => openUnit(u, 1)); const u = newUnit({ files: [S.row] }); openUnit(u, 1); }, planto: () => { const id = S.row; openLay(newLay()); planIn(id); },
  dup: () => { const o = S.lay || S.u, t = S.lay ? "layouts" : "units"; store(); S.tab = t; const c = copy(o.id); if (!c) return; t === "units" ? openUnit(c, 6) : openLay(c, 4); }, png, adv: () => { if (S.u?.live) return advLive(S.u); const p = P(S.sel) || S.parts[0], tot = S.tok.reduce((a, t) => a + t[1], 0); dlg("코드와 토큰 기록", `<h3>${esc(p.def.name)} 코드</h3><textarea spellcheck="false" aria-label="코드" style="height:170px;font:12px/1.5 monospace;margin:6px 0 12px">${esc(CODE(p))}</textarea><h3>이번에 쓴 토큰</h3><table>${S.tok.slice(-6).map(t => `<tr><td>${esc(t[0])}</td><td class="num">${t[1].toLocaleString()}</td></tr>`).join("")}<tr><td>합계</td><td class="num">${tot.toLocaleString()}</td></tr></table>`); },
  blank: () => { const l = S.lay; l.step = 2; S.tool = "add"; l.blank = true; l.slots = l.slots.length ? l.slots : []; S.step = 2; ui(); $("empty").hidden = true; size(); Object.assign(orb, home3()); vbar(); }, planw: () => { const v = +$("planw").value.replace(/,/g, ""), l = S.lay; if (!(v > 0)) return toast("숫자로 넣어 주세요"); const k = v / l.W; l.W = Math.round(v); l.D = Math.round(l.D * k); for (const s of l.slots) for (const a of ["x", "y", "w", "d"]) s[a] = Math.round(s[a] * k); l.ask = false; goStep(2); }, planskip: () => { S.lay.ask = false; S.lay.rough = true; goStep(2); },
  adds: () => { if (S.step !== 2) goStep(2); S.slot = null; S.tool = "add"; ui(); }, unhold: () => { S.hold = null; ui(); }, noslot: () => { S.slot = null; ui(); }, pick: () => { S.pick = true; ui(); }, unpick: () => { S.pick = false; ui(); }, clear: () => { const s = slot(); s.unit = null; ver(`${s.name}을 비움`); ui(); }, turn: () => { const s = slot(); s.r = (s.r + 1) % 4; ver(`${s.name}을 90도 돌림`); ui(); }, dels: () => { const l = S.lay, i = l.slots.findIndex(s => s.id === S.slot), o = l.slots[i]; l.slots.splice(i, 1); S.slot = null; ver(`${o.name}을 지움`); toast(`${o.name}을 지웠습니다`, () => { l.slots.splice(i, 0, o); ui(); }); ui(); },
  putall: () => { const m = same(); for (const s of m) s.unit = U.find(u => u.name === s.name && u.ids.length).id; ver(`설비 ${m.length}개를 한꺼번에 놓음`); if (S.dim === "2d") return setDim("3d"); ui(); }, openu: () => { const s = slot(), l = S.lay; openUnit(uOf(s), null, { l, s: s.id }); }, here: () => { if (!S.lay.ex) { const s = slot(), l = S.lay; return newLive({ name: s.name, dir: l.dir, real: s.w }, u => { s.unit = u.id; if (s.desc) u.msgs.push({ who: "me", t: s.desc }); openUnit(u, 1, { l, s: s.id }); }); } const s = slot(), l = S.lay, u = newUnit({ name: s.name, dir: l.dir, fit: [s.w, s.d] }), ex = U.find(x => x.name === s.name && x !== u && x.files.length && !x.ids.length); if (ex) { u.files = [...ex.files]; u.plan = ex.plan; } s.unit = u.id; if (s.desc) (u.msgs = []).push({ who: "me", t: s.desc }); openUnit(u, 1, { l, s: s.id }); }
};
document.addEventListener("click", e => {
  const b = e.target.closest("button"), r = e.target.closest("[data-row],[data-df]"), d = (b || r)?.dataset; if (!d) return; if (S.ren && !e.target.closest("#ren") && b) commit();
  if (!b) { if (e.target.closest("input,select,textarea")) return; if (d.putu) { const u = U.find(x => x.id === d.putu), id = S.row.split("/")[0]; $("dlg").close(); const had = u.ids.includes(id); openUnit(u, 5); if (!had) { S.parts.push({ id, def: DEF(id), src: DEF(id).src, ed: ed0() }); mesh(P(id)); u.ids = S.parts.map(p => p.id); u.facts = null; ver(`${DEF(id).name}을 보관함에서 넣음`); } S.sel = id; toast(had ? "이미 이 설비에 있는 부품입니다" : "설비에 넣었습니다"); return ui(); } if (d.put) { const s = slot(); s.unit = d.put; S.pick = false; ver(`${s.name}에 설비를 놓음`); return ui(); } if (d.hold) { S.hold = S.hold === d.hold ? null : d.hold; return ui(); } if (d.pf) { S.pf = d.pf; return ui(); } if (d.df) { S.df = d.df; S.sel = null; S.view = d.dv; ui(); return go(home3()); } if (S.ren) commit(); S.row = d.row; return ui(); }
  if (d.zoom) return zoom(d.zoom, d.zv || ""); if (d.zopen) { $("dlg").close(); const o = pool().find(x => x.id === d.zopen); return S.tab === "units" ? openUnit(o) : openLay(o); }
  if (d.mopen) { S.mh = []; S.mi = null; S.mt = mkN(d.mopen) ? "sel" : "b"; return markUi(d.mopen); } if (d.mt) { S.mt = d.mt; S.mi = null; return markUi(S.mf); } if ("mu" in d) { F[S.mf].mk = JSON.parse(S.mh.pop()); S.mi = null; return markUi(S.mf); } if (d.mkd) { mkSave(); const k = mkOf(S.mf); if (d.mkd === "b") k.b = null; else k.s.splice(+d.mkd, 1); S.mi = null; return markUi(S.mf); } if ("mend" in d || b.id === "dlgx" && S.mf) return mkEnd(); if ("t3" in d) { S.t3 = d.t3; S.g0 = null; if (S.t3) toast(HINT3[S.t3]); return ui(); } if (d.g3x) { S.g3.splice(+d.g3x, 1); return ui(); } if ("axon" in d) { S.axon = S.axon === false; dirty = true; return ui(); } if ("ans" in d) return fillAsk(d.ans, d.av);
  if (d.movefolder) shelf.move(S.tab,d.movefolder); else if (d.tab) openTab(d.tab); else if ("dir" in d) { S.dir = d.dir; ui(); } else if (d.sort) { S.sort = S.sort?.[0] === d.sort ? [d.sort, -S.sort[1]] : [d.sort, 1]; ui(); } else if (d.open) { const o = pool().find(x => x.id === d.open); S.tab === "units" ? openUnit(o) : openLay(o); } else if (d.ren) { S.ren = d.ren; ui(); } else if (d.copy) { copy(d.copy); ui(); } else if (d.del) del(d.del);
  else if (d.st) { if (S.busy) return toast("만드는 중입니다. 멈춘 뒤에 옮길 수 있습니다"); goStep(+d.st); } else if (d.do) DO[d.do]?.(d); else if ("pick" in d) { const k = $("pick"); k.click(); } else if (d.ex) { if (d.ex === "plan") planIn("k1"); else if (d.ex === "pimg") { F.k3 ||= { n: "시험실_배치도.png", kb: 1420, d: now().slice(0, 5), note: "", pv: ["plan", []] }; planIn("k3"); } else { S.u.files.push(...EXS[d.ex]); S.u.facts = null; S.pf = EXS[d.ex][0]; ui(); } } else if (d.pf) { if (S.step !== 1) goStep(1); S.pf = d.pf; ui(); } else if (d.fdel) { const u = S.u; if (S.busy) return toast("만드는 중입니다. 끝난 뒤에 빼 주세요"); u.files = u.files.filter(i => i !== d.fdel); u.facts = null; u.stale = u.ids.length > 0; if (u.live) { u.oldPlan = !!u.plan; LIVE.save(u); } if (S.pf === d.fdel) S.pf = u.files[0]; ui(); }
  else if (d.id) { if (!$("page").hidden) goStep(5); tap(d.id, e.shiftKey || e.ctrlKey); } else if (d.eye) { const p = P(d.eye); p.ed = { ...p.ed, off: !p.ed.off }; store(); ui(); } else if (d.un) tap(d.un, true); else if (d.unp) { S.pts.splice(+d.unp, 1); ui(); } else if (d.slot) { if (S.step === 1 || S.step === 4) goStep(3); S.slot = S.slot === d.slot && b.classList.contains("pin") ? null : d.slot; S.pick = false; S.tool = ""; if (S.hold && S.slot) return drop2(S.slot); ui(); } else if (d.v) { S.view = d.v; vbar(); go(home3()); } else if (d.mix) { S.mix = d.mix; vbar(); paint(); } else if ("c" in d) { S.cut.ax = d.c; S.cut.at = .5; setCut(); paint(); vbar(); } else if (d.dim) setDim(d.dim);
  else if (d.fix) { const n = P(d.fix).def.name; fixOne(d.fix); S.df = null; say("ai", `${J(n, "을", "를")} 도면대로 고쳤습니다.`, true); ver(`${J(n, "을", "를")} 도면대로 고침`); ui(); } else if (d.keep) { const p = P(d.keep); p.ed = { ...p.ed, keep: !p.ed.keep }; store(); ui(); } else if (d.back) restore(+d.back); else if ("out" in d) { if (S.u?.live) location.href = LIVE.unitUrl(S.u, `/export?kind=${d.out}`); else toast("예시에서는 파일이 나오지 않습니다"); } else if (b.id === "dlgx") $("dlg").close();
});
function commit() { const v = $("ren")?.value.trim(), id = S.ren; S.ren = null; const o = S.tab === "files" ? F[id] : pool().find(x => (S.tab === "parts" ? key(x) : x.id) === id); if (v && o) o[S.tab === "files" ? "n" : "name"] = S.tab === "files" && !KIND(v) ? v + "." + EXT(o.n) : v; if (v && o?.live) S.tab === "files" ? LIVE.saveFile(o.id, { n: v }) : LIVE.save(o); ui(); }
$("dlg").addEventListener("cancel", () => { if (S.mf) setTimeout(mkEnd); });
document.addEventListener("keydown", e => { const i = e.target.dataset?.anst; if (i && e.key === "Enter" && e.target.value.trim()) fillAsk(i, e.target.value.trim()); });
document.addEventListener("submit", e => { e.preventDefault(); send(); });
document.addEventListener("change", e => { const t = e.target, d = t.dataset; if (t.id === "pick") { const n = [...t.files]; t.value = ""; if (n.length) addFiles(n); } else if (t.id === "nm") { const o = S.lay || S.u; o.name = t.value.trim() || o.name; if (o.live) LIVE.save(o); ui(); } else if (t.id === "ren") commit(); else if (t.id === "mvdir") { (S.lay || S.u).dir = t.value; if (S.u?.live) LIVE.save(S.u); toast(`${t.value} 폴더로 옮겼습니다`); } else if (d.mkt) { mkSave(); mkOf(S.mf).s[+d.mkt].t = t.value.trim(); } else if (d.mko) { mkSave(); mkOf(S.mf).s[+d.mko].o = t.value; markUi(S.mf); } else if (d.dv) { const v = parseFloat(t.value), c = S.u.dims.find(x => x.name === d.dv); if (isFinite(v) && v !== c.value) S.dv[d.dv] = v; else delete S.dv[d.dv]; ui(); } else if (d.g3) { const v = parseFloat(t.value); if (isFinite(v)) S.g3[+d.g3][d.f][+d.k] = v; ui(); } else if (d.mat) { const p = P(S.sel), o = teaching.display(p), a = [...axAt(p, o)], v = parseFloat(t.value); if (isFinite(v)) { a[+d.mat] = v; const c = !o.dir && cylOf(p, o); setMo(S.sel, { ...o, at: a, ...(c ? { dir: c.d } : {}) }, "축을 옮김"); } ui(); } else if (d.mo) { const u = S.u, o = { ...moOf(S.sel), [d.mo]: t.value, me: true }; if (d.mo === "ax" || d.mo === "k") { delete o.role; delete o.dir; delete o.at; } (u.mo ||= {})[S.sel] = o; ver(`${P(S.sel).def.name}의 움직임을 고침`); ui(); } else if (d.note) { F[d.note].note = t.value; const u = S.u; if (F[d.note].live) LIVE.saveFile(d.note, { note: t.value }).then(() => { if (u?.live) { if (u.plan) u.oldPlan = true; if (u.ids.length) u.stale = true; if (S.u === u) steps(); } }); } else if (d.sz) { const v = +t.value.replace(/,/g, "") || 0; setSize(S.u, { [d.sz]: v > 0 ? v : 0 }); } else if (d.fk) { const r = facts(S.u).find(r => r.id === d.fi); r[d.fk] = ["dw", "stp", "see"].includes(d.fk) ? t.value === "true" : t.value.trim(); if (d.fk === "dw" && r.dw) r.dim = "있음"; if (r.p && d.fk === "mode") { setMode(r.p, r.mode); S.u.facts = null; keepPlan(S.u); } else if (r.p) { const { see, dw, view, dim, len } = r; Object.assign(r.p, { seen: see, dw, view, dim, len, me: true }); S.u.facts = null; keepPlan(S.u); } S.u.stale = S.u.ids.length > 0; ui(); } else if (d.ls) { const s = slot(), k = d.ls, v = +t.value.replace?.(/,/g, ""); if (k === "name") s.name = t.value.trim() || s.name; else if (k === "desc") s.desc = t.value; else if (k === "z") s.z = v; else if (v || v === 0) s[k] = k === "x" ? v - S.lay.W / 2 : k === "y" ? v - S.lay.D / 2 : Math.max(50, v); ver(`${s.name}을 고침`); ui(); } });
document.addEventListener("input", e => { const t = e.target; if (t.id === "q") { S.q = t.value; if (e.isComposing) return; const p = t.selectionStart; ui(); $("q").focus(); $("q").setSelectionRange?.(p, p); } if (t.id === "cutr") { S.cut.at = +t.value; setCut(); } if (t.dataset.ls === "z") { slot().z = +t.value; layMesh(); } });
document.addEventListener("compositionend", e => { if (e.target.id === "q") { S.q = e.target.value; ui(); $("q").focus(); } });
document.addEventListener("keydown", e => { if (e.target.id === "ren" && e.key === "Enter") { e.preventDefault(); commit(); } if (e.key !== "Escape" || $("dlg").open) return; if (S.ren) { S.ren = null; ui(); } else if (S.sel || S.slot || S.tool) { S.sel = S.slot = null; S.tool = ""; S.pick = false; ui(); } });
{ const f = e => [...(e.dataTransfer?.types || [])].includes("Files"), z = () => !$("lib").hidden ? $("lib") : !$("page").hidden ? $("page") : null; document.addEventListener("dragover", e => { if (f(e)) { e.preventDefault(); z()?.classList.add("over"); } }); document.addEventListener("dragleave", e => { if (!e.relatedTarget) z()?.classList.remove("over"); }); document.addEventListener("drop", e => { if (!f(e)) return; e.preventDefault(); z()?.classList.remove("over"); const n = [...e.dataTransfer.files]; if (n.length) addFiles(n); }); }

const keep = () => { try { history.replaceState(null, "", "#" + (S.u || S.lay ? `${(S.lay || S.u).id}/${S.step}` : S.tab)); } catch {} };
newLay({id:"aging-cell",name:"화성 · 에이징 랙과 OCV 검사",factory:true,aging:true,flow:true,W:26000,D:12500,step:3,blank:true});
newLay({id:"factory-line",name:"파우치 셀 · 검사 및 AGV 이송",factory:true,flow:true,W:60000,D:35000,step:3,blank:true});
newLay({id:"tray-flow",name:"파우치 셀 · 순환 물류 시험",flow:true,W:16800,D:9200,step:3,blank:true});
const shelf = createShelf({$,esc,S,U,B,F,DEF,key,ui,toast,ask,dlg,openUnit,onRows: rows=>{KN=rows;}});
const assembly=createAssembly({$,T,U,esc,toast,DEF,edOf,cached,fixUp,unitPlayer});
const partStore=createParts({$,S,esc,U,dlg,ask,toast,ui,picked,P,shelf,openUnit});
if(location.hash!=="#knowledge")shelf.sync().then(()=>{if(S.tab!=="knowledge" || S.u)ui();}).catch(e=>toast(e.message));
LIVE.onFail(m => toast(`저장하지 못했습니다. ${m}`)); init3d(); if (gl) sun.shadow.camera.far = 2600; const [h0, h1] = location.hash.slice(1).split("/"); pal(); { const u = U.find(x => x.id === h0), l = L.find(x => x.id === h0); if (u) openUnit(u, +h1 || 0); else if (l) openLay(l, +h1 || 0); else openTab(["units", "parts", "files", "knowledge", "assemblies", "layouts"].includes(h0) ? h0 : "units"); }
if (!gl) $("stage").insertAdjacentHTML("beforeend", '<p style="position:absolute;inset:auto 16px 60px;text-align:center">이 브라우저에서는 3D를 켤 수 없습니다.</p>');
new ResizeObserver(() => { size(); draw(); }).observe($("stage")); const re = () => { IM.clear(); pal(); ui(); }; new MutationObserver(re).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] }); matchMedia("(prefers-color-scheme:dark)").addEventListener?.("change", re);
if(S.lay?.aging){
  const params=new URLSearchParams(location.search);
  if(params.has("ocv"))aging.preview(params.get("ocv"),params.get("surface"));
}
(function loop() { requestAnimationFrame(loop); if(S.lay?.flow&&S.step===3)(S.lay.aging?aging:S.lay.factory?factory:flow).tick(performance.now());draw(); })();
watch();
window.__t = { teaching, S, U, L, F, B, orb, P, M3, size, paint, draw, home3, tap, layTap, setDim, goStep, openUnit, openLay, openTab, badN, level, addFiles, bounds, toast, follow };
};
LIVE.load().then(() => null, e => e.message).then(err => { startApp(); if (err) window.__t.toast(err); });
