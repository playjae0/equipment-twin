// R38: editor_core.js 점검. node editor_check.js scale|bbox
// scale: 합성 10건 두 점 배율(장면 전체 5·노드 하나 5) 뒤 두 점 거리 오차. bbox: 합성 장면 10개와 부품별 장면 좌표 외곽(파이썬과 대조용).
"use strict";
const C = require("../../eqtwin/ui/static/editor_core.js");
let seed = 7;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
const pick = (a) => a[Math.floor(rnd() * a.length)];
function randomScene(i) {
  const s = C.newScene(`합성 ${i}`);
  const units = [C.addUnit(s), C.addUnit(s)];
  C.byId(s, units[1]).pos = [0, 900, 0];
  C.byId(s, units[1]).rot = [0, 0, pick([0, 90, 180, 270])];
  for (let k = 0; k < 4; k++) {
    const t = pick(["box", "cylinder", "extrude"]);
    const shape = t === "box" ? { w: 50 + rnd() * 400, d: 50 + rnd() * 300, h: 20 + rnd() * 300 }
      : t === "cylinder" ? { d: 20 + rnd() * 200, h: 30 + rnd() * 300, axis: pick(["x", "y", "z"]) }
        : { plane: pick(["XY", "XZ", "YZ"]), h: 10 + rnd() * 80, points: [[0, 0, 0], [120, 0, pick([0, 1])], [120, 80, 0], [0, 80, 0]] };
    const id = C.addPart(s, pick(units), t, { shape });
    C.byId(s, id).rot = [pick([0, 90]), pick([0, 90, 180]), pick([0, 90, 270])];
    C.byId(s, id).pos = [Math.round(rnd() * 1000), Math.round(rnd() * 600), Math.round(rnd() * 200)];
  }
  return s;
}
const mode = process.argv[2];
if (mode === "scale") {
  const rows = [];
  for (let i = 0; i < 10; i++) {
    const s = randomScene(i);
    const ps = C.parts(s);
    const a = pick(ps), b = i < 5 ? pick(ps) : a;     // 앞 5건: 장면 전체(부품 둘), 뒤 5건: 노드 하나(같은 부품의 두 꼭짓점)
    const ka = pick(C.CORNERS).key;
    let kb = pick(C.CORNERS).key;
    while (a === b && kb === ka) kb = pick(C.CORNERS).key;
    const pa = C.corner(s, a.id, ka), pb = C.corner(s, b.id, kb);
    if (C.dist(pa, pb) < 1) { i--; continue; }
    const L = 100 + rnd() * 3000;
    const scope = i < 5 ? null : a.id;
    const r = C.twoPointScale(s, pa, pb, L, scope);
    const got = C.dist(C.corner(s, a.id, ka), C.corner(s, b.id, kb));
    rows.push({ scope: scope ? "node" : "scene", k: r.k, length: L, got, err: Math.abs(got - L) / L });
  }
  console.log(JSON.stringify({ rows }));
} else if (mode === "layout") {
  // 설비 2대(각 부품 1~3개, 설비 회전 0·90), 둘째 설비를 겹치게/떨어지게 번갈아 놓는다
  const out = [];
  for (let i = 0; i < 10; i++) {
    const s = C.newScene(`배치 ${i}`);
    const eqs = [C.rootId(s), C.addEquipment(s)];
    for (const e of eqs) {
      const u = C.addUnit(s, null, e);
      for (let k = 0; k < 1 + Math.floor(rnd() * 3); k++)
        C.byId(s, C.addPart(s, u, pick(["box", "cylinder"]), { shape: pick([{ w: 300 + rnd() * 500, d: 200 + rnd() * 400, h: 100 + rnd() * 600 }, { d: 100 + rnd() * 300, h: 100 + rnd() * 400 }]) })).rot = [0, 0, pick([0, 90])];
    }
    C.byId(s, eqs[1]).rot = [0, 0, pick([0, 90])];
    const a = C.worldBox(s, eqs[0]);
    C.byId(s, eqs[1]).pos = [0, 0, 0];
    const b0 = C.worldBox(s, eqs[1]);
    const gap = i % 2 ? Math.round(50 + rnd() * 900) : -Math.round(30 + rnd() * 100);   // 홀수: 떨어짐, 짝수: 겹침
    C.byId(s, eqs[1]).pos = [a[3] - b0[0] + gap, (a[1] - b0[1]) + Math.round(rnd() * 50), 0];
    out.push({ scene: s, layout: C.layout(s) });
  }
  console.log(JSON.stringify({ layouts: out }));
} else if (mode === "underlay") {
  // 그림 10장: 알려진 두 점(픽셀)과 실제 길이 → 크기 맞춤 뒤 장면 좌표 두 점 거리
  const rows = [];
  for (let i = 0; i < 10; i++) {
    const s = C.newScene("밑그림");
    const px = [400 + Math.floor(rnd() * 3000), 300 + Math.floor(rnd() * 2000)];
    const u = s.underlays[C.addUnderlay(s, "_uploads/x.png", px, pick(["floor", "front", "side"]))];
    u.pos = [Math.round(rnd() * 1000), Math.round(rnd() * 1000), 0];
    const pa = [Math.floor(rnd() * px[0]), Math.floor(rnd() * px[1])];
    let pb = [Math.floor(rnd() * px[0]), Math.floor(rnd() * px[1])];
    if (pa[0] === pb[0] && pa[1] === pb[1]) pb = [pb[0] + 10, pb[1]];
    const L = 200 + rnd() * 8000;
    C.underlayScale(u, pa, pb, L);
    const got = C.dist(C.underlayPoint(u, pa), C.underlayPoint(u, pb));
    rows.push({ face: u.face, length: L, got, err: Math.abs(got - L) / L });
  }
  console.log(JSON.stringify({ rows }));
} else if (mode === "draft") {
  // R41: 초안 장면 붙이기(빈 장면 → 첫 설비 자리, 부품 있는 장면 → 새 설비)와 기준값 하나로 크기 맞추기
  const draft = JSON.parse(process.argv[3]);
  const empty = C.newScene("빈 장면");
  const m1 = C.mergeDraft(empty, draft, 10);
  const full = randomScene(3);
  const before = C.parts(full).length;
  const m2 = C.mergeDraft(full, draft, 10);
  const ids = full.nodes.map((n) => n.id);
  const rs = [];
  for (const [s, m] of [[empty, m1], [full, m2]]) {
    for (const [ax, L] of [["x", 1200], ["z", 750]]) {
      const r = C.refScale(s, m.eq, ax, L);
      const b = C.worldBox(s, m.eq), i = "xyz".indexOf(ax);
      rs.push({ ok: r.ok, axis: ax, length: L, got: b[i + 3] - b[i],
        sources: [...new Set(C.subtree(s, m.eq).map((id) => C.byId(s, id).scale_source))] });
    }
  }
  console.log(JSON.stringify({ empty_eq: m1.eq, empty_roots: C.roots(empty).length, empty_parts: C.parts(empty).length,
    full_eq: m2.eq, full_roots: C.roots(full).length, full_parts: C.parts(full).length, before, unique: new Set(ids).size === ids.length,
    tags: C.parts(full).filter((n) => m2.ids.includes(n.id)).map((n) => n.tag), rows: rs,
    noshape: C.refScale(C.newScene("x"), null, "x", 100) }));
} else {
  const out = [];
  for (let i = 0; i < 10; i++) {
    const s = randomScene(i);
    out.push({ scene: s, boxes: Object.fromEntries(C.parts(s).map((n) => [n.id, C.worldBox(s, n.id)])) });
  }
  console.log(JSON.stringify({ scenes: out }));
}
