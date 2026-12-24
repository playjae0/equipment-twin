// eqtwin 3D 뷰어(view-2.0): 외부 라이브러리 없는 WebGL1 (사내 PC 오프라인 대비, D-058).
// 서버가 유닛별 mesh(국소 좌표)와 인스턴스별 world 행렬(행 우선 4x4)을 준다. Z가 위.
// R16: 불투명 면 + 반구 조명, 유닛별 색, 꺾인 모서리 선, 곡면 부드러운 법선, 바닥 격자·그림자,
//      선택 강조(나머지는 옅게), 시점 단추(등각·정면·평면·측면), 화면에 맞추기.
// 같은 규칙의 소프트웨어 렌더러: eqtwin/geom/raster.py (캡처·보고서용).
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
  // 바닥(z = g)으로 수직 투영하는 행렬(그림자)
  flatten(g) { return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, g, 1]; },
};

// 유닛 색(raster.py UNIT_PALETTE와 같은 값). 명세 유닛 순서대로
const UNIT_PALETTE = [
  [0.36, 0.55, 0.78], [0.86, 0.60, 0.30], [0.42, 0.68, 0.48], [0.74, 0.44, 0.44], [0.58, 0.50, 0.76],
  [0.40, 0.68, 0.72], [0.80, 0.72, 0.38], [0.62, 0.62, 0.66], [0.50, 0.62, 0.40], [0.76, 0.52, 0.64],
  [0.46, 0.58, 0.64], [0.70, 0.58, 0.46],
];
const HL_COLOR = [0.96, 0.45, 0.12];
const EDGE_COLOR = [0.16, 0.18, 0.22];
const GROUND_COLOR = [0.88, 0.89, 0.90];
const GRID_COLOR = [0.74, 0.76, 0.79];
const SHADOW_COLOR = [0.70, 0.71, 0.72];
const DIM_TO = [0.92, 0.93, 0.95];
const CREASE_DEG = 30;
const FOV = 0.8;
const VIEWS = { iso: [-0.9, 0.45], front: [-Math.PI / 2, 0.0], top: [-Math.PI / 2, Math.PI / 2 - 1e-3], side_right: [0.0, 0.0] };

function unitColor(i) { return UNIT_PALETTE[((i % UNIT_PALETTE.length) + UNIT_PALETTE.length) % UNIT_PALETTE.length]; }
function mix(a, b, t) { return [a[0] * (1 - t) + b[0] * t, a[1] * (1 - t) + b[1] * t, a[2] * (1 - t) + b[2] * t]; }

// mesh(v 평탄 배열, f 평탄 배열) → 그리기용 배열. 면마다 꼭짓점을 따로 두고(평면 음영),
// 꺾임 각 crease 안의 이웃 면끼리는 법선을 평균(원통·회전체는 부드럽게). edges = 꺾인 모서리·열린 모서리 선.
function buildGeometry(v, f, creaseDeg) {
  const cosC = Math.cos(((creaseDeg === undefined ? CREASE_DEG : creaseDeg) * Math.PI) / 180);
  const nf = f.length / 3;
  const fn = new Float64Array(nf * 3), area = new Float64Array(nf);
  // 같은 위치 꼭짓점을 하나로
  const key = (i) => `${Math.round(v[i * 3] * 1e4)},${Math.round(v[i * 3 + 1] * 1e4)},${Math.round(v[i * 3 + 2] * 1e4)}`;
  const vid = new Map(), canon = new Int32Array(v.length / 3);
  for (let i = 0; i < v.length / 3; i++) {
    const k = key(i);
    if (!vid.has(k)) vid.set(k, vid.size);
    canon[i] = vid.get(k);
  }
  const vf = Array.from({ length: vid.size }, () => []);
  for (let t = 0; t < nf; t++) {
    const a = f[t * 3] * 3, b = f[t * 3 + 1] * 3, c = f[t * 3 + 2] * 3;
    const ux = v[b] - v[a], uy = v[b + 1] - v[a + 1], uz = v[b + 2] - v[a + 2];
    const wx = v[c] - v[a], wy = v[c + 1] - v[a + 1], wz = v[c + 2] - v[a + 2];
    let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
    const l = Math.hypot(nx, ny, nz);
    area[t] = l / 2;
    const s = l || 1;
    fn[t * 3] = nx / s; fn[t * 3 + 1] = ny / s; fn[t * 3 + 2] = nz / s;
    for (let i = 0; i < 3; i++) vf[canon[f[t * 3 + i]]].push(t);
  }
  const dotF = (p, q) => fn[p * 3] * fn[q * 3] + fn[p * 3 + 1] * fn[q * 3 + 1] + fn[p * 3 + 2] * fn[q * 3 + 2];
  const pos = new Float32Array(nf * 9), nrm = new Float32Array(nf * 9);
  for (let t = 0; t < nf; t++) {
    for (let i = 0; i < 3; i++) {
      const s = f[t * 3 + i] * 3, d = (t * 3 + i) * 3;
      pos[d] = v[s]; pos[d + 1] = v[s + 1]; pos[d + 2] = v[s + 2];
      let x = 0, y = 0, z = 0;
      for (const g of vf[canon[f[t * 3 + i]]]) {
        if (g !== t && dotF(t, g) < cosC) continue;
        const w = area[g] + 1e-12;
        x += fn[g * 3] * w; y += fn[g * 3 + 1] * w; z += fn[g * 3 + 2] * w;
      }
      const l = Math.hypot(x, y, z) || 1;
      nrm[d] = x / l; nrm[d + 1] = y / l; nrm[d + 2] = z / l;
    }
  }
  // 모서리: 같은 위치 꼭짓점 쌍 → 면 목록
  const em = new Map();
  for (let t = 0; t < nf; t++) {
    for (let i = 0; i < 3; i++) {
      const a = f[t * 3 + i], b = f[t * 3 + ((i + 1) % 3)];
      const ca = canon[a], cb = canon[b];
      if (ca === cb) continue;
      const k = ca < cb ? `${ca}_${cb}` : `${cb}_${ca}`;
      const e = em.get(k);
      if (e) e.faces.push(t); else em.set(k, { a, b, faces: [t] });
    }
  }
  const ev = [];
  for (const e of em.values()) {
    let sharp = e.faces.length !== 2;
    if (!sharp) sharp = dotF(e.faces[0], e.faces[1]) < cosC;
    if (!sharp) continue;
    ev.push(v[e.a * 3], v[e.a * 3 + 1], v[e.a * 3 + 2], v[e.b * 3], v[e.b * 3 + 1], v[e.b * 3 + 2]);
  }
  return { pos, nrm, edges: new Float32Array(ev), n: nf * 3, ne: ev.length / 3 };
}

// 바닥 격자 간격: 1·2·5 × 10^n
function niceStep(x) {
  const e = Math.pow(10, Math.floor(Math.log10(Math.max(x, 1e-9))));
  for (const m of [1, 2, 5, 10]) if (m * e >= x) return m * e;
  return 10 * e;
}

// 경계 상자 → 바닥 판(삼각형 2개)과 격자선
function groundGeometry(lo, hi) {
  const span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1);
  const cx = (lo[0] + hi[0]) / 2, cy = (lo[1] + hi[1]) / 2, half = span * 0.9, step = niceStep(span / 8);
  const x0 = Math.floor((cx - half) / step) * step, x1 = Math.ceil((cx + half) / step) * step;
  const y0 = Math.floor((cy - half) / step) * step, y1 = Math.ceil((cy + half) / step) * step;
  const g = lo[2] - span * 2e-3;
  const plane = new Float32Array([x0, y0, g, x1, y0, g, x1, y1, g, x0, y0, g, x1, y1, g, x0, y1, g]);
  const ln = [];
  for (let x = x0; x <= x1 + step / 2; x += step) ln.push(x, y0, g, x, y1, g);
  for (let y = y0; y <= y1 + step / 2; y += step) ln.push(x0, y, g, x1, y, g);
  return { plane, lines: new Float32Array(ln), z: lo[2] - span * 1e-3, step };
}

// 경계 구가 화면에 맞는 거리
function fitDist(lo, hi, aspect, margin) {
  const r = 0.5 * Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1;
  const hv = FOV / 2, hh = Math.atan(Math.tan(hv) * aspect);
  return (r * (margin || 1.08)) / Math.sin(Math.min(hv, hh));
}

const VS = `
attribute vec3 aPos; attribute vec3 aNrm;
uniform mat4 uProj; uniform mat4 uView; uniform mat4 uModel;
varying vec3 vN; varying vec3 vW;
void main() {
  vec4 w = uModel * vec4(aPos, 1.0);
  vN = (uModel * vec4(aNrm, 0.0)).xyz; vW = w.xyz;
  gl_Position = uProj * uView * w;
}`;
const FS = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
uniform vec3 uColor; uniform float uFlat; uniform float uAlpha;
uniform float uClipOn; uniform vec4 uClip;   // 단면: dot(위치, uClip.xyz) > uClip.w 인 쪽을 지운다
varying vec3 vN; varying vec3 vW;
void main() {
  if (uClipOn > 0.5 && dot(vW, uClip.xyz) > uClip.w) discard;
  if (uFlat > 0.5) { gl_FragColor = vec4(uColor, uAlpha); return; }
  // 잘린 곳으로 보이는 안쪽 면은 단면 색으로 채운다(닫힌 솔리드라 잘린 면이 비어 보이지 않음)
  if (uClipOn > 0.5 && !gl_FrontFacing) { gl_FragColor = vec4(uColor * 0.62 + vec3(0.12), uAlpha); return; }
  vec3 n = normalize(vN);
  if (!gl_FrontFacing) n = -n;
  float hemi = 0.5 + 0.5 * n.z;
  float l = 0.30 + 0.16 * hemi + 0.48 * max(dot(n, normalize(vec3(0.4, -0.6, 0.8))), 0.0)
          + 0.16 * max(dot(n, normalize(vec3(-0.5, 0.4, 0.3))), 0.0);
  gl_FragColor = vec4(min(uColor * l, vec3(1.0)), uAlpha);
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
      uAlpha: gl.getUniformLocation(this.prog, "uAlpha"), uClipOn: gl.getUniformLocation(this.prog, "uClipOn"),
      uClip: gl.getUniformLocation(this.prog, "uClip"),
    };
    this.alpha = 1;            // 불투명도(면·모서리)
    this.section = null;       // {axis: 0|1|2, f: 범위 안 위치 0~1, s: ±1(남기는 쪽)}
    this.meshes = {};          // unit id → {pos, nrm, n, edges, ne, color}
    this.inst = [];            // {key, unit, m(열 우선)}
    this.ground = null;
    this.highlight = new Set();
    this.colors = {};          // 인스턴스 key → [r,g,b] (트윈 상태 색). 없으면 유닛 색
    this.yaw = VIEWS.iso[0]; this.pitch = VIEWS.iso[1]; this.dist = 1000; this.target = [0, 0, 0]; this.span = 1000;
    this.lo = [0, 0, 0]; this.hi = [1, 1, 1];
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

  _buf(arr) {
    const gl = this.gl, b = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, arr, gl.STATIC_DRAW);
    return b;
  }

  setModel(model) {
    const gl = this.gl;
    for (const k in this.meshes) for (const b of ["pos", "nrm", "edges"]) if (this.meshes[k][b]) gl.deleteBuffer(this.meshes[k][b]);
    this.meshes = {};
    let i = 0;
    for (const uid in model.meshes) {
      const src = model.meshes[uid];
      const g = buildGeometry(src.v, src.f);
      const ci = src.color_index !== undefined ? src.color_index : i;
      this.meshes[uid] = {
        pos: this._buf(g.pos), nrm: this._buf(g.nrm), n: g.n,
        edges: g.ne ? this._buf(g.edges) : null, ne: g.ne, color: unitColor(ci), cls: src.class,
      };
      i++;
    }
    this.setInstances(model.instances);
    this.lo = model.bounds[0]; this.hi = model.bounds[1];
    const gg = groundGeometry(this.lo, this.hi);
    if (this.ground) { gl.deleteBuffer(this.ground.plane); gl.deleteBuffer(this.ground.lines); }
    this.ground = { plane: this._buf(gg.plane), lines: this._buf(gg.lines), nl: gg.lines.length / 3, z: gg.z };
    this.span = Math.max(this.hi[0] - this.lo[0], this.hi[1] - this.lo[1], this.hi[2] - this.lo[2], 1);
    this.setView("iso");
  }

  // 시점: iso(등각) · front(정면) · top(평면) · side_right(측면). 화면에 맞춘다
  setView(name) {
    const v = VIEWS[name] || VIEWS.iso;
    this.yaw = v[0]; this.pitch = v[1];
    this.target = [(this.lo[0] + this.hi[0]) / 2, (this.lo[1] + this.hi[1]) / 2, (this.lo[2] + this.hi[2]) / 2];
    const c = this.canvas;
    this.dist = fitDist(this.lo, this.hi, c.width / Math.max(c.height, 1));
    this.home = { target: this.target.slice(), dist: this.dist };
    this.draw();
  }

  resetView() { this.setView("iso"); }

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

  // 불투명도 0.1~1(1 = 불투명)
  setOpacity(a) { this.alpha = Math.max(0.1, Math.min(1, Number(a) || 1)); this.draw(); }

  // 단면: axis "x"|"y"|"z"(없으면 끔), frac = 외곽 범위에서 자르는 위치 0~1, flip = 남기는 쪽 바꿈
  setSection(axis, frac, flip) {
    const i = { x: 0, y: 1, z: 2 }[axis];
    if (i === undefined) this.section = null;
    else {
      const f = Math.max(0, Math.min(1, Number(frac)));
      this.section = { axis: i, f, s: flip ? -1 : 1 };   // 위치는 그릴 때 지금 장면 범위로 계산
    }
    this.draw();
  }

  // 지금 보이는 3D를 PNG data URL로(preserveDrawingBuffer라 다시 그린 뒤 바로 읽음)
  capture() { this.draw(); return this.canvas.toDataURL("image/png"); }

  _clip(on) {
    const gl = this.gl, L = this.loc, sc = this.section;
    gl.uniform1f(L.uClipOn, on && sc ? 1 : 0);
    if (on && sc) {
      const n = [0, 0, 0]; n[sc.axis] = sc.s;
      const d = this.lo[sc.axis] + sc.f * (this.hi[sc.axis] - this.lo[sc.axis]);
      gl.uniform4fv(L.uClip, new Float32Array([n[0], n[1], n[2], sc.s * d]));
    }
  }

  // 트윈 상태 색: {key: [r,g,b] 0~1}. 빈 객체면 원래 색
  setColors(map) { this.colors = map || {}; this.draw(); }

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
    const up = Math.abs(Math.sin(this.pitch)) > 0.999 ? [Math.cos(this.yaw + Math.PI), Math.sin(this.yaw + Math.PI), 0] : [0, 0, 1];
    return {
      proj: M4.perspective(FOV, c.width / Math.max(c.height, 1), this.dist * 0.01, this.dist * 30),
      view: M4.lookAt(eye, this.target, up),
    };
  }

  _attr(posBuf, nrmBuf) {
    const gl = this.gl, L = this.loc;
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf); gl.vertexAttribPointer(L.aPos, 3, gl.FLOAT, false, 0, 0);
    if (L.aNrm >= 0) {
      if (nrmBuf) { gl.enableVertexAttribArray(L.aNrm); gl.bindBuffer(gl.ARRAY_BUFFER, nrmBuf); gl.vertexAttribPointer(L.aNrm, 3, gl.FLOAT, false, 0, 0); }
      else { gl.disableVertexAttribArray(L.aNrm); gl.vertexAttrib3f(L.aNrm, 0, 0, 1); }
    }
  }

  _drawAll(pickMode) {
    const gl = this.gl, L = this.loc;
    gl.useProgram(this.prog);
    const { proj, view } = this._matrices();
    gl.uniformMatrix4fv(L.uProj, false, new Float32Array(proj));
    gl.uniformMatrix4fv(L.uView, false, new Float32Array(view));
    gl.enableVertexAttribArray(L.aPos);
    const anyHl = this.highlight.size > 0;
    const isHl = (it) => this.highlight.has(it.unit) || this.highlight.has(it.key);
    // 1) 바닥 판·격자·그림자(깊이 검사 없이 먼저: 설비보다 항상 아래)
    gl.uniform1f(L.uAlpha, 1);
    this._clip(false);
    if (!pickMode && this.ground) {
      gl.disable(gl.DEPTH_TEST);
      gl.uniform1f(L.uFlat, 1);
      gl.uniformMatrix4fv(L.uModel, false, new Float32Array(M4.ident()));
      this._attr(this.ground.plane, null);
      gl.uniform3fv(L.uColor, new Float32Array(GROUND_COLOR));
      gl.drawArrays(gl.TRIANGLES, 0, 6);
      this._attr(this.ground.lines, null);
      gl.uniform3fv(L.uColor, new Float32Array(GRID_COLOR));
      gl.drawArrays(gl.LINES, 0, this.ground.nl);
      gl.uniform3fv(L.uColor, new Float32Array(SHADOW_COLOR));
      const flat = M4.flatten(this.ground.z);
      for (const it of this.inst) {
        const me = this.meshes[it.unit];
        if (!me) continue;
        this._attr(me.pos, null);
        gl.uniformMatrix4fv(L.uModel, false, new Float32Array(M4.mul(flat, it.m)));
        gl.drawArrays(gl.TRIANGLES, 0, me.n);
      }
    }
    // 2) 유닛 면(모서리 선이 묻히지 않게 면을 조금 뒤로)
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1.0, 1.0);
    gl.uniform1f(L.uFlat, pickMode ? 1 : 0);
    this._clip(true);
    const see = !pickMode && this.alpha < 0.999;   // 비쳐 보기: 섞어 그리고 깊이는 쓰지 않음
    gl.uniform1f(L.uAlpha, pickMode ? 1 : this.alpha);
    if (see) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); }
    this.inst.forEach((it, i) => {
      const me = this.meshes[it.unit];
      if (!me) return;
      this._attr(me.pos, me.nrm);
      gl.uniformMatrix4fv(L.uModel, false, new Float32Array(it.m));
      let col;
      if (pickMode) { const id = i + 1; col = [(id & 255) / 255, ((id >> 8) & 255) / 255, ((id >> 16) & 255) / 255]; }
      else if (isHl(it)) col = HL_COLOR;
      else {
        const base = this.colors[it.key] || me.color;
        col = anyHl ? mix(base, DIM_TO, 0.55) : base;
      }
      gl.uniform3fv(L.uColor, new Float32Array(col));
      gl.drawArrays(gl.TRIANGLES, 0, me.n);
    });
    gl.disable(gl.POLYGON_OFFSET_FILL);
    if (see) gl.depthMask(true);
    // 3) 꺾인 모서리 선
    if (!pickMode) {
      gl.uniform1f(L.uFlat, 1);
      for (const it of this.inst) {
        const me = this.meshes[it.unit];
        if (!me || !me.edges) continue;
        this._attr(me.edges, null);
        gl.uniformMatrix4fv(L.uModel, false, new Float32Array(it.m));
        gl.uniform3fv(L.uColor, new Float32Array(!anyHl || isHl(it) ? EDGE_COLOR : mix(EDGE_COLOR, DIM_TO, 0.6)));
        gl.drawArrays(gl.LINES, 0, me.ne);
      }
    }
    if (see) gl.disable(gl.BLEND);
  }

  _bg() {
    // 바탕색은 화면 테마(CSS의 canvas 바탕)를 따른다. 읽지 못하면 밝은 회색
    try {
      const c = getComputedStyle(this.canvas).backgroundColor.match(/\d+(\.\d+)?/g).map(Number);
      if (c.length >= 3) return [c[0] / 255, c[1] / 255, c[2] / 255];
    } catch (e) { /* 시험 흉내 문맥 */ }
    return [0.90, 0.92, 0.95];
  }

  draw() {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    const bg = this._bg();
    gl.clearColor(bg[0], bg[1], bg[2], 1);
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
        this.pitch = Math.max(-1.55, Math.min(1.55, this.pitch + dy * 0.01));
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
    c.addEventListener("dblclick", () => this.setView("iso"));
    window.addEventListener("resize", () => this.resize());
  }
}

if (typeof window !== "undefined") window.Viewer = Viewer;
if (typeof module !== "undefined") {
  module.exports = { Viewer, M4, buildGeometry, groundGeometry, fitDist, niceStep, unitColor, UNIT_PALETTE, VIEWS };
}
