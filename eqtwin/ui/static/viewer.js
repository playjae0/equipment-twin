// eqtwin 3D 뷰어: 외부 라이브러리 없는 WebGL1 (사내 PC 오프라인 대비, D-058).
// 서버가 유닛별 mesh(국소 좌표)와 인스턴스별 world 행렬(행 우선 4x4)을 준다. Z가 위.
"use strict";

const M4 = {
  ident() { return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; },
  // 열 우선(column-major) 곱: out = a * b
  mul(a, b) {
    const o = new Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
      o[c * 4 + r] = s;
    }
    return o;
  },
  fromRowMajor(m) {
    const o = new Array(16);
    for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) o[c * 4 + r] = m[r * 4 + c];
    return o;
  },
  perspective(fovy, aspect, near, far) {
    const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
    return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
  },
  lookAt(eye, at, up) {
    const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    const norm = (v) => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
    const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const z = norm(sub(eye, at)), x = norm(cross(up, z)), y = cross(z, x);
    return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
  },
};

const CLASS_COLORS = {
  frame: [0.62, 0.66, 0.72], conveyor: [0.45, 0.62, 0.45], linear_axis: [0.40, 0.55, 0.85],
  rotary_axis: [0.55, 0.45, 0.85], gripper: [0.85, 0.70, 0.30], station: [0.55, 0.75, 0.80],
  cover: [0.78, 0.78, 0.78], cabinet: [0.60, 0.60, 0.55], other: [0.70, 0.70, 0.70],
};
const HL_COLOR = [0.95, 0.40, 0.15];

const VS = `
attribute vec3 aPos; attribute vec3 aNrm;
uniform mat4 uProj; uniform mat4 uView; uniform mat4 uModel;
varying vec3 vN;
void main() { vN = (uModel * vec4(aNrm, 0.0)).xyz; gl_Position = uProj * uView * uModel * vec4(aPos, 1.0); }`;
const FS = `
precision mediump float;
uniform vec3 uColor; uniform float uFlat;
varying vec3 vN;
void main() {
  if (uFlat > 0.5) { gl_FragColor = vec4(uColor, 1.0); return; }
  vec3 n = normalize(vN);
  float l = 0.35 + 0.5 * max(dot(n, normalize(vec3(0.4, -0.6, 0.8))), 0.0) + 0.2 * max(dot(n, normalize(vec3(-0.5, 0.4, 0.3))), 0.0);
  gl_FragColor = vec4(uColor * l, 1.0);
}`;

class Viewer {
  constructor(canvas) {
    this.canvas = canvas;
    const gl = canvas.getContext("webgl", { antialias: true, preserveDrawingBuffer: true });
    if (!gl) throw new Error("이 브라우저는 WebGL을 지원하지 않습니다");
    this.gl = gl;
    this.prog = this._program(VS, FS);
    this.loc = {
      aPos: gl.getAttribLocation(this.prog, "aPos"), aNrm: gl.getAttribLocation(this.prog, "aNrm"),
      uProj: gl.getUniformLocation(this.prog, "uProj"), uView: gl.getUniformLocation(this.prog, "uView"),
      uModel: gl.getUniformLocation(this.prog, "uModel"), uColor: gl.getUniformLocation(this.prog, "uColor"),
      uFlat: gl.getUniformLocation(this.prog, "uFlat"),
    };
    this.meshes = {};          // unit id → {pos, nrm, n, cls}
    this.inst = [];            // {key, unit, m(열 우선)}
    this.highlight = new Set();
    this.yaw = -0.9; this.pitch = 0.45; this.dist = 1000; this.target = [0, 0, 0]; this.span = 1000;
    this.onPick = null;
    this._fbo = null;
    this._bind();
    this.resize();
  }

  _program(vs, fs) {
    const gl = this.gl;
    const sh = (type, src) => {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    return p;
  }

  setModel(model) {
    const gl = this.gl;
    for (const k in this.meshes) { gl.deleteBuffer(this.meshes[k].pos); gl.deleteBuffer(this.meshes[k].nrm); }
    this.meshes = {};
    for (const uid in model.meshes) {
      const src = model.meshes[uid], v = src.v, f = src.f;
      const pos = new Float32Array(f.length * 3), nrm = new Float32Array(f.length * 3);
      for (let t = 0; t < f.length; t += 3) {
        const a = f[t] * 3, b = f[t + 1] * 3, c = f[t + 2] * 3;
        const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2];
        const wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
        let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
        const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
        for (let i = 0; i < 3; i++) {
          const s = f[t + i] * 3, d = (t + i) * 3;
          pos[d] = v[s]; pos[d + 1] = v[s + 1]; pos[d + 2] = v[s + 2];
          nrm[d] = nx; nrm[d + 1] = ny; nrm[d + 2] = nz;
        }
      }
      const pb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, pb); gl.bufferData(gl.ARRAY_BUFFER, pos, gl.STATIC_DRAW);
      const nb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, nb); gl.bufferData(gl.ARRAY_BUFFER, nrm, gl.STATIC_DRAW);
      this.meshes[uid] = { pos: pb, nrm: nb, n: f.length, cls: src.class };
    }
    this.setInstances(model.instances);
    const lo = model.bounds[0], hi = model.bounds[1];
    this.target = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
    this.span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1);
    this.home = { target: this.target.slice(), dist: this.span * 1.7 };
    this.dist = this.home.dist;
    this.draw();
  }

  resetView() {
    if (!this.home) return;
    this.target = this.home.target.slice(); this.dist = this.home.dist; this.yaw = -0.9; this.pitch = 0.45;
    this.draw();
  }

  setInstances(list) {
    const byKey = {};
    for (const it of this.inst) byKey[it.key] = it;
    const out = [];
    for (const it of list) {
      const old = byKey[it.key];
      out.push({ key: it.key, unit: it.unit || (old && old.unit), m: M4.fromRowMajor(it.m) });
    }
    this.inst = out;
    this.draw();
  }

  setHighlight(units) { this.highlight = new Set(units || []); this.draw(); }

  resize() {
    const c = this.canvas, r = window.devicePixelRatio || 1;
    const w = Math.max(1, Math.floor(c.clientWidth * r)), h = Math.max(1, Math.floor(c.clientHeight * r));
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; this._fbo = null; }
    this.draw();
  }

  _matrices() {
    const c = this.canvas;
    const eye = [
      this.target[0] + this.dist * Math.cos(this.pitch) * Math.cos(this.yaw),
      this.target[1] + this.dist * Math.cos(this.pitch) * Math.sin(this.yaw),
      this.target[2] + this.dist * Math.sin(this.pitch),
    ];
    return {
      proj: M4.perspective(0.8, c.width / Math.max(c.height, 1), this.span * 0.005, this.span * 30),
      view: M4.lookAt(eye, this.target, [0, 0, 1]),
    };
  }

  _drawAll(pickMode) {
    const gl = this.gl, L = this.loc;
    gl.useProgram(this.prog);
    const { proj, view } = this._matrices();
    gl.uniformMatrix4fv(L.uProj, false, new Float32Array(proj));
    gl.uniformMatrix4fv(L.uView, false, new Float32Array(view));
    gl.uniform1f(L.uFlat, pickMode ? 1 : 0);
    gl.enable(gl.DEPTH_TEST);
    gl.enableVertexAttribArray(L.aPos);
    if (L.aNrm >= 0) gl.enableVertexAttribArray(L.aNrm);
    this.inst.forEach((it, i) => {
      const me = this.meshes[it.unit];
      if (!me) return;
      gl.bindBuffer(gl.ARRAY_BUFFER, me.pos); gl.vertexAttribPointer(L.aPos, 3, gl.FLOAT, false, 0, 0);
      if (L.aNrm >= 0) { gl.bindBuffer(gl.ARRAY_BUFFER, me.nrm); gl.vertexAttribPointer(L.aNrm, 3, gl.FLOAT, false, 0, 0); }
      gl.uniformMatrix4fv(L.uModel, false, new Float32Array(it.m));
      let col;
      if (pickMode) { const id = i + 1; col = [(id & 255) / 255, ((id >> 8) & 255) / 255, ((id >> 16) & 255) / 255]; }
      else col = this.highlight.has(it.unit) || this.highlight.has(it.key) ? HL_COLOR : (CLASS_COLORS[me.cls] || CLASS_COLORS.other);
      gl.uniform3fv(L.uColor, new Float32Array(col));
      gl.drawArrays(gl.TRIANGLES, 0, me.n);
    });
  }

  draw() {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0.95, 0.96, 0.97, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    this._drawAll(false);
  }

  pick(px, py) {
    const gl = this.gl, w = this.canvas.width, h = this.canvas.height;
    if (!this._fbo) {
      const fb = gl.createFramebuffer(), tex = gl.createTexture(), rb = gl.createRenderbuffer();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
      gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, w, h);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, rb);
      this._fbo = fb;
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, this._fbo);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    this._drawAll(true);
    const px8 = new Uint8Array(4);
    gl.readPixels(px, h - py - 1, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px8);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    this.draw();
    const id = px8[0] + (px8[1] << 8) + (px8[2] << 16);
    return id > 0 && id <= this.inst.length ? this.inst[id - 1] : null;
  }

  _bind() {
    const c = this.canvas;
    let drag = null;
    c.addEventListener("contextmenu", (e) => e.preventDefault());
    c.addEventListener("mousedown", (e) => { drag = { x: e.clientX, y: e.clientY, b: e.button, moved: false }; });
    window.addEventListener("mouseup", (e) => {
      if (drag && !drag.moved && drag.b === 0 && e.target === c && this.onPick) {
        const r = c.getBoundingClientRect(), s = (window.devicePixelRatio || 1);
        const hit = this.pick(Math.floor((e.clientX - r.left) * s), Math.floor((e.clientY - r.top) * s));
        this.onPick(hit);
      }
      drag = null;
    });
    window.addEventListener("mousemove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
      drag.x = e.clientX; drag.y = e.clientY;
      if (drag.b === 0) {
        this.yaw -= dx * 0.01;
        this.pitch = Math.max(-1.5, Math.min(1.5, this.pitch + dy * 0.01));
      } else {
        const k = this.dist * 0.0015;
        const sx = -Math.sin(this.yaw), sy = Math.cos(this.yaw);
        this.target[0] -= (dx * sx) * k; this.target[1] -= (dx * sy) * k; this.target[2] += dy * k;
      }
      this.draw();
    });
    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.dist *= e.deltaY > 0 ? 1.12 : 1 / 1.12;
      this.draw();
    }, { passive: false });
    window.addEventListener("resize", () => this.resize());
  }
}

if (typeof window !== "undefined") window.Viewer = Viewer;
if (typeof module !== "undefined") module.exports = { Viewer, M4 };
