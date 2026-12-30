// R38: editor_geom.js(three.js 형상)의 외곽이 editor_core.localBox(= build.local_solid)와 같은지.
// node editor_geom_check.mjs <three 폴더가 든 node_modules의 부모 폴더>/editor_geom.js
import { pathToFileURL } from "node:url";
import { createRequire } from "module";
const require = createRequire(import.meta.url);
const [geomPath, corePath] = process.argv.slice(2);
const G = await import(pathToFileURL(geomPath).href);
const C = require(corePath);
const THREE = await import("three");
const shapes = [
  { type: "box", w: 120, d: 80, h: 45 }, { type: "ref", w: 30, d: 60, h: 90 },
  { type: "cylinder", d: 50, h: 70, axis: "z" }, { type: "cylinder", d: 50, h: 70, axis: "x" }, { type: "cylinder", d: 50, h: 70, axis: "y" },
  ...["XY", "XZ", "YZ"].map((plane) => ({ type: "extrude", plane, h: 10, points: [[0, 0, 0], [100, 0, 1.0], [100, 40, 0], [0, 40, 0]] })),
  ...["XY", "XZ", "YZ"].map((plane) => ({ type: "extrude", plane, h: 30, points: [[0, 0, 0], [160, 0, 0], [160, 40, 0], [60, 90, 0], [0, 90, 0]] })),
];
const rows = [];
for (const sh of shapes) {
  const g = G.geometry(sh);
  g.computeBoundingBox();
  const b = g.boundingBox, want = C.localBox(sh);
  const got = [b.min.x, b.min.y, b.min.z, b.max.x, b.max.y, b.max.z];
  rows.push({ type: sh.type, plane: sh.plane || sh.axis || "", err: Math.max(...got.map((v, i) => Math.abs(v - want[i]))) });
}
// 회전 순서: place(rot 30,40,50)한 점과 core.rotPoint 결과
const o = new THREE.Object3D();
G.place(o, { pos: [10, 20, 30], rot: [30, 40, 50] });
o.updateMatrixWorld();
const v = new THREE.Vector3(7, -3, 5).applyMatrix4(o.matrixWorld);
const q = C.rotPoint([7, -3, 5], [30, 40, 50]).map((x, i) => x + [10, 20, 30][i]);
console.log(JSON.stringify({ rows, rot_err: Math.max(Math.abs(v.x - q[0]), Math.abs(v.y - q[1]), Math.abs(v.z - q[2])) }));
