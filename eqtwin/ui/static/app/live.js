// 서버의 보관함과 화면을 잇는다. 진짜 설비와 자료에는 live: true가 있고, 없는 것은 example.js의 예시다.
const LIVE = (() => {
  "use strict";
  const T = THREE;
  async function call(method, url, body, raw) {
    let r;
    try { r = await fetch(url, { method, cache: "no-store", ...(body === undefined ? {} : raw ? { body } : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }) }); }
    catch { const e = Error("프로그램에 연결할 수 없습니다. eqtwin 창이 켜져 있는지 확인해 주세요"); e.lost = true; throw e; }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(j.error || (typeof j.detail === "string" ? j.detail : `처리하지 못했습니다 (${r.status})`));
    return j;
  }
  const unitUrl = (u, tail = "") => `/api/units/${u.id}${tail}`;

  /* ---------- 받은 것을 화면의 모양으로 ---------- */
  const file = f => ({ live: true, id: f.id, dir: f.dir || "", n: f.n, kb: f.kb, d: f.d, note: f.note || "", mk: f.mk || undefined, pv: [f.kind, []], read: f.read, w: f.w, h: f.h });
  const ID = (u, pid) => `${u.id}:${String(pid).replace(/[^\w-]/g, "_")}`;
  const words = n => [n, ...n.split(/[\s,()·/]+/).filter(w => w.length > 1)];
  const motion = m => { if (!m || typeof m !== "object") return null; const k = /회전/.test(m.type) ? "rot" : /직선/.test(m.type) ? "lin" : "", ax = (String(m.axis || "").match(/[XYZ]/i) || ["X"])[0].toLowerCase(); return k ? { k, ax, driver: m.driver || "", by: m.by || "" } : null; };
  function define(d) { const i = MODEL.parts.findIndex(p => p.id === d.id); i < 0 ? MODEL.parts.push(d) : MODEL.parts[i] = d; return d; }
  function boxes(d) { // 3D 파일을 받기 전에는 부품의 바깥 크기만 상자로 보인다
    const g = UNIT.merge((d.boxes?.length ? d.boxes : [[[-5, -5, 0], [5, 5, 10]]]).map(([a, b]) => new T.BoxGeometry(...[0, 1, 2].map(k => Math.max(.1, b[k] - a[k]))).translate(...[0, 1, 2].map(k => (a[k] + b[k]) / 2)))); return g;
  }
  const base = d => ({ live: true, dims: 0, view: "", len: 0, qty: "", no: "", op: 1, color: 0x9aa0a6, ...d, geo: () => d.g || (d.g = boxes(d)) });
  const mine = (o, id) => o && Object.fromEntries(Object.entries(o).map(([k, v]) => [id + ":" + k.slice(k.indexOf(":") + 1), v])); // 사본은 원본의 이름표를 달고 온다
  function apply(u, s) { // 서버의 한 건을 화면의 설비에 옮긴다
    const old = u.rev; Object.assign(u, { live: true, id: s.id, references: s.references, name: s.name, dir: s.dir, files: s.files, step: s.step || 1, d: s.d, vers: s.vers, st: mine(s.st, s.id), k: s.k || 1, mo: mine(s.mo, s.id) || {}, msgs: s.msgs || [], question: s.question, real: s.real || 0, realY: s.real_y || 0, realZ: s.real_z || 0, want: s.want || [0, 0, 0], rev: s.rev, plan: s.plan, oldPlan: s.old_plan, stale: s.stale, busy: s.busy, tok: s.tok, dims: s.dims || [], miss: s.miss || [], lost: s.lost || [], added: s.added || [], off: s.off || [], facts: null, bad: null, todo: null, srcs: null, nm: null });
    const drawn = s.files.some(i => MODEL.files[i]?.pv[0] === "sheet"), plan = s.plan?.parts || [], mv = {};
    for (const p of plan) { mv[p.id] = motion(p.motion); if (!s.parts) define(base({ id: ID(u, p.id), pid: p.id, name: String(p.name || p.id), src: p.seen ? (drawn ? "draw" : "pic") : "guess", why: String(p.why || ""), words: words(String(p.name || p.id)), mv: mv[p.id] })); }
    if (s.parts) {
      const [a, b] = s.bbox, o = [-(a[0] + b[0]) / 2, -(a[1] + b[1]) / 2, -a[2]]; u.shift = o; u.size = [0, 1, 2].map(k => Math.round(b[k] - a[k])); u.fresh = u.rev !== old || !u.shape;
      u.ids = s.parts.map(p => { const id = ID(u, p.id), was = MODEL.parts.find(x => x.id === id), d = base({ id, pid: p.id, name: String(p.name), no: p.no ? String(p.no) : "", src: p.basis === "추론" ? "guess" : drawn ? "draw" : "pic", why: String(p.why || ""), color: parseInt(p.color.slice(1), 16), op: p.op, nodes: p.nodes, words: words(String(p.name)), mv: mv[p.id] || null, cyl: (p.cyl || []).map(c => ({ ...c, p: c.p.map((n, k) => n + o[k]) })), boxes: p.boxes.map(q => q.map(v => v.map((n, k) => n + o[k]))) }); if (!u.fresh && was?.g) { d.g = was.g; d.geo = () => d.g; } return define(d).id; });
      if (u.fresh) u.shape = false;
    } else { u.ids = []; u.size = null; u.shape = false; }
    u.key = JSON.stringify(sent(u)); return u;
  }

  /* ---------- 3D 파일(glb) 읽기: eqtwin/make/build.py가 쓴 모양만 읽는다 ---------- */
  const loading = new Map();
  function shape(u) { // 받을 것이 있으면 받고, 새로 받았으면 true
    if (!u.live || !u.rev || u.shape) return Promise.resolve(false); const k = u.id + "/" + u.rev;
    if (!loading.has(k)) loading.set(k, read(u, u.rev).then(() => true).finally(() => loading.delete(k))); return loading.get(k);
  }
  async function read(u, rev) {
    const r = await fetch(unitUrl(u, `/glb?rev=${rev}`)); if (!r.ok) throw Error("3D 파일을 받지 못했습니다");
    const b = await r.arrayBuffer(); if (u.rev !== rev) return; const v = new DataView(b), n = v.getUint32(12, true), g = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 20, n))), at = 20 + n + 8, own = new Map();
    const arr = i => { const a = g.accessors[i], w = g.bufferViews[a.bufferView], s = at + (w.byteOffset || 0) + (a.byteOffset || 0), c = a.count * (a.type === "VEC3" ? 3 : 1), K = { 5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array }[a.componentType]; return new K(b, s, c); };
    for (const id of u.ids) { const d = MODEL.parts.find(p => p.id === id); own.set(d, []); for (const nm of d.nodes) own.get(d).push(g.nodes.find(x => x.name === nm)); }
    for (const [d, nodes] of own) {
      const set = nodes.filter(Boolean).map(x => ({ m: x.matrix, p: g.meshes[x.mesh].primitives[0] })).map(x => ({ m: x.m, P: arr(x.p.attributes.POSITION), N: arr(x.p.attributes.NORMAL), I: arr(x.p.indices) }));
      const P = new Float32Array(set.reduce((s, x) => s + x.P.length, 0)), N = new Float32Array(P.length), I = new Uint32Array(set.reduce((s, x) => s + x.I.length, 0)), [ox, oy, oz] = u.shift; let q = 0, j = 0;
      for (const { m, P: a, N: c, I: e } of set) {
        const o = m || [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], s = q / 3; for (const i of e) I[j++] = i + s;
        for (let i = 0; i < a.length; i += 3, q += 3) { const x = a[i], y = a[i + 1], z = a[i + 2], X = c[i], Y = c[i + 1], Z = c[i + 2];
          P[q] = o[0] * x + o[4] * y + o[8] * z + o[12] + ox; P[q + 1] = o[1] * x + o[5] * y + o[9] * z + o[13] + oy; P[q + 2] = o[2] * x + o[6] * y + o[10] * z + o[14] + oz;
          N[q] = o[0] * X + o[4] * Y + o[8] * Z; N[q + 1] = o[1] * X + o[5] * Y + o[9] * Z; N[q + 2] = o[2] * X + o[6] * Y + o[10] * Z; }
      }
      if (!P.length) continue; const G = new T.BufferGeometry(); G.setAttribute("position", new T.BufferAttribute(P, 3)); G.setAttribute("normal", new T.BufferAttribute(N, 3)); G.setIndex(new T.BufferAttribute(I, 1)); G.computeBoundingBox(); d.g = G; d.geo = () => G;
    }
    u.shape = true;
  }

  /* ---------- 저장: 바뀐 것이 있을 때만 보낸다 ---------- */
  const sent = u => ({ name: u.name, dir: u.dir, step: u.step, files: u.files, real: +u.real || 0, real_y: +u.realY || 0, real_z: +u.realZ || 0, st: u.st || null, k: u.k || 1, mo: u.mo || {}, msgs: (u.msgs || []).slice(-200).map(({ who, t, photos }) => ({ who, t, photos })) });
  let fail = () => {}, chain = Promise.resolve();
  const later = f => { const p = chain.then(f); chain = p.catch(() => {}); return p; };       // 저장은 누른 순서대로
  function save(u, ver) { const b = sent(u), k = JSON.stringify(b); if (!ver && k === u.key) return chain; u.key = k; return later(() => call("PATCH", unitUrl(u), ver ? { ...b, ver } : b)).then(s => { u.stale = s.stale; u.oldPlan = s.old_plan; if (s.want) u.want = s.want; return s; }).catch(e => { u.key = ""; fail(e.message); }); }
  const saveFile = (i, b) => later(() => call("PATCH", `/api/files/${i}`, b)).catch(e => { fail(e.message); });
  const gone = () => { try { return JSON.parse(localStorage.getItem("eqtwin.hidden") || "[]"); } catch { return []; } };
  const hide = (id, on = true) => { try { localStorage.setItem("eqtwin.hidden", JSON.stringify(on ? [...gone(), id] : gone().filter(x => x !== id))); } catch {} }; // 지운 예시는 이 PC의 화면에서만 숨긴다
  async function load() {
    const h = new Set(gone()), M = MODEL; for (const k of ["units", "layouts"]) for (let i = M[k].length - 1; i >= 0; i--) if (h.has(M[k][i].id)) M[k].splice(i, 1); for (const i of h) delete M.files[i]; for (const u of M.units) u.files = u.files.filter(i => M.files[i]);
    const s = await call("GET", "/api/library"), ex = { ...M.files }; for (const i in M.files) delete M.files[i]; for (const f of s.files) M.files[f.id] = file(f); Object.assign(M.files, ex); M.units.unshift(...s.units.map(x => apply({}, x)));
  }
  async function adopt(id) { // 이 화면을 연 뒤에 다른 곳에서 만든 설비를 목록에 더한다
    const s = await call("GET", "/api/library"), x = s.units.find(x => x.id === id); if (!x || MODEL.units.some(u => u.id === id)) return null;
    for (const f of s.files) MODEL.files[f.id] ||= file(f); const u = apply({}, x); MODEL.units.unshift(u); return u;
  }
  return { call, load, adopt, apply, shape, save, saveFile, file, hide, unitUrl, ID, later, onFail: f => { fail = f; } };
})();
