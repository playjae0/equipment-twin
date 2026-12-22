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
} else {
  const out = [];
  for (let i = 0; i < 10; i++) {
    const s = randomScene(i);
    out.push({ scene: s, boxes: Object.fromEntries(C.parts(s).map((n) => [n.id, C.worldBox(s, n.id)])) });
  }
  console.log(JSON.stringify({ scenes: out }));
}
