// R45: 공용 3D 도구 줄(view3d_tools.js)을 viewer.js(가짜 WebGL)에 붙여 단추·조절 칸이 뷰어 상태를 바꾸는지 본다.
// 실제 화면(단면 채움 색, 비쳐 보기, PNG 내용)은 사내 브라우저 확인 항목.
"use strict";
const path = require("path");
const { Elem, makeDocument } = require("./dom_stub.js");
const calls = {}, uni = {};
const gl = new Proxy({}, {
  get(_, k) {
    if (k === "getShaderParameter" || k === "getProgramParameter") return () => true;
    if (k === "getAttribLocation") return (p, n) => (n === "aPos" ? 0 : 1);
    if (k === "getUniformLocation") return (p, n) => n;
    if (k === "uniform1f" || k === "uniform4fv") return (loc, v) => { uni[loc] = Array.from(v.length ? v : [v]); };
    if (k === "readPixels") return (x, y, w, h, f, t, out) => { out[0] = 1; out[1] = 0; out[2] = 0; out[3] = 255; };
    if (typeof k === "string" && /^[A-Z_0-9]+$/.test(k)) return k;
    return (...a) => { calls[k] = (calls[k] || 0) + 1; return { k }; };
  },
});
const static_ = path.resolve(process.argv[2]);
global.document = makeDocument(path.join(static_, "index.html"));
global.window = { devicePixelRatio: 1, addEventListener: () => {} };
const canvas = { clientWidth: 400, clientHeight: 300, width: 0, height: 0, getContext: () => gl,
  addEventListener: () => {}, getBoundingClientRect: () => ({ left: 0, top: 0 }), toDataURL: (t) => "data:" + t + ";base64,AA" };
const { Viewer } = require(path.join(static_, "viewer.js"));
const { attach3dTools } = require(path.join(static_, "view3d_tools.js"));
const v = new Viewer(canvas);
const box = { v: [0,0,0,1,0,0,1,1,0,0,1,0,0,0,1,1,0,1,1,1,1,0,1,1],
  f: [0,2,1,0,3,2,4,5,6,4,6,7,0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7] };
v.setModel({ meshes: { U01: Object.assign({ color_index: 0 }, box) }, instances: [{ key: "U01", unit: "U01",
  m: [10,0,0,0, 0,20,0,0, 0,0,30,0, 0,0,0,1] }], bounds: [[0,0,0],[10,20,30]], joints: [] });
const head = new Elem("div", document);
const t = attach3dTools(head, v, "t");
const out = { buttons: t.box.children.filter((c) => c.tagName === "BUTTON").length };
t.opacityBtn.click(); out.opPopOpen = !t.opacity.parentNode.classList.contains("hidden");
t.opacity.value = "40"; t.opacity.oninput(); out.alpha = v.alpha; out.blend = (calls.enable || 0) > 0;
t.sectionBtn.click(); t.axis.value = "z"; t.axis.onchange(); t.pos.value = "25"; t.pos.oninput();
out.section = v.section; out.clipOn = uni.uClipOn && uni.uClipOn[0]; out.clip = uni.uClip;
t.flip.click(); out.flipClip = uni.uClip;
t.axis.value = ""; t.axis.onchange(); out.off = v.section;
let dl = null; global.document.body.appendChild = (a) => { dl = a; return a; };
t.capture.click(); out.png = dl && dl.href; out.name = dl && /^t_\d{8}_\d{6}\.png$/.test(dl.download);
console.log(JSON.stringify(out));
