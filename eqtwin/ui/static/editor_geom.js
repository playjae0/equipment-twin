// 장면 편집기 3D 형상: 노드 형상(scene-1.0) → three.js BufferGeometry. 국소 좌표는 build.local_solid와 같다
// (상자·STEP 부품 = 바닥 가운데, 원통 z = 바닥 가운데·x/y = 바닥에 눕힘, 윤곽 압출 = 평면 XY·XZ·YZ).
import * as THREE from "three";

const D2R = Math.PI / 180;
export function bulgePts(p) {   // 윤곽 점 → 꺾은선. 호(bulge, DXF와 같은 뜻: 양수 = 반시계)는 12조각
  const out = [];
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length], bg = a[2] || 0;
    out.push([a[0], a[1]]);
    if (Math.abs(bg) < 1e-9) continue;
    const dx = b[0] - a[0], dy = b[1] - a[1], c = Math.hypot(dx, dy), sg = Math.abs(bg) * c / 2;
    const M = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], t = bg * c / 2;
    const m = [M[0] + dy / c * t, M[1] - dx / c * t];            // build.bulge_mid와 같은 가운데 점
    const r = (c * c / 4 + sg * sg) / (2 * sg), k = r / Math.hypot(M[0] - m[0], M[1] - m[1]);
    const cx = m[0] + (M[0] - m[0]) * k, cy = m[1] + (M[1] - m[1]) * k;
    const a0 = Math.atan2(a[1] - cy, a[0] - cx), sweep = 4 * Math.atan(bg);
    for (let q = 1; q < 12; q++) { const ang = a0 + sweep * q / 12; out.push([cx + r * Math.cos(ang), cy + r * Math.sin(ang)]); }
  }
  return out;
}
export function geometry(sh) {
  let g;
  if (sh.type === "box" || sh.type === "ref") {
    g = new THREE.BoxGeometry(sh.w, sh.d, sh.h); g.translate(0, 0, sh.h / 2);
  } else if (sh.type === "cylinder") {
    const r = sh.d / 2, ax = sh.axis || "z";
    g = new THREE.CylinderGeometry(r, r, sh.h, 40);    // three 원통은 y축
    if (ax === "z") { g.rotateX(Math.PI / 2); g.translate(0, 0, sh.h / 2); }
    else if (ax === "x") { g.rotateZ(Math.PI / 2); g.translate(0, 0, r); }
    else g.translate(0, 0, r);
  } else {
    const shape = new THREE.Shape(bulgePts(sh.points).map(([u, v]) => new THREE.Vector2(u, v)));
    g = new THREE.ExtrudeGeometry(shape, { depth: sh.h, bevelEnabled: false });
    const m = new THREE.Matrix4();
    if (sh.plane === "XZ") m.set(1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 1);       // (u,v,w) → (u,w,v)
    else if (sh.plane === "YZ") m.set(0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1);  // (u,v,w) → (w,u,v)
    if (sh.plane === "XZ" || sh.plane === "YZ") g.applyMatrix4(m);
    g.computeVertexNormals();
  }
  return g;
}
// 밑그림 면: 그림 왼쪽 아래 = pos, 가로 → (바닥·정면) x 또는 (옆면) y, 세로 → (바닥) y 또는 (정면·옆면) z
export function underlayGeometry(u) {
  const g = new THREE.PlaneGeometry(u.size[0], u.size[1]);
  g.translate(u.size[0] / 2, u.size[1] / 2, 0);
  const m = new THREE.Matrix4();
  if (u.face === "front") m.set(1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1);       // (a,b) → (a,0,b)
  else if (u.face === "side") m.set(0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1);   // (a,b) → (0,a,b)
  if (u.face === "front" || u.face === "side") g.applyMatrix4(m);
  g.translate(...u.pos);
  return g;
}
export function place(obj, n) {
  obj.position.set(...(n.pos || [0, 0, 0]));
  obj.rotation.set(...(n.rot || [0, 0, 0]).map((d) => d * D2R), "ZYX");
}
