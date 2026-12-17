// R16: viewer.js를 가짜 WebGL 문맥으로 끝까지 돌려 본다(실행 오류·그리기 호출 수 확인). 실제 화면 표시는 사내 점검표 B.
"use strict";
const calls = {};
const gl = new Proxy({}, {
  get(_, k) {
    if (k === "getShaderParameter" || k === "getProgramParameter") return () => true;
    if (k === "getAttribLocation") return (p, n) => (n === "aPos" ? 0 : 1);
    if (k === "readPixels") return (x, y, w, h, f, t, out) => { out[0] = 2; out[1] = 0; out[2] = 0; out[3] = 255; };
    if (typeof k === "string" && /^[A-Z_0-9]+$/.test(k)) return k;            // 상수
    return (...a) => { calls[k] = (calls[k] || 0) + 1; return { k }; };
  },
});
const listeners = {};
global.window = { devicePixelRatio: 1, addEventListener: (t, f) => { listeners[t] = f; } };
const canvas = {
  clientWidth: 400, clientHeight: 300, width: 0, height: 0,
  getContext: () => gl, addEventListener: (t, f) => { listeners["c_" + t] = f; },
  getBoundingClientRect: () => ({ left: 0, top: 0 }),
};
const { Viewer } = require(process.argv[2]);
const v = new Viewer(canvas);
const box = { v: [0,0,0,1,0,0,1,1,0,0,1,0,0,0,1,1,0,1,1,1,1,0,1,1],
  f: [0,2,1,0,3,2,4,5,6,4,6,7,0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7] };
const I = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];
const T = [1,0,0,2, 0,1,0,0, 0,0,1,0, 0,0,0,1];
v.setModel({ meshes: { U01: Object.assign({ class: "frame", color_index: 0 }, box), U02: Object.assign({ class: "other", color_index: 1 }, box) },
  instances: [{ key: "U01", unit: "U01", m: I }, { key: "U02", unit: "U02", m: T }], bounds: [[0,0,0],[3,1,1]], joints: [] });
const drawsAfterModel = calls.drawArrays;
for (const name of ["front", "top", "side_right", "iso"]) v.setView(name);
v.setHighlight(["U02"]);
v.setInstances([{ key: "U01", m: I }, { key: "U02", m: T }]);
const hit = v.pick(10, 10);
v.resetView();
console.log(JSON.stringify({ draws: drawsAfterModel, total: calls.drawArrays, pick: hit && hit.key,
  dist: v.dist, yaw: v.yaw, units: Object.keys(v.meshes).length, colors: Object.values(v.meshes).map((m) => m.color) }));
