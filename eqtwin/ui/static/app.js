// eqtwin 작업대 화면 로직. 서버(eqtwin/ui/app.py)의 /api/* 를 부른다. 계산은 모두 서버가 하고 화면은 그리기와 입력만.
"use strict";

const $ = (id) => document.getElementById(id);
const S = {
  state: null, stem: null, info: null, regions: [], kinds: [], sel: -1, dirty: false,
  job: null, timer: null, model: null, viewer: null, drag: null, lastUpload: null,
};
const KIND_TEXT = { view: "뷰", part: "부품", iso: "등각도", section: "단면도", detail: "상세도", table: "부품표", title: "표제란", other: "기타" };
const FILE_TEXT = { "model.step": "STEP", "model.glb": "glb", "s0.json": "도면 요약", "run.json": "실행 기록", "regions.json": "영역", "calls.jsonl": "LLM 호출" };

// ---- 공통 --------------------------------------------------------------------------
async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) {
    const msg = (data && (data.error || data.detail)) || `${r.status} ${r.statusText}`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}
function status(msg, err) { const f = $("status"); f.textContent = msg || ""; f.className = err ? "err" : ""; }
function failed() { return $("status").className === "err"; }
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) {
    if (k === "class") e.className = attrs[k]; else if (k.startsWith("on")) e[k] = attrs[k]; else e.setAttribute(k, attrs[k]);
  }
  if (text !== undefined) e.textContent = text;
  return e;
}
function svgEl(tag, attrs, text) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  if (text !== undefined) e.textContent = text;
  return e;
}
async function guard(label, fn) {
  status(label + " …");
  try { const m = await fn(); status(typeof m === "string" ? m : label + " 완료"); return true; }
  catch (e) { status(label + " 실패: " + e.message, true); return false; }
}
const q = (o) => Object.keys(o).map((k) => `${k}=${encodeURIComponent(o[k])}`).join("&");

// ---- 폴더 -------------------------------------------------------------------------
async function loadFolders() {
  const d = await api("GET", "/api/folders");
  const sel = $("folderSel");
  sel.innerHTML = "";
  sel.appendChild(el("option", { value: "" }, `폴더 목록 (${d.folders.length}개, 기준 ${d.root})`));
  for (const f of d.folders) {
    const tag = f.source === "upload" ? "올림: " : "";
    sel.appendChild(el("option", { value: f.path }, `${tag}${f.name} · DXF ${f.dxf}${f.dwg ? ` · DWG ${f.dwg}` : ""}`));
  }
  sel.onchange = () => { if (sel.value) $("folderPath").value = sel.value; };
  if (d.note) status(d.note);
  return d;
}

async function openFolder(path) {
  path = (path || $("folderPath").value || "").trim();
  if (!path) { status("설비 폴더 경로가 비었습니다", true); return false; }
  return guard("폴더 열기", async () => {
    S.state = await api("POST", "/api/open", { path });
    S.stem = null; S.job = null; S.regions = []; S.sel = -1;
    renderState();
    const ds = S.state.drawings;
    const c = S.state.convert;
    if (c && c.failed && c.failed.length) throw new Error(c.message);
    if (!ds.length) throw new Error("도면(DXF)이 없음");
    await selectDrawing(ds[0].stem);
    return `폴더 열기 완료: 도면 ${ds.length}장${c ? ` (DWG ${c.total}개 중 ${c.ok}개 변환)` : ""}`;
  });
}

function renderState() {
  const st = S.state || {};
  $("ver").textContent = st.version ? "v" + st.version : "";
  $("summary").textContent = st.opened ? `${st.src} · 도면 ${st.drawings.length}장` : $("summary").textContent;
  const box = $("drawList");
  box.innerHTML = "";
  for (const d of st.drawings || []) {
    const r = el("div", { class: "row" + (d.stem === S.stem ? " on" : ""), onclick: () => selectDrawing(d.stem) }, d.file);
    if (d.regions) r.appendChild(el("span", { class: "badge" }, "영역"));
    if (d.model) r.appendChild(el("span", { class: "badge" }, "3D"));
    if (d.answer) r.appendChild(el("span", { class: "badge" }, "정답"));
    box.appendChild(r);
  }
}

// ---- 도면 그림·영역 -----------------------------------------------------------------
async function selectDrawing(stem) {
  S.stem = stem; S.sel = -1; S.dirty = false;
  renderState();
  $("sheetName").textContent = stem;
  S.info = await api("GET", `/api/sheet/info?${q({ stem })}`);
  const r = await api("GET", `/api/regions?${q({ stem })}`);
  S.regions = r.regions; S.kinds = r.kinds;
  renderKinds();
  drawSheet();
  renderRegions();
  await refreshRun();
  await refreshModel();
  await refreshParts();
}

function renderKinds() {
  const sel = $("regionKind");
  if (sel.children.length) return;
  for (const k of S.kinds) sel.appendChild(el("option", { value: k }, KIND_TEXT[k] || k));
}

// 그림 좌표: SVG viewBox = 도면 좌표(y는 뒤집어 -y). 상자는 도면 좌표 [x0, y0, x1, y1]로 저장한다.
function drawSheet() {
  const svg = $("sheet");
  svg.innerHTML = "";
  if (!S.info) return;
  const [x0, y0, x1, y1] = S.info.extent;
  svg.setAttribute("viewBox", `${x0} ${-y1} ${x1 - x0} ${y1 - y0}`);
  svg.appendChild(svgEl("image", { href: `/api/sheet.png?${q({ stem: S.stem, px: S.info.px })}`, x: x0, y: -y1,
    width: x1 - x0, height: y1 - y0, preserveAspectRatio: "none" }));
  S.regions.forEach((g, i) => {
    const [a, b, c, d] = g.box;
    svg.appendChild(svgEl("rect", { class: "box" + (i === S.sel ? " on" : ""), x: a, y: -d, width: c - a, height: d - b }));
    svg.appendChild(svgEl("text", { x: a, y: -d - (y1 - y0) * 0.004 }, `${i + 1} ${KIND_TEXT[g.kind] || g.kind}${g.label ? " " + g.label : ""}`));
  });
}

function svgPoint(evt) {
  const svg = $("sheet");
  if (svg.createSVGPoint && svg.getScreenCTM) {
    const p = svg.createSVGPoint(); p.x = evt.clientX; p.y = evt.clientY;
    const t = p.matrixTransform(svg.getScreenCTM().inverse());
    return [t.x, -t.y];
  }
  return [evt.clientX, -evt.clientY];
}

function addRegion(box, kind) {
  const [a, b, c, d] = box;
  const nb = [Math.min(a, c), Math.min(b, d), Math.max(a, c), Math.max(b, d)];
  S.regions.push({ box: nb.map((v) => Math.round(v * 1000) / 1000), kind: kind || $("regionKind").value || "view", label: "", part: "" });
  S.sel = S.regions.length - 1; S.dirty = true;
  drawSheet(); renderRegions();
}
function editRegion(i, key, value) { S.regions[i][key] = value; S.dirty = true; drawSheet(); renderRegions(); }
function removeRegion(i) { S.regions.splice(i, 1); S.sel = -1; S.dirty = true; drawSheet(); renderRegions(); }

function renderRegions() {
  const box = $("regionList");
  box.innerHTML = "";
  S.regions.forEach((g, i) => {
    const row = el("div", { class: "reg" + (i === S.sel ? " on" : "") });
    row.appendChild(el("span", { onclick: () => { S.sel = i; drawSheet(); renderRegions(); } }, String(i + 1)));
    const k = el("select", { onchange: (e) => editRegion(i, "kind", e.target.value) });
    for (const kk of S.kinds) { const o = el("option", { value: kk }, KIND_TEXT[kk] || kk); if (kk === g.kind) o.setAttribute("selected", ""); k.appendChild(o); }
    k.value = g.kind;
    row.appendChild(k);
    const lab = el("input", { placeholder: "이름", value: g.label, onchange: (e) => editRegion(i, "label", e.target.value) });
    const part = el("input", { placeholder: "부품", value: g.part, onchange: (e) => editRegion(i, "part", e.target.value) });
    row.appendChild(lab); row.appendChild(part);
    row.appendChild(el("button", { onclick: () => removeRegion(i) }, "지우기"));
    box.appendChild(row);
  });
  const m = $("regionMsg");
  m.textContent = S.dirty ? "저장하지 않은 영역 변경이 있습니다" : `영역 ${S.regions.length}개`;
  m.className = "msg " + (S.dirty ? "err" : "ok");
}

async function saveRegions() {
  if (!S.stem) return false;
  return guard("영역 저장", async () => {
    const r = await api("POST", "/api/regions", { stem: S.stem, regions: S.regions });
    S.regions = r.regions; S.dirty = false;
    drawSheet(); renderRegions();
    S.state = await api("GET", "/api/state"); renderState();
    return `영역 ${S.regions.length}개 저장`;
  });
}
async function clearRegions() { S.regions = []; S.sel = -1; S.dirty = true; drawSheet(); renderRegions(); }

function bindSheet() {
  const svg = $("sheet");
  svg.addEventListener("mousedown", (e) => { if (!S.info) return; S.drag = { a: svgPoint(e) }; });
  svg.addEventListener("mousemove", (e) => {
    if (!S.drag) return;
    const b = svgPoint(e);
    S.drag.b = b;
    let t = svg.querySelector ? svg.querySelector("rect.tmp") : null;
    if (!t) { t = svgEl("rect", { class: "tmp" }); svg.appendChild(t); }
    const [a0, a1] = S.drag.a;
    t.setAttribute("x", Math.min(a0, b[0])); t.setAttribute("y", -Math.max(a1, b[1]));
    t.setAttribute("width", Math.abs(b[0] - a0)); t.setAttribute("height", Math.abs(b[1] - a1));
  });
  window.addEventListener("mouseup", () => {
    const d = S.drag; S.drag = null;
    if (!d || !d.b || !S.info) { drawSheet(); return; }
    const [x0, y0, x1, y1] = S.info.extent;
    const min = Math.max(x1 - x0, y1 - y0) * 0.01;
    if (Math.abs(d.b[0] - d.a[0]) < min || Math.abs(d.b[1] - d.a[1]) < min) { drawSheet(); return; }
    addRegion([d.a[0], d.a[1], d.b[0], d.b[1]]);
  });
}

// ---- 실행·단계 ----------------------------------------------------------------------
async function runDrawing() {
  if (!S.stem) { status("도면을 고르세요", true); return false; }
  if (S.dirty && !(await saveRegions())) return false;
  const ok = await guard("실행 시작", async () => {
    S.job = await api("POST", "/api/run", { stem: S.stem });
    renderRun();
    return "실행 중: 단계가 끝날 때마다 오른쪽에 표시됩니다";
  });
  if (ok) pollLoop();
  return ok;
}

async function refreshRun() {
  if (!S.stem) return null;
  S.job = await api("GET", `/api/run/state?${q({ stem: S.stem })}`);
  renderRun();
  return S.job;
}

function pollLoop() {
  if (S.timer) clearTimeout(S.timer);
  const tick = async () => {
    try {
      const j = await refreshRun();
      if (j && j.status === "running") { S.timer = setTimeout(tick, 700); return; }
      S.timer = null;
      await afterRun();
    } catch (e) { status("실행 상태 읽기 실패: " + e.message, true); }
  };
  S.timer = setTimeout(tick, 300);
}

async function waitRun(maxTries) {
  for (let i = 0; i < (maxTries || 600); i++) {
    const j = await refreshRun();
    if (!j || j.status !== "running") { await afterRun(); return j; }
    await new Promise((r) => setTimeout(r, 200));
  }
  return S.job;
}

async function afterRun() {
  const j = S.job || {};
  S.state = await api("GET", "/api/state"); renderState();
  await refreshModel();
  await refreshParts();
  if (j.status === "ok") status(`실행 끝: ${(j.stages || []).length}단계 · ${j.sec}초`);
  else if (j.status === "fail") status(`실행 실패: ${j.error || ""}`, true);
}

function renderRun() {
  const j = S.job || { stages: [] };
  const box = $("stageList");
  box.innerHTML = "";
  for (const s of j.stages || []) {
    const r = el("div", { class: "st " + s.status }, s.name);
    r.appendChild(el("span", { class: "small" }, `${s.sec != null ? s.sec + "초" : ""}${s.note ? " · " + s.note : ""}`));
    box.appendChild(r);
  }
  $("runHead").textContent = j.status === "none" ? "아직 실행 안 함" : `${j.status}${j.sec != null ? " · " + j.sec + "초" : ""}`;
  renderDownloads();
}

function renderDownloads() {
  const box = $("downloads");
  box.innerHTML = "";
  if (!S.stem) return;
  for (const name of Object.keys(FILE_TEXT)) {
    box.appendChild(el("a", { href: `/api/file?${q({ stem: S.stem, name })}`, download: "" }, FILE_TEXT[name]));
  }
}

// ---- 부품 모델: 결과·겹쳐 보기·코드 고쳐 다시 돌리기 -------------------------------------------
async function refreshParts() {
  if (!S.stem) return [];
  let r = [];
  try { r = await api("GET", `/api/parts?${q({ stem: S.stem })}`); } catch (e) { r = []; }   // 부품 칸은 보조 표시
  S.parts = Array.isArray(r) ? r : [];
  const box = $("partList");
  box.innerHTML = "";
  for (const p of S.parts) {
    const v = p.verify || {};
    const txt = p.code ? `${p.part} ${p.code} · 점수 ${v.score} · 치수 ${v.dims_ok}/${v.dims_checked}` +
      (p.reasons && p.reasons.length ? " · " + p.reasons.join(",") : "") : `${p.part} 모델 없음`;
    const row = el("div", { class: "st " + (p.code === "MODEL_PASS" ? "ok" : p.code ? "fail" : "") }, txt);
    row.appendChild(el("button", { title: "도면 선과 모델 투영을 겹쳐 봅니다", onclick: () => showOverlay(p) }, "겹쳐 보기"));
    row.appendChild(el("button", { title: "모델 코드를 고쳐 LLM 없이 다시 돌립니다", onclick: () => showCode(p) }, "코드 고치기"));
    box.appendChild(row);
  }
  return S.parts;
}
function showOverlay(p) {
  const box = $("partDetail");
  box.innerHTML = "";
  for (const view of (p.views && p.views.length ? p.views : ["front"])) {
    box.appendChild(el("img", { class: "overlay", alt: view,
      src: `/api/overlay.svg?${q({ stem: S.stem, part: p.part, view })}&t=${Date.now()}` }));
  }
}
async function showCode(p) {
  const r = await api("GET", `/api/code?${q({ stem: S.stem, part: p.part })}`);
  const box = $("partDetail");
  box.innerHTML = "";
  const ta = el("textarea", { id: "codeText", rows: "16", cols: "60", spellcheck: "false" });
  ta.value = r.code || "import cadquery as cq\n\n\ndef build(dwg):\n    ...\n";
  box.appendChild(ta);
  box.appendChild(el("button", { id: "btnRerun", onclick: () => rerunCode(p.part, ta.value) }, "고친 코드로 다시 돌리기"));
}
async function rerunCode(part, code) {
  return guard("고친 코드 실행", async () => {
    const r = await api("POST", "/api/code", { stem: S.stem, part, code });
    await refreshParts();
    await refreshModel();
    const v = r.verify || {};
    return r.code === "MODEL_FAIL" ? `실행 실패: ${r.error || ""}` :
      `${part} ${r.code} (시도 ${r.attempt}) 점수 ${v.score} 치수 ${v.dims_ok}/${v.dims_checked}`;
  });
}

// ---- 3D -----------------------------------------------------------------------------
async function refreshModel() {
  if (!S.stem) return null;
  S.model = await api("GET", `/api/model?${q({ stem: S.stem })}`);
  if (S.viewer) { S.viewer.setModel(S.model); S.viewer.resetView(); }
  return S.model;
}
function setView(name) {
  if (S.viewer) S.viewer.setView(name);
  for (const b of document.querySelectorAll(".vbtn")) b.classList.toggle("on", b.dataset.view === name);
}

// ---- 끌어다 놓기·파일 올리기 -----------------------------------------------------------
// 설비 1대 = 도면이 바로 든 폴더 1개. 파일만 놓으면 그 파일들이 설비 1대, 폴더를 놓으면 도면이 든 폴더마다 1대.
const DRAW_EXT = /\.(dwg|dxf)$/i;

function groupFiles(items) {
  // items: [{file, rel}] rel = "폴더/하위/파일.dwg" 또는 "파일.dwg"
  const map = new Map(), skipped = [];
  for (const it of items) {
    const name = it.file.name;
    if (!DRAW_EXT.test(name)) { skipped.push(it.rel || name); continue; }
    const parts = String(it.rel || name).split("/").filter(Boolean);
    const dir = parts.slice(0, -1).join("/");
    if (!map.has(dir)) map.set(dir, []);
    map.get(dir).push(it.file);
  }
  const groups = [];
  for (const [dir, files] of map) {
    const stem = files[0].name.replace(/\.[^.]+$/, "");
    groups.push({ name: dir ? dir.split("/").pop() : stem, dir, files });
  }
  groups.sort((a, b) => a.dir.localeCompare(b.dir));
  return { groups, skipped };
}

function readEntry(entry, prefix, out) {
  // FileSystemEntry(끌어다 놓은 폴더) → [{file, rel}]. readEntries는 한 번에 일부만 주므로 빈 배열까지 반복.
  if (entry.isFile) {
    return new Promise((res, rej) => entry.file((f) => { out.push({ file: f, rel: prefix + entry.name }); res(); }, rej));
  }
  if (!entry.isDirectory) return Promise.resolve();
  const reader = entry.createReader();
  const next = () => new Promise((res, rej) => reader.readEntries(res, rej));
  return (async () => {
    for (;;) {
      const batch = await next();
      if (!batch.length) break;
      for (const e of batch) await readEntry(e, prefix + entry.name + "/", out);
    }
  })();
}

function takeDrop(dt) {
  // drop 이벤트 안에서 바로(동기) 꺼내야 한다. 이벤트가 끝나면 DataTransfer가 비워진다.
  const entries = [], loose = [];
  const items = dt && dt.items ? Array.from(dt.items) : [];
  for (const it of items) {
    if (it.kind && it.kind !== "file") continue;
    const en = it.webkitGetAsEntry ? it.webkitGetAsEntry() : null;
    if (en) entries.push(en); else { const f = it.getAsFile && it.getAsFile(); if (f) loose.push(f); }
  }
  if (!items.length && dt && dt.files) for (const f of Array.from(dt.files)) loose.push(f);
  return { entries, loose };
}

async function collectDrop(taken) {
  const out = taken.loose.map((f) => ({ file: f, rel: f.webkitRelativePath || f.name }));
  for (const en of taken.entries) await readEntry(en, "", out);
  return out;
}

async function uploadOne(folder, file) {
  const r = await fetch(`/api/upload/file?folder=${encodeURIComponent(folder)}&name=${encodeURIComponent(file.name)}`,
    { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) throw new Error((data && (data.error || data.detail)) || `${r.status} ${r.statusText}`);
  return data;
}

async function uploadGroups(items) {
  const { groups, skipped } = groupFiles(items);
  S.lastUpload = { groups: groups.length, files: 0, skipped: skipped.length, paths: [], opened: false };
  if (!groups.length) {
    status(`올릴 도면이 없습니다: .dwg·.dxf 파일이 아님${skipped.length ? ` (${skipped.slice(0, 3).join(", ")}${skipped.length > 3 ? " 외" : ""})` : ""}`, true);
    return S.lastUpload;
  }
  try {
    for (const g of groups) {
      const made = await api("POST", "/api/upload/new", { name: g.name });
      let i = 0;
      for (const f of g.files) {
        i += 1;
        status(`올리는 중: ${made.folder} ${i}/${g.files.length} ${f.name}`);
        await uploadOne(made.folder, f);
        S.lastUpload.files += 1;
      }
      S.lastUpload.paths.push(made.path);
    }
  } catch (e) {
    status("올리기 실패: " + e.message, true);
    return S.lastUpload;
  }
  await loadFolders();
  const first = S.lastUpload.paths[0];
  $("folderPath").value = first;
  $("folderSel").value = first;
  S.lastUpload.opened = await openFolder(first);
  if (S.lastUpload.opened) {
    const rest = groups.length > 1 ? ` · 나머지 ${groups.length - 1}대는 폴더 목록에 있음` : "";
    const sk = skipped.length ? ` · 도면이 아닌 파일 ${skipped.length}개 제외` : "";
    status(`올리기 ${S.lastUpload.files}개 → ${groups[0].name} 열기 완료${rest}${sk}`);
  }
  return S.lastUpload;
}

async function handleDrop(dt) {
  const taken = takeDrop(dt);
  const items = await collectDrop(taken);
  return uploadGroups(items);
}

function onPicked(input) {
  const files = Array.from(input.files || []);
  input.value = "";
  return uploadGroups(files.map((f) => ({ file: f, rel: f.webkitRelativePath || f.name })));
}

function bindDrop() {
  if (typeof window === "undefined" || !window.addEventListener) return;
  const ov = $("dropOverlay");
  let depth = 0;
  const hasFiles = (e) => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
  window.addEventListener("dragenter", (e) => { if (!hasFiles(e)) return; e.preventDefault(); depth += 1; ov.classList.remove("hidden"); });
  window.addEventListener("dragleave", (e) => { if (!hasFiles(e)) return; depth -= 1; if (depth <= 0) { depth = 0; ov.classList.add("hidden"); } });
  window.addEventListener("dragover", (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy"; });
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); depth = 0; ov.classList.add("hidden");
    handleDrop(e.dataTransfer).catch((err) => status("올리기 실패: " + err.message, true));
  });
}

// ---- 시작 ----------------------------------------------------------------------------
async function init() {
  if (typeof Viewer !== "undefined") S.viewer = new Viewer($("viewer"));
  $("btnPickFiles").onclick = () => $("fileInput").click();
  $("btnPickDir").onclick = () => $("dirInput").click();
  $("fileInput").onchange = (e) => onPicked(e.target);
  $("dirInput").onchange = (e) => onPicked(e.target);
  $("btnOpen").onclick = () => openFolder();
  $("btnRun").onclick = () => runDrawing();
  $("btnRegionSave").onclick = () => saveRegions();
  $("btnRegionClear").onclick = () => clearRegions();
  $("btnResetView").onclick = () => { if (S.viewer) S.viewer.resetView(); };
  for (const b of document.querySelectorAll(".vbtn")) b.onclick = () => setView(b.dataset.view);
  bindDrop();
  bindSheet();
  try {
    await loadFolders();
    S.state = await api("GET", "/api/state");
    renderState();
    if (S.state.opened && S.state.drawings.length) {
      $("folderPath").value = S.state.src;
      await selectDrawing(S.state.drawings[0].stem);
    }
  } catch (e) { status("시작 실패: " + e.message, true); }
}

if (typeof window !== "undefined" && !window.__EQTWIN_TEST__) window.addEventListener("load", init);
if (typeof module !== "undefined") module.exports = {
  S, init, api, loadFolders, openFolder, selectDrawing, addRegion, editRegion, removeRegion, saveRegions, clearRegions,
  runDrawing, refreshRun, waitRun, refreshModel, groupFiles, handleDrop, onPicked, uploadGroups,
  refreshParts, showOverlay, showCode, rerunCode,
};
