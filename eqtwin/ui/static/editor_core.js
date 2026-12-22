// 장면 편집기의 장면 다루기(scene-1.0). 화면·three.js와 떨어진 순수 함수라 node 시험에서 그대로 돈다.
// 좌표 규칙은 eqtwin/scene/build.py와 같다: mm, Z 위, 회전은 X → Y → Z(도, 원점 기준) 뒤 이동, 부모 순서로 쌓음.
(function () {
"use strict";

const FORMAT = "scene-1.0";
const GRADE_TEXT = { hand: "손으로 만듦", inferred: "추론", precise: "정밀" };
const SHAPE_TEXT = { box: "상자", cylinder: "원통", extrude: "윤곽 압출", ref: "STEP 부품" };
const KIND_TEXT = { equipment: "설비", unit: "유닛", part: "부품" };
// 꼭짓점 이름: x(왼·오) y(앞·뒤) z(아래·위). 앞 = -y(정면에서 보는 쪽)
const CORNERS = [];
for (const z of [0, 1]) for (const y of [0, 1]) for (const x of [0, 1])
  CORNERS.push({ key: `${x}${y}${z}`, text: `${x ? "오른" : "왼"}쪽·${y ? "뒤" : "앞"}·${z ? "위" : "아래"}`, x, y, z });

function newScene(name) {
  return { format: FORMAT, units: "mm", name: name || "새 장면",
    nodes: [{ id: "EQ", parent: null, kind: "equipment", name: name || "새 설비", pos: [0, 0, 0], rot: [0, 0, 0],
      scale_source: "user_input", grade: "hand" }], underlays: [], scale_refs: [] };
}
const byId = (s, id) => s.nodes.find((n) => n.id === id) || null;
const children = (s, id) => s.nodes.filter((n) => n.parent === id);
function subtree(s, id) {
  const out = [id];
  for (let i = 0; i < out.length; i++) for (const c of children(s, out[i])) out.push(c.id);
  return out;
}
function nextId(s, prefix) {
  let i = 1;
  const ids = new Set(s.nodes.map((n) => n.id));
  while (ids.has(prefix + i)) i++;
  return prefix + i;
}
const snap = (v, g) => (g > 0 ? Math.round(v / g) * g : v);
const r4 = (v) => Math.round(v * 1e4) / 1e4;

function defaultShape(type) {
  if (type === "cylinder") return { type, d: 100, h: 200, axis: "z" };
  if (type === "extrude") return { type, plane: "XZ", h: 50, points: [[0, 0, 0], [200, 0, 0], [200, 60, 0], [60, 150, 0], [0, 150, 0]] };
  return { type: "box", w: 200, d: 100, h: 100 };
}
// 유닛 추가: 장면 루트(설비) 아래
function addUnit(s, name, equipment) {
  const id = nextId(s, "U");
  s.nodes.push({ id, parent: equipment || rootId(s), kind: "unit", name: name || `유닛 ${id.slice(1)}`, pos: [0, 0, 0], rot: [0, 0, 0],
    scale_source: "user_input", grade: "hand" });
  return id;
}
function rootId(s) { const r = s.nodes.find((n) => n.parent === null); return r ? r.id : null; }
// 부품 추가: parent(유닛·설비) 아래, 이미 있는 형제 옆(+x)에 격자에 맞춰 놓는다
function addPart(s, parent, type, opt) {
  opt = opt || {};
  const p = parent && byId(s, parent) && byId(s, parent).kind !== "part" ? parent : rootId(s);
  const id = nextId(s, "P");
  const sh = Object.assign(defaultShape(type), opt.shape || {});
  let x = 0;
  for (const c of children(s, p)) { const b = localBox(c.shape); if (b) x = Math.max(x, c.pos[0] + b[3]); }
  const g = opt.grid || 10;
  const lb = localBox(sh);
  const pos = opt.pos || [snap(x + (children(s, p).length ? g * 5 : 0) - lb[0], g), 0, 0];
  s.nodes.push({ id, parent: p, kind: "part", name: opt.name || `${SHAPE_TEXT[sh.type]} ${id.slice(1)}`, shape: sh,
    pos: pos.slice(), rot: [0, 0, 0], scale_source: "user_input", grade: opt.grade || "hand",
    tag: opt.tag || "", label: opt.label || "", dwg_no: opt.dwg_no || "" });
  return id;
}
function remove(s, id) {
  if (id === rootId(s)) return false;
  const gone = new Set(subtree(s, id));
  s.nodes = s.nodes.filter((n) => !gone.has(n.id));
  return true;
}
function clone(o) { return JSON.parse(JSON.stringify(o)); }
// 노드(자식 포함)를 복사해 같은 부모에 붙인다. offset은 부모 좌표 mm
function copySubtree(s, id, offset) {
  const src = subtree(s, id).map((k) => byId(s, k));
  const map = {};
  for (const n of src) map[n.id] = nextIdAfter(s, map, n.kind === "unit" ? "U" : n.kind === "part" ? "P" : "EQ");
  for (const n of src) {
    const c = clone(n);
    c.id = map[n.id];
    c.parent = n.id === id ? n.parent : map[n.parent];
    if (n.id === id) c.pos = c.pos.map((v, i) => r4(v + offset[i]));
    if (c.name) c.name = n.id === id ? `${c.name} 복사` : c.name;
    c.tag = ""; c.label = "";   // 태그(신호)는 부품마다 따로라 복사하지 않는다
    s.nodes.push(c);
  }
  return map[id];
}
function nextIdAfter(s, map, prefix) {
  let i = 1;
  const ids = new Set(s.nodes.map((n) => n.id).concat(Object.values(map)));
  while (ids.has(prefix + i)) i++;
  return prefix + i;
}
function duplicate(s, id, grid) {
  const n = byId(s, id);
  const wb = worldBox(s, id);
  const dx = wb ? snap(wb[3] - wb[0] + (grid || 10) * 2, grid || 10) : 100;
  return copySubtree(s, id, n.kind === "unit" ? [0, dx, 0] : [dx, 0, 0]);
}
// 배열: 모두 n개가 되게 step 간격으로 복사
function array(s, id, n, step) {
  const out = [];
  for (let i = 1; i < n; i++) out.push(copySubtree(s, id, step.map((v) => v * i)));
  return out;
}

// ---- 기하: 국소 외곽 상자, 회전, 장면 좌표 --------------------------------------------------------------------
function bulgeMid(a, b, bg) {
  const dx = b[0] - a[0], dy = b[1] - a[1], c = Math.hypot(dx, dy), t = bg * c / 2;
  return [(a[0] + b[0]) / 2 + dy / c * t, (a[1] + b[1]) / 2 - dx / c * t];
}
// 국소 외곽 상자 [x0,y0,z0,x1,y1,z1] (build.local_solid와 같은 자리)
function localBox(sh) {
  if (!sh) return null;
  const t = sh.type;
  if (t === "box" || t === "ref") return [-sh.w / 2, -sh.d / 2, 0, sh.w / 2, sh.d / 2, sh.h];
  if (t === "cylinder") {
    const r = sh.d / 2, h = sh.h, ax = sh.axis || "z";
    if (ax === "z") return [-r, -r, 0, r, r, h];
    if (ax === "x") return [-h / 2, -r, 0, h / 2, r, 2 * r];
    return [-r, -h / 2, 0, r, h / 2, 2 * r];
  }
  if (t === "extrude") {
    const uv = [];
    const p = sh.points;
    for (let i = 0; i < p.length; i++) {
      const a = p[i], b = p[(i + 1) % p.length];
      uv.push([a[0], a[1]]);
      if (a[2]) {   // 호: 가운데 점과 끝점이 만드는 원의 극점까지 넣으면 넉넉하다(편집 표시용)
        const m = bulgeMid(a, b, a[2]);
        uv.push(m);
      }
    }
    const us = uv.map((q) => q[0]), vs = uv.map((q) => q[1]);
    const u0 = Math.min(...us), u1 = Math.max(...us), v0 = Math.min(...vs), v1 = Math.max(...vs), h = sh.h;
    if ((sh.plane || "XY") === "XY") return [u0, v0, 0, u1, v1, h];
    if (sh.plane === "XZ") return [u0, 0, v0, u1, h, v1];
    return [0, u0, v0, h, u1, v1];
  }
  return null;
}
function rotPoint(p, rot) {
  let [x, y, z] = p;
  const [rx, ry, rz] = (rot || [0, 0, 0]).map((d) => d * Math.PI / 180);
  if (rx) { const c = Math.cos(rx), s = Math.sin(rx); [y, z] = [c * y - s * z, s * y + c * z]; }
  if (ry) { const c = Math.cos(ry), s = Math.sin(ry); [x, z] = [c * x + s * z, -s * x + c * z]; }
  if (rz) { const c = Math.cos(rz), s = Math.sin(rz); [x, y] = [c * x - s * y, s * x + c * y]; }
  return [x, y, z];
}
function unrotPoint(p, rot) {
  let [x, y, z] = p;
  const [rx, ry, rz] = (rot || [0, 0, 0]).map((d) => -d * Math.PI / 180);
  if (rz) { const c = Math.cos(rz), s = Math.sin(rz); [x, y] = [c * x - s * y, s * x + c * y]; }
  if (ry) { const c = Math.cos(ry), s = Math.sin(ry); [x, z] = [c * x + s * z, -s * x + c * z]; }
  if (rx) { const c = Math.cos(rx), s = Math.sin(rx); [y, z] = [c * y - s * z, s * y + c * z]; }
  return [x, y, z];
}
// 노드 국소 점 → 장면 좌표
function toWorld(s, id, p) {
  let q = p.slice(), n = byId(s, id);
  while (n) { q = rotPoint(q, n.rot); q = q.map((v, i) => v + (n.pos || [0, 0, 0])[i]); n = n.parent ? byId(s, n.parent) : null; }
  return q;
}
// 장면 좌표의 이동량 → 노드 부모 좌표의 이동량(조상 회전을 되돌림)
function worldDeltaToParent(s, id, d) {
  const chain = [];
  let n = byId(s, id);
  n = n && n.parent ? byId(s, n.parent) : null;
  while (n) { chain.push(n); n = n.parent ? byId(s, n.parent) : null; }
  let q = d.slice();
  for (let i = chain.length - 1; i >= 0; i--) q = unrotPoint(q, chain[i].rot);
  return q;
}
function cornersOf(s, id) {
  const n = byId(s, id);
  const b = n && localBox(n.shape);
  if (!b) return [];
  return CORNERS.map((c) => ({ key: c.key, text: c.text,
    p: toWorld(s, id, [c.x ? b[3] : b[0], c.y ? b[4] : b[1], c.z ? b[5] : b[2]]) }));
}
function corner(s, id, key) { const c = cornersOf(s, id).find((x) => x.key === key); return c ? c.p : null; }
// 노드(자식 포함) 장면 좌표 외곽 상자
function worldBox(s, id) {
  const pts = [];
  for (const k of subtree(s, id)) for (const c of cornersOf(s, k)) pts.push(c.p);
  if (!pts.length) return null;
  const lo = [0, 1, 2].map((i) => Math.min(...pts.map((p) => p[i]))), hi = [0, 1, 2].map((i) => Math.max(...pts.map((p) => p[i])));
  return lo.concat(hi);
}
function moveBy(s, id, d, grid) {
  const n = byId(s, id);
  n.pos = n.pos.map((v, i) => r4(grid ? snap(v + d[i], grid) : v + d[i]));
}
// 면에 붙이기: id를 target 위(장면 좌표 +z)에, 가운데를 맞춰 올린다
function placeOnTop(s, id, target) {
  const a = worldBox(s, id), b = worldBox(s, target);
  if (!a || !b) return false;
  const d = [(b[0] + b[3]) / 2 - (a[0] + a[3]) / 2, (b[1] + b[4]) / 2 - (a[1] + a[4]) / 2, b[5] - a[2]];
  const q = worldDeltaToParent(s, id, d);
  const n = byId(s, id);
  n.pos = n.pos.map((v, i) => r4(v + q[i]));
  return true;
}
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

// ---- 두 점 배율(E2) ----------------------------------------------------------------------------------------
// a·b: 장면 좌표 점, length: 실제 길이 mm, scope: null = 장면 전체, 노드 ID = 그 노드와 자식.
// 배율 k = length / |ab|. 장면 전체면 모든 위치·크기에, 노드면 그 노드의 크기와 자식 위치·크기에 곱한다.
// STEP 부품(ref)은 크기를 바꾸지 않고 경고(정밀 부품이라 배율로 바꾸지 않음).
function scaleShape(sh, k) {
  if (sh.type === "box") { sh.w *= k; sh.d *= k; sh.h *= k; }
  else if (sh.type === "cylinder") { sh.d *= k; sh.h *= k; }
  else if (sh.type === "extrude") { sh.h *= k; sh.points = sh.points.map((p) => [p[0] * k, p[1] * k, p[2] || 0]); }
  for (const key of ["w", "d", "h"]) if (typeof sh[key] === "number") sh[key] = r4(sh[key]);
  if (sh.points) sh.points = sh.points.map((p) => [r4(p[0]), r4(p[1]), p[2]]);
}
function twoPointScale(s, a, b, length, scope) {
  const d0 = dist(a, b);
  if (!(d0 > 1e-6)) return { ok: false, why: "same_point" };
  if (!(length > 0)) return { ok: false, why: "bad_length" };
  const k = length / d0;
  const ids = scope ? subtree(s, scope) : s.nodes.map((n) => n.id);
  const warn = [];
  for (const id of ids) {
    const n = byId(s, id);
    if (!scope || id !== scope) n.pos = n.pos.map((v) => r4(v * k));
    if (n.shape) {
      if (n.shape.type === "ref") warn.push(id);
      else scaleShape(n.shape, k);
    }
    n.scale_source = "user_input";
  }
  s.scale_refs = s.scale_refs || [];
  s.scale_refs.push({ a: a.map(r4), b: b.map(r4), length: r4(length), scope: scope || "scene" });
  return { ok: true, k, ref_not_scaled: warn };
}
// 크기 칸: 형상 종류마다 사람이 고치는 값
function sizeFields(sh) {
  if (!sh) return [];
  if (sh.type === "box" || sh.type === "ref") return [["w", "폭 x"], ["d", "깊이 y"], ["h", "높이 z"]];
  if (sh.type === "cylinder") return [["d", "지름"], ["h", "길이"]];
  if (sh.type === "extrude") return [["h", "두께"]];
  return [];
}
function parts(s) { return s.nodes.filter((n) => n.kind === "part"); }
function tagged(s) { return parts(s).filter((n) => (n.tag || "").trim()); }
// 저장 전 확인: 필수 항목만 막고 나머지는 경고(원칙 8)
function check(s) {
  const errors = [], warnings = [];
  if (!rootId(s)) errors.push(["scene", "no_root"]);
  for (const n of s.nodes) {
    if (n.shape) {
      for (const [k] of sizeFields(n.shape)) if (!(n.shape[k] > 0)) errors.push([n.id, "bad_size"]);
    }
    if (n.kind === "part" && !(n.tag || "").trim()) warnings.push([n.id, "no_tag"]);
  }
  if (!parts(s).length) warnings.push(["scene", "no_part"]);
  return { errors, warnings };
}

// ---- 설비 배치(E4): 루트(설비) 여러 대, 설비 간 간격·겹침 -----------------------------------------------------
function roots(s) { return s.nodes.filter((n) => n.parent === null); }
function equipmentOf(s, id) { let n = byId(s, id); while (n && n.parent) n = byId(s, n.parent); return n ? n.id : null; }
function addEquipment(s, name, grid) {
  let k = 2;
  const ids = new Set(s.nodes.map((n) => n.id));
  while (ids.has("EQ" + k)) k++;
  const id = "EQ" + k;      // 첫 설비가 EQ이므로 둘째는 EQ2
  let x = 0;
  for (const r of roots(s)) { const b = worldBox(s, r.id); x = Math.max(x, b ? b[3] : r.pos[0]); }
  const g = grid || 10;
  s.nodes.push({ id, parent: null, kind: "equipment", name: name || `설비 ${roots(s).length + 1}`, pos: [snap(x + 1000, g), 0, 0],
    rot: [0, 0, 0], scale_source: "user_input", grade: "hand" });
  return id;
}
// 두 상자 [x0,y0,z0,x1,y1,z1]: 겹침(세 축 모두 tol보다 깊이 겹침)과 최소 거리(mm, 떨어진 축만 더함)
function boxRelation(a, b, tol) {
  tol = tol == null ? 1e-6 : tol;
  const sep = [0, 1, 2].map((i) => Math.max(a[i] - b[i + 3], b[i] - a[i + 3], 0));
  const pen = [0, 1, 2].map((i) => Math.min(a[i + 3], b[i + 3]) - Math.max(a[i], b[i]));
  const overlap = pen.every((v) => v > tol);
  // 떼어 놓으려면: 바닥(x·y) 방향 중 덜 옮겨도 되는 쪽과 그 거리(겹친 길이)
  const move = overlap ? (pen[0] <= pen[1] ? { axis: "x", mm: pen[0] } : { axis: "y", mm: pen[1] }) : null;
  return { overlap, gap: Math.hypot(...sep), sep, depth: overlap ? Math.min(...pen) : 0, pen, move };
}
function layout(s) {
  const rs = roots(s).filter((r) => worldBox(s, r.id));
  const out = [];
  for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {
    const r = boxRelation(worldBox(s, rs[i].id), worldBox(s, rs[j].id));
    out.push(Object.assign({ a: rs[i].id, b: rs[j].id }, r));
  }
  return out;
}

// ---- 밑그림(E3): 그림(스캔·PPT를 그림으로 내보낸 것)을 바닥·정면·옆면에 깔고 두 점으로 크기를 맞춘다 ----------
const FACES = { floor: "바닥(평면)", front: "정면", side: "옆면(우측면)" };
function addUnderlay(s, path, px, face, label) {
  s.underlays = s.underlays || [];
  s.underlays.push({ path, label: label || path.split("/").pop(), face: face || "floor", pos: [0, 0, 0], size: [px[0], px[1]], px: [px[0], px[1]], opacity: 0.5 });
  return s.underlays.length - 1;
}
// 그림 픽셀(왼쪽 위 0,0, 아래로 +) → 장면 좌표 mm
function underlayPoint(u, p) {
  const kx = u.size[0] / u.px[0], ky = u.size[1] / u.px[1];
  const a = p[0] * kx, b = (u.px[1] - p[1]) * ky;
  if (u.face === "front") return [u.pos[0] + a, u.pos[1], u.pos[2] + b];
  if (u.face === "side") return [u.pos[0], u.pos[1] + a, u.pos[2] + b];
  return [u.pos[0] + a, u.pos[1] + b, u.pos[2]];
}
// 그림 위 두 점(픽셀)과 그 사이 실제 길이 → 그림 크기(mm). 가로·세로 같은 배율
function underlayScale(u, pa, pb, length) {
  const d = Math.hypot(pa[0] - pb[0], pa[1] - pb[1]);
  if (!(d > 0)) return { ok: false, why: "same_point" };
  if (!(length > 0)) return { ok: false, why: "bad_length" };
  const k = length / d;
  u.size = [r4(u.px[0] * k), r4(u.px[1] * k)];
  return { ok: true, k };
}


// ---- LLM 초안(E8, 실험) --------------------------------------------------------------------------------------
// draft: 서버가 준 초안 장면(설비 하나 + 부품). 지금 장면에 부품이 없으면 첫 설비 자리에, 있으면 새 설비로 오른쪽에 붙인다.
function mergeDraft(s, draft, grid) {
  const droot = draft.nodes.find((n) => !n.parent);
  const dparts = draft.nodes.filter((n) => n.parent && n.kind === "part");
  let eq;
  if (!parts(s).length && roots(s).length === 1 && children(s, rootId(s)).length === 0) {
    eq = rootId(s);
    const r = byId(s, eq);
    if (droot && droot.name) r.name = droot.name;
    r.grade = "inferred"; r.scale_source = droot ? droot.scale_source : "ratio_only";
  } else {
    eq = addEquipment(s, droot && droot.name, grid);
    const r = byId(s, eq);
    r.grade = "inferred"; r.scale_source = droot ? droot.scale_source : "ratio_only";
  }
  const used = new Set(s.nodes.map((n) => n.id));
  let k = 1;
  const ids = [];
  for (const n of dparts) {
    while (used.has("P" + k)) k++;
    const id = "P" + k; used.add(id); ids.push(id);
    s.nodes.push(Object.assign(JSON.parse(JSON.stringify(n)), { id, parent: eq, tag: "", label: "" }));
  }
  if (droot && Array.isArray(draft.draft_assumed)) byId(s, eq).note = ["llm_draft"].concat(draft.draft_assumed.map((a) => "가정: " + a));
  return { eq, ids };
}
// 기준값 하나: 설비(또는 장면) 전체 외곽의 axis 방향 길이를 length mm로 맞춤(두 점 배율과 같은 계산)
function refScale(s, scope, axis, length) {
  const ids = scope ? [scope] : roots(s).map((r) => r.id);
  let bb = null;
  for (const id of ids) { const b = worldBox(s, id); if (b) bb = bb ? [0, 1, 2].map((i) => Math.min(bb[i], b[i])).concat([3, 4, 5].map((i) => Math.max(bb[i], b[i]))) : b; }
  if (!bb) return { ok: false, why: "no_shape" };
  const i = "xyz".indexOf(axis);
  if (i < 0) return { ok: false, why: "bad_axis" };
  const a = [0, 0, 0], b = [0, 0, 0];
  a[i] = bb[i]; b[i] = bb[i + 3];
  return twoPointScale(s, a, b, length, scope || null);
}
const API = { FORMAT, GRADE_TEXT, SHAPE_TEXT, KIND_TEXT, CORNERS, newScene, byId, children, subtree, rootId, addUnit, addPart,
  remove, duplicate, array, copySubtree, localBox, toWorld, cornersOf, corner, worldBox, moveBy, placeOnTop, dist,
  twoPointScale, sizeFields, parts, tagged, check, snap, rotPoint, roots, equipmentOf, addEquipment, boxRelation, layout,
  FACES, addUnderlay, underlayPoint, underlayScale, mergeDraft, refScale };
if (typeof module !== "undefined") module.exports = API;
if (typeof window !== "undefined") window.EditorCore = API;
})();
