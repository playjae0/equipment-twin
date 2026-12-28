// 장면 편집기 3D(three.js r188, vendor/three). mm 단위, Z 위. 노드마다 Group(위치·회전), 부품은 그 안에 Mesh.
// 회전 규칙은 build.py와 같다: X → Y → Z 차례로 장면 축 기준(three Euler 순서 'ZYX' = Rz·Ry·Rx).
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { geometry, place, underlayGeometry } from "./editor_geom.js";

const C = window.EditorCore, ED = window.Editor;
const canvas = document.getElementById("edCanvas");
const wrap = document.getElementById("viewWrap");
const D2R = Math.PI / 180;

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(window.devicePixelRatio || 1);
renderer.localClippingEnabled = true;
// 3D 도구(view3d_tools.js): 불투명도와 단면. 단면은 장면 외곽 범위의 위치(0~1)로 잡고, 잘린 곳은 안쪽 면을 단면 색으로 채운다
let alpha = 1, secState = null;
const clip = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
const CAP_COLOR = 0x7d8794;
const scene3 = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 1, 1e6);
camera.up.set(0, 0, 1);
const orbit = new OrbitControls(camera, canvas);
const tc = new TransformControls(camera, canvas);
const tcHelper = tc.getHelper();
scene3.add(tcHelper);
scene3.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 2.2));
const sun = new THREE.DirectionalLight(0xffffff, 1.4);
sun.position.set(1, -2, 3);
scene3.add(sun);
const texCache = {};
let grid3 = null, root3 = null, groups = {}, cur = null, sel = null, dragging = false;

function themeColors() {
  const cs = getComputedStyle(document.documentElement);
  return { bg: cs.getPropertyValue("--canvas").trim() || "#eef1f4" };
}
function build(s, selId) {
  if (dragging) return;
  cur = s;
  if (root3) { tc.detach(); scene3.remove(root3); root3.traverse((o) => { if (o.geometry) o.geometry.dispose(); }); }
  root3 = new THREE.Group(); groups = {};
  const walk = (id, parent) => {
    const n = C.byId(s, id), g = new THREE.Group();
    g.userData.id = id; place(g, n); parent.add(g); groups[id] = g;
    if (n.shape) {
      const col = n.id === selId ? 0xf08c2a : (n.tag ? 0x4f8fd8 : 0xaeb6bf);
      const op = alpha * (selId && n.id !== selId ? 0.75 : 1), planes = secPlanes();
      const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.7, metalness: 0.05,
        side: planes.length ? THREE.FrontSide : THREE.DoubleSide, transparent: op < 1, opacity: op,
        depthWrite: alpha >= 1, clippingPlanes: planes });
      const geo = geometry(n.shape), mesh = new THREE.Mesh(geo, mat);
      mesh.userData.id = id; g.add(mesh);
      if (planes.length) {   // 잘린 곳으로 보이는 안쪽 면 = 단면
        const cap = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: CAP_COLOR, side: THREE.BackSide,
          transparent: op < 1, opacity: op, depthWrite: alpha >= 1, clippingPlanes: planes }));
        g.add(cap);
      }
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 25),
        new THREE.LineBasicMaterial({ color: 0x2b3440, transparent: alpha < 1, opacity: alpha, clippingPlanes: planes }));
      g.add(edges);
    }
    for (const c of C.children(s, id)) walk(c.id, g);
  };
  for (const r of C.roots(s)) walk(r.id, root3);
  for (const u of s.underlays || []) {   // 밑그림: 그림 판(고르기·찍기 대상 아님)
    const tex = texCache[ED.underlayUrl(u)] || (texCache[ED.underlayUrl(u)] = new THREE.TextureLoader().load(ED.underlayUrl(u)));
    tex.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: u.opacity, side: THREE.DoubleSide, depthWrite: false });
    root3.add(new THREE.Mesh(underlayGeometry(u), mat));
  }
  scene3.add(root3);
  sel = selId;
  if (selId && groups[selId] && selId !== C.rootId(s)) tc.attach(groups[selId]);
  const wb = sceneBox(s);
  const size = wb ? Math.max(wb[3] - wb[0], wb[4] - wb[1], 1000) : 1000;
  const g = Number(document.getElementById("grid").value) || 10;
  if (grid3) scene3.remove(grid3);
  const step = Math.max(g, Math.pow(10, Math.floor(Math.log10(size / 10))));
  const div = Math.min(200, Math.ceil(size * 2 / step));
  grid3 = new THREE.GridHelper(div * step, div, 0x8c959f, 0xc8d0d8);
  grid3.rotation.x = Math.PI / 2;
  if (wb) grid3.position.set((wb[0] + wb[3]) / 2, (wb[1] + wb[4]) / 2, 0);
  scene3.add(grid3);
  tc.setTranslationSnap(g || null);
  tc.setRotationSnap(15 * D2R);
}
function sceneBox(s) {   // 설비 전부 + 밑그림
  const bs = C.roots(s).map((r) => C.worldBox(s, r.id)).filter(Boolean);
  for (const u of s.underlays || []) {
    const ps = [[0, u.px[1]], [u.px[0], 0]].map((p) => C.underlayPoint(u, p));
    bs.push([0, 1, 2].map((i) => Math.min(ps[0][i], ps[1][i])).concat([0, 1, 2].map((i) => Math.max(ps[0][i], ps[1][i]))));
  }
  if (!bs.length) return null;
  return [0, 1, 2].map((i) => Math.min(...bs.map((b) => b[i]))).concat([3, 4, 5].map((i) => Math.max(...bs.map((b) => b[i]))));
}
function secPlanes() {
  if (!secState || !cur) return [];
  const wb = sceneBox(cur);
  if (!wb) return [];
  const i = secState.axis, d = wb[i] + secState.f * (wb[i + 3] - wb[i]);
  const nrm = [0, 0, 0]; nrm[i] = secState.flip ? 1 : -1;   // 남기는 쪽: 기본은 좌표 ≤ d
  clip.normal.set(nrm[0], nrm[1], nrm[2]); clip.constant = secState.flip ? -d : d;
  return [clip];
}
const tools = {
  setOpacity(a) { alpha = Math.max(0.1, Math.min(1, Number(a) || 1)); if (cur) build(cur, sel); },
  setSection(axis, frac, flip) {
    const i = { x: 0, y: 1, z: 2 }[axis];
    secState = i === undefined ? null : { axis: i, f: Math.max(0, Math.min(1, Number(frac))), flip: !!flip };
    if (cur) build(cur, sel);
  },
  capture() {   // 조작 손잡이는 빼고 지금 시점 그대로 그려 PNG로
    const vis = tcHelper.visible;
    tcHelper.visible = false;
    renderer.render(scene3, camera);
    const url = renderer.domElement.toDataURL("image/png");
    tcHelper.visible = vis;
    return url;
  },
};
function fit() {
  if (!cur) return;
  const wb = sceneBox(cur) || [-500, -500, 0, 500, 500, 500];
  const c = new THREE.Vector3((wb[0] + wb[3]) / 2, (wb[1] + wb[4]) / 2, (wb[2] + wb[5]) / 2);
  const r = Math.max(Math.hypot(wb[3] - wb[0], wb[4] - wb[1], wb[5] - wb[2]) / 2, 200);
  orbit.target.copy(c);
  const d = r / Math.sin(camera.fov * D2R / 2) * 1.1;
  const dir = view === "front" ? new THREE.Vector3(0, -1, 0.0001) : view === "top" ? new THREE.Vector3(0, -0.0001, 1)
    : new THREE.Vector3(1, -1.4, 0.9).normalize();
  camera.position.copy(c).addScaledVector(dir, d);
  camera.near = d / 100; camera.far = d * 100; camera.updateProjectionMatrix();
  orbit.update();
}
let view = "iso";
function setView(v) { view = v; fit(); }
function resize() {
  const w = wrap.clientWidth || 800, h = wrap.clientHeight || 600;
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(wrap);
resize();
tc.addEventListener("dragging-changed", (e) => {
  orbit.enabled = !e.value; dragging = e.value;
  if (!e.value && sel && groups[sel]) {
    const g = groups[sel];
    const rot = [g.rotation.x, g.rotation.y, g.rotation.z].map((r) => r / D2R);
    ED.moved(sel, [g.position.x, g.position.y, g.position.z], rot);
  }
});
// 누르기: 고르기, 또는 두 점 배율의 점 찍기(누른 부품의 가장 가까운 꼭짓점)
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
let downAt = null;
canvas.addEventListener("pointerdown", (e) => { downAt = [e.clientX, e.clientY]; });
canvas.addEventListener("pointerup", (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 4 || dragging || !root3) return;
  const r = canvas.getBoundingClientRect();
  ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const hits = ray.intersectObjects(root3.children, true).filter((h) => h.object.isMesh && h.object.userData.id);
  if (!hits.length) return;
  const id = hits[0].object.userData.id, p = hits[0].point;
  if (ED.E.pick) {
    let best = null, bd = Infinity;
    for (const c of C.cornersOf(cur, id)) { const d = Math.hypot(c.p[0] - p.x, c.p[1] - p.y, c.p[2] - p.z); if (d < bd) { bd = d; best = c.key; } }
    if (best) ED.picked(id, best);
  } else ED.select(id);
});
function mode(m) { tc.setMode(m); }
function loop() {
  requestAnimationFrame(loop);
  const bg = themeColors().bg;
  if (scene3.userData.bg !== bg) { scene3.background = new THREE.Color(bg); scene3.userData.bg = bg; }
  renderer.render(scene3, camera);
}
loop();
ED.attachView({ update: build, fit, setView, mode });
if (window.attach3dTools) window.attach3dTools(document.querySelector("#paneView .paneHead"), tools, "eqtwin_scene");
