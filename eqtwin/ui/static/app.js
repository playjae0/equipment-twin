// eqtwin 작업대 화면 로직. 서버(eqtwin/ui/app.py)의 /api/* 를 부른다. 계산은 모두 서버가 하고 화면은 그리기와 입력만.
"use strict";

const $ = (id) => document.getElementById(id);
const S = {
  state: null, stem: null, info: null, regions: [], kinds: [], sel: -1, dirty: false,
  job: null, timer: null, model: null, viewer: null, drag: null, lastUpload: null,
};
const KIND_TEXT = { view: "뷰", part: "부품", iso: "등각도", section: "단면도", detail: "상세도", table: "부품표", title: "표제란", other: "기타" };
const CODE_TEXT = { MODEL_PASS: "통과", MODEL_BEST: "기준 미달", MODEL_FAIL: "실패", LLM_UNSET: "LLM 없음" };
const STATE_BADGE = { pass: "모델 통과", best: "모델 기준 미달", fail: "모델 실패" };
const CODE_CLASS = { MODEL_PASS: "ok", MODEL_BEST: "warn", MODEL_FAIL: "fail", LLM_UNSET: "warn" };
const REASON_TEXT = { OUT_FREEFORM: "자유 곡선은 꺾은선으로 근사", OUT_MISSING_INFO: "도면에 없는 값(깊이 등)은 추정",
  OUT_ASSEMBLY_EXACT: "조립도에서 상자로 둠", OUT_PURCHASED: "구매품", OUT_THREAD_WELD: "나사·용접·거칠기는 표시만 있고 형상에 없음" };
const VIEW_TEXT = { front: "정면", top: "평면", left: "좌측면", right: "우측면", side_right: "우측면", bottom: "저면", back: "배면" };
const RUN_TEXT = { ok: "끝남", fail: "실패", running: "실행 중", none: "아직 실행 안 함" };
const SRC_TEXT = { models: "도면에서 만든 모델", llm: "도면에서 만든 모델", solid: "도면에서 만든 모델", box: "외곽 상자",
  purchased_step: "구매품 STEP", purchased_box: "구매품 상자" };
const GOOD_SRC = new Set(["models", "llm", "solid", "purchased_step"]);
// 조립 확인할 점: 무슨 일 → 할 일
const ASSY_WARN_TEXT = {
  no_assembly_sheet: "조립도(부품표와 풍선이 있는 도면)가 없습니다. 조립도를 같은 폴더에 넣고 [조립 실행]을 누르세요",
  unit_dwg_no_missing: "조립도에 도면번호가 없어 비워 두었습니다. 그대로 써도 조립·트윈은 됩니다. 채우려면 조립도 표제란에 적고 다시 [조립 실행]",
  unit_rev_missing: "조립도에 개정번호가 없어 비워 두었습니다. 그대로 써도 조립·트윈은 됩니다. 채우려면 조립도 표제란에 적고 다시 [조립 실행]",
  dwg_no_missing: "부품표에 도면번호가 없어 비워 두었습니다. 그대로 써도 조립·트윈은 됩니다. 채우려면 부품표에 적고 다시 [조립 실행]",
  rev_missing: "부품표에 개정번호가 없어 비워 두었습니다. 그대로 써도 조립·트윈은 됩니다. 채우려면 부품표에 적고 다시 [조립 실행]",
  part_drawing_missing: "부품도가 폴더에 없어 외곽 상자로 두었습니다. 부품도를 같은 폴더에 넣고 다시 [조립 실행]",
  balloon_missing: "조립도에 이 번호 풍선이 없어 위치를 정하지 못했습니다. 조립도 풍선을 확인하세요",
  low_match: "조립도 선과 잘 맞지 않아 상자로 두었습니다. 3D에서 위치를 확인하세요",
  model_error: "부품 모델을 만들지 못해 상자로 두었습니다. 그 부품도를 먼저 [실행]해 보세요",
  no_model: "부품 모델이 없어 상자로 두었습니다. 그 부품도를 먼저 [실행]하거나 LLM을 설정하세요",
  qty_short: "수량만큼 자리를 다 찾지 못했습니다. 3D에서 빠진 것을 확인하세요" };
const pct = (v) => (v == null || isNaN(Number(v)) ? "-" : Math.round(Number(v) * 100) + "%");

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
  sel.appendChild(el("option", { value: "" }, d.folders.length ? `설비 폴더 고르기 (${d.folders.length}개)` : "올린 설비 폴더 없음"));
  for (const f of d.folders) {
    const tag = f.source === "upload" ? "올림: " : "";
    sel.appendChild(el("option", { value: f.path }, `${tag}${f.name} · DXF ${f.dxf}${f.dwg ? ` · DWG ${f.dwg}` : ""}`));
  }
  sel.onchange = () => { if (sel.value) $("folderPath").value = sel.value; };
  S.folderNote = d.note || "";
  renderNext();
  return d;
}

async function openFolder(path) {
  path = (path || $("folderPath").value || "").trim();
  if (!path) { status("설비 폴더 경로가 비었습니다. 목록에서 고르거나 경로를 넣으세요", true); return false; }
  return guard("폴더 열기", async () => {
    S.state = await api("POST", "/api/open", { path });
    S.stem = null; S.job = null; S.regions = []; S.sel = -1;
    renderState();
    const ds = S.state.drawings;
    const c = S.state.convert;
    if (c && c.failed && c.failed.length) throw new Error(c.message);
    if (!ds.length) throw new Error("이 폴더에 도면(DWG·DXF)이 없습니다. 도면이 바로 들어 있는 폴더를 고르세요");
    await selectDrawing(ds[0].stem);
    await refreshAssembly();
    return `폴더 열기 완료: 도면 ${ds.length}장${c ? ` (DWG ${c.total}개 중 ${c.ok}개 변환)` : ""}`;
  });
}

function renderState() {
  const st = S.state || {};
  const ba = $("btnAssembly");
  if (ba) { ba.disabled = !st.opened; if (ba.removeAttribute) { if (st.opened) ba.removeAttribute("disabled"); else ba.setAttribute("disabled", ""); } }
  $("ver").textContent = st.version ? "v" + st.version : "";
  $("summary").textContent = st.opened ? `열린 설비 폴더: ${st.src} · 도면 ${st.drawings.length}장` : $("summary").textContent;
  if (st.opened) {
    const sel = $("folderSel");
    const opts = Array.from(sel.children || []);
    let o = opts.find((x) => x.getAttribute && x.getAttribute("value") === st.src);
    if (!o) { o = el("option", { value: st.src }, "열린 폴더: " + String(st.src).split(/[\\/]/).filter(Boolean).pop()); sel.appendChild(o); }
    sel.value = st.src;
    for (const x of opts) if (x.removeAttribute) x.removeAttribute("selected");
    o.setAttribute("selected", "");
  }
  const box = $("drawList");
  box.innerHTML = "";
  for (const d of st.drawings || []) {
    const r = el("div", { class: "row" + (d.stem === S.stem ? " on" : ""), onclick: () => selectDrawing(d.stem) }, d.file);
    if (d.model_state) r.appendChild(el("span", { class: "badge " + d.model_state }, STATE_BADGE[d.model_state] || "모델 있음"));
    if (d.answer) r.appendChild(el("span", { class: "badge" }, "시험 세트"));
    box.appendChild(r);
  }
}

// ---- 도면 그림·영역 -----------------------------------------------------------------
async function selectDrawing(stem) {
  S.stem = stem; S.sel = -1; S.dirty = false; S.lastRerun = null;
  const br = $("btnRun"); if (br) { br.disabled = false; if (br.removeAttribute) br.removeAttribute("disabled"); }
  renderState();
  $("sheetName").textContent = "도면: " + stem;
  $("partDetail").innerHTML = "";
  showDetail(false);
  status("도면을 골랐습니다: " + stem);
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
  if (!S.stem) { status("도면을 고르세요. 먼저 설비 폴더를 열어야 도면 목록이 나옵니다", true); return false; }
  if (S.dirty && !(await saveRegions())) return false;
  const ok = await guard("실행 시작", async () => {
    S.lastRerun = null;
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

// LLM 토큰 표시: 실측(API usage) · 추정(API가 토큰 수를 주지 않아 글자 수로 셈) · 일부 추정
const TOKEN_KIND = { measured: "API 실측", estimated: "추정, API가 토큰 수를 주지 않음", mixed: "일부 추정" };
function llmText(u) {
  if (!u || !u.calls) return "";
  return `LLM 호출 ${u.calls}번 · 입력 ${u.in_tokens.toLocaleString()} · 출력 ${u.out_tokens.toLocaleString()} 토큰(${TOKEN_KIND[u.tokens] || u.tokens})`;
}
function renderLlm(j) {   // 실행 상태 옆 한 줄(합계), 누르면 부품별
  const sum = $("llmSum"), box = $("llmParts");
  if (!sum || !box) return;
  const u = (j && j.llm) || { parts: {}, total: {} };
  if (!u.total || !u.total.calls) { sum.className = "small llmSum hidden"; box.className = "pad small hidden"; return; }
  sum.className = "small llmSum";
  sum.textContent = "· " + llmText(u.total);
  sum.onclick = () => { box.className = "pad small" + (box.className.includes("hidden") ? "" : " hidden"); };
  box.innerHTML = "";
  for (const k of Object.keys(u.parts || {})) {
    const label = ((S.parts || []).find((x) => x.part === k) || {}).label || k;
    box.appendChild(el("div", {}, `${label}: ${llmText(u.parts[k])}`));
  }
}

function renderRun() {
  const j = S.job || { stages: [] };
  const box = $("stageList");
  box.innerHTML = "";
  (j.stages || []).forEach((s, i) => {
    const r = el("div", { class: "st " + s.status }, `${i + 1}. ${s.name}`);
    r.appendChild(el("div", { class: "small" }, `${s.sec != null ? s.sec + "초" : ""}${s.note ? " · " + s.note : ""}`));
    box.appendChild(r);
  });
  const warnN = (j.stages || []).filter((s) => s.status === "warn" || s.status === "fail").length;
  $("runHead").textContent = (RUN_TEXT[j.status] || j.status) + (j.sec != null ? ` · ${j.sec}초` : "") +
    (j.status === "ok" && warnN ? ` · 확인할 단계 ${warnN}개` : "") +
    ((j.stages || []).length ? ` · 단계 ${(j.stages || []).length}개(아래로 내려 보기, 맨 아래가 최근)` : "");
  renderLlm(j);
  renderDownloads();
  renderNext();
}

async function renderDownloads() {
  const box = $("downloads");
  if (!S.stem) { box.innerHTML = ""; return; }
  let files = [];
  try { files = await api("GET", `/api/files?${q({ stem: S.stem })}`); } catch (e) { files = []; }
  box.innerHTML = "";
  if (!Array.isArray(files) || !files.length) { box.appendChild(el("div", { class: "small" }, "아직 받을 파일이 없습니다. [실행]을 누르면 생깁니다.")); return; }
  for (const f of files) {
    const a = el("a", { href: `/api/file?${q({ stem: S.stem, name: f.name })}`, download: "" }, f.label);
    const w = el("span", { class: "dl" }); w.appendChild(a);
    w.appendChild(el("span", { class: "small" }, f.kb != null ? ` ${f.kb}KB` : " (누르면 STEP에서 만듦)"));
    box.appendChild(w);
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
  if (S.job && S.job.assembly_sheet) {
    box.appendChild(el("div", { class: "small" }, "조립도는 부품 모델을 만들지 않습니다. 왼쪽 설비 조립 칸의 [조립 실행]으로 부품도들을 배치합니다."));
    renderNext();
    return S.parts;
  }
  if (!S.parts.length) box.appendChild(el("div", { class: "small" }, "아직 부품이 없습니다. [실행]을 누르면 도면에서 부품을 찾습니다."));
  for (const p of S.parts) {
    const v = p.verify || {};
    const name = p.label || p.part;
    const txt = p.code ? `${name}: ${CODE_TEXT[p.code] || p.code} · 선 일치 ${pct(v.score)} · 치수 맞음 ${v.dims_ok ?? 0}/${v.dims_checked ?? 0}`
      : `${name}: 모델 없음`;
    const row = el("div", { class: "st " + (CODE_CLASS[p.code] || "none") }, txt);
    if (p.code === "MODEL_BEST") row.appendChild(el("div", { class: "small" }, "통과하려면 모든 뷰에서 도면 선과 모델 선이 맞고, 다시 잰 치수가 모두 맞아야 합니다."));
    if (p.reasons && p.reasons.length) row.appendChild(el("div", { class: "small" }, "참고: " + p.reasons.map((r) => REASON_TEXT[r] || "기타").join(" · ")));
    const btns = el("div", { class: "btns" });
    if (p.code && p.code !== "MODEL_FAIL") btns.appendChild(el("button", { title: "도면 선과 모델 투영을 겹쳐 봅니다", onclick: () => showOverlay(p) }, "겹쳐 보기"));
    btns.appendChild(el("button", { title: "모델 코드를 고쳐 LLM 없이 다시 돌립니다", onclick: () => showCode(p) }, "코드 고치기"));
    row.appendChild(btns);
    box.appendChild(row);
  }
  renderNext();
  return S.parts;
}
function showDetail(on) {
  $("partDetail").className = "detailPane" + (on ? "" : " hidden");
  $("sheetWrap").className = on ? "hidden" : "";
  $("tabSheet").className = "tabBtn" + (on ? "" : " on");
  $("tabDetail").className = "tabBtn" + (on ? " on" : "");
}
function showOverlay(p) {
  const box = $("partDetail");
  box.innerHTML = "";
  showDetail(true);
  box.appendChild(el("div", { class: "detailHead" }, `${p.label || p.part} 겹쳐 보기`));
  box.appendChild(el("div", { class: "legend" }, "회색 도면 · 파랑 모델 · 빨강 도면에만 있는 선 · 주황 모델에만 있는 선. 빨강·주황이 적을수록 맞습니다."));
  const bar = el("div", { class: "btns" });
  bar.appendChild(el("button", { class: "primary", onclick: () => showCode(p) }, "코드 고치기"));
  bar.appendChild(el("button", { onclick: () => showDetail(false) }, "도면으로 돌아가기"));
  box.appendChild(bar);
  const shown = (p.views && p.views.length) || 1;
  if (p.n_views && p.n_views > shown) box.appendChild(el("div", { class: "small" },
    `도면에서 찾은 뷰 ${p.n_views}개 중 ${shown}개를 보여 줍니다. 단면도·상세도처럼 투영으로 비교할 수 없는 뷰는 빠집니다.`));
  const grid = el("div", { class: "ovGrid" });
  box.appendChild(grid);
  for (const view of (p.views && p.views.length ? p.views : ["front"])) {
    const f = el("figure", { class: "ov" });
    f.appendChild(el("img", { class: "overlay", alt: (VIEW_TEXT[view] || "뷰") + " 겹쳐 보기",
      src: `/api/overlay.svg?${q({ stem: S.stem, part: p.part, view, legend: 0 })}&t=${Date.now()}` }));
    const cap = el("figcaption", { class: "ovCap" }, VIEW_TEXT[view] || "뷰");
    f.appendChild(cap);
    grid.appendChild(f);
    api("GET", `/api/overlay.json?${q({ stem: S.stem, part: p.part, view })}`).then((c) => {
      if (c && c.missing != null) cap.textContent = `${VIEW_TEXT[view] || "뷰"} · 빨강(도면에만) ${c.missing} · 주황(모델에만) ${c.extra}`;
    }).catch(() => {});
  }
}
async function showCode(p) {
  const r = await api("GET", `/api/code?${q({ stem: S.stem, part: p.part })}`);
  const box = $("partDetail");
  box.innerHTML = "";
  showDetail(true);
  box.appendChild(el("div", { class: "detailHead" }, `${p.label || p.part} 코드`));
  box.appendChild(el("div", { class: "legend" }, r.code ? "CadQuery 코드입니다. 겹쳐 보기에서 다른 곳을 고친 뒤 [고친 코드로 다시 돌리기]를 누르세요. LLM은 부르지 않습니다."
    : "만들어진 코드가 없어 도면 외곽 크기의 상자 틀을 넣었습니다. 도면을 보고 고친 뒤 [고친 코드로 다시 돌리기]를 누르세요."));
  const bar = el("div", { id: "codeBar", class: "btns" });
  const ta = el("textarea", { id: "codeText", rows: "22", cols: "60", spellcheck: "false" });
  ta.value = r.code || "import cadquery as cq\n\n\ndef build(dwg):\n    # 도면 외곽 크기(mm)로 상자를 만든 틀. 구멍·단차를 더해 고친다\n    w, d, h = dwg.size\n    return cq.Workplane(\"XY\").box(max(w, 1), max(d, 1), max(h, 1), centered=False)\n";
  bar.appendChild(el("button", { id: "btnRerun", class: "primary", onclick: () => rerunCode(p.part, ta.value) }, "고친 코드로 다시 돌리기"));
  if (p.code && p.code !== "MODEL_FAIL") bar.appendChild(el("button", { id: "btnToOverlay", onclick: () => showOverlay(p) }, "겹쳐 보기"));
  box.appendChild(bar);
  box.appendChild(el("div", { id: "codeMsg", class: "msg" }));
  box.appendChild(ta);
}
async function rerunCode(part, code) {
  return guard("고친 코드 실행", async () => {
    const r = await api("POST", "/api/code", { stem: S.stem, part, code });
    const label = ((S.parts || []).find((x) => x.part === part) || {}).label || part;
    const m = Array.from($("partDetail").children || []).find((c) => c.id === "codeMsg") || null;
    if (r.code === "MODEL_FAIL") {
      const msg = `코드 실행 실패${r.error_line ? ` (${r.error_line}번째 줄)` : ""}: ${r.error || "원인 모름"}. 코드를 고쳐 다시 누르세요`;
      if (m) { m.textContent = msg; m.className = "msg err"; }
      await refreshParts();
      throw new Error(msg);
    }
    await refreshParts();
    await refreshModel();
    await renderDownloads();
    const v = r.verify || {};
    const msg = `${label}: ${CODE_TEXT[r.code] || r.code} · 선 일치 ${pct(v.score)} · 치수 맞음 ${v.dims_ok ?? 0}/${v.dims_checked ?? 0}`;
    if (m) { m.textContent = "다시 돌린 결과 → " + msg + (r.code === "MODEL_PASS" ? "" : ". [겹쳐 보기]에서 빨강·주황 선을 보고 더 고치세요");
      m.className = "msg " + (r.code === "MODEL_PASS" ? "ok" : "warn"); }
    const lg = Array.from($("partDetail").children || []).find((c) => c.className === "legend");
    if (lg) lg.textContent = "CadQuery 코드입니다. 겹쳐 보기에서 다른 곳을 고친 뒤 [고친 코드로 다시 돌리기]를 누르세요. LLM은 부르지 않습니다.";
    const bar = Array.from($("partDetail").children || []).find((c) => c.id === "codeBar");
    const np = (S.parts || []).find((x) => x.part === part);
    if (bar && np && !Array.from(bar.children || []).some((c) => c.id === "btnToOverlay"))
      bar.appendChild(el("button", { id: "btnToOverlay", onclick: () => showOverlay(np) }, "겹쳐 보기"));
    S.lastRerun = { label, code: r.code };
    const todo = r.code === "MODEL_PASS" ? " → 3D를 확인하고 왼쪽 내려받기에서 받으세요" : " → [겹쳐 보기]에서 빨강·주황 선을 보고 코드를 더 고치세요";
    S.state = await api("GET", "/api/state"); renderState();
    await refreshRun();
    return msg + todo;
  });
}

// ---- 조립 -----------------------------------------------------------------------------
async function runAssembly() {
  if (!S.state || !S.state.opened) { status("먼저 설비 폴더를 여세요", true); return false; }
  const ok = await guard("조립 실행", async () => {
    S.assembly = await api("POST", "/api/assembly");
    renderAssembly();
    for (let i = 0; i < 3000 && S.assembly.status === "running"; i++) {
      await new Promise((r) => setTimeout(r, 300));
      S.assembly = await api("GET", "/api/assembly/state");
      renderAssembly();
    }
    if (S.assembly.status !== "ok") throw new Error(S.assembly.note || "조립하지 못함");
    const n = S.assembly.numbers || {};
    return assyHead(S.assembly) + (assyCheck(S.assembly) ? " → 왼쪽 설비 조립 칸의 ! 행에 적힌 할 일을 보세요" : "");
  });
  return ok;
}
async function refreshAssembly() {
  try { S.assembly = await api("GET", "/api/assembly/state"); } catch (e) { S.assembly = { status: "none" }; }
  renderAssembly();
  return S.assembly;
}
const assyGood = (it) => it.placed && !(it.warnings || []).length &&
  (it.sources || []).every((s) => s === "purchased_step" || (GOOD_SRC.has(s) && it.model_state === "pass"));
const assyCheck = (a) => (a.items || []).filter((it) => !assyGood(it)).length;
function assyHead(a) {
  const n = a.numbers || {};
  return `조립 끝: 부품표 ${n.items}행(부품도 연결 ${n.linked}행) · 배치 ${n.instances}/${n.qty_total}개 · 확인할 행 ${assyCheck(a)}개`;
}
function renderAssembly() {
  const a = S.assembly || { status: "none" };
  const box = $("assyInfo");
  box.innerHTML = "";
  const link = $("twinLink");
  link.className = "hidden";
  if (a.status === "none") { box.appendChild(el("div", { class: "small" }, "조립도(부품표·풍선이 있는 도면)와 부품도가 한 폴더에 있으면 부품을 배치해 트윈 장면을 만듭니다.")); }
  else if (a.status === "running") box.appendChild(el("div", { class: "st running" }, "조립 중 · " + (a.note || "")));
  else if (a.status === "fail") box.appendChild(el("div", { class: "st fail" }, a.note || "조립하지 못했습니다"));
  else {
    const n = a.numbers || {};
    const items = a.items || [];
    const head = el("div", { class: "st " + (assyCheck(a) ? "warn" : "ok") }, assyHead(a));
    box.appendChild(head);
    for (const it of items) {
      const src = (it.sources || []).map((s) => SRC_TEXT[s] || "기타").join("·") || "배치 못 함";
      const r = el("div", { class: "st " + (assyGood(it) ? "ok" : it.placed ? "warn" : "fail") },
        `${it.no}. ${it.name || "(품명 없음)"} · ${src}${it.model_state ? " · " + (STATE_BADGE[it.model_state] || "") : ""}`);
      if ((it.sources || []).some((s) => GOOD_SRC.has(s)) && it.model_state !== "pass")
        r.appendChild(el("div", { class: "small" }, (it.drawing ? `왼쪽 도면 목록에서 ${it.drawing}을 골라 ` : "그 부품도를 골라 ") +
          (it.model_state ? "[실행] 뒤 [겹쳐 보기]·[코드 고치기]로 고치고 다시 [조립 실행]하세요" : "[실행]하면 기준 통과 여부가 나옵니다")));
      for (const c of it.warnings || []) r.appendChild(el("div", { class: "small" }, ASSY_WARN_TEXT[c] || "확인할 점이 있습니다. assembly.json을 보세요"));
      box.appendChild(r);
    }
    for (const c of a.warnings || []) box.appendChild(el("div", { class: "small" }, "참고: " + (ASSY_WARN_TEXT[c] || "확인할 점이 있습니다")));
    if (a.twin_url) { link.setAttribute("href", a.twin_url); link.className = "button primary"; link.textContent = "트윈 화면 열기"; }
    for (const f of a.files || []) {
      const w = el("div", { class: "dl" });
      w.appendChild(el("a", { href: `/api/assembly/file?${q({ name: f.name })}`, download: "" },
        f.label + (/glb|STEP/.test(f.label) && assyCheck(a) ? ` · 확인할 행 ${assyCheck(a)}개 포함` : "")));
      w.appendChild(el("span", { class: "small" }, ` ${f.kb}KB`));
      box.appendChild(w);
    }
  }
  renderNext();
}

// ---- 다음 할 일 -------------------------------------------------------------------------
function isAssemblyStem(stem) { return ((S.state && S.state.drawings) || []).some((d) => d.stem === stem && d.assembly); }
function nextText() {
  const st = S.state || {};
  if (!st.opened) return S.folderNote && /없/.test(S.folderNote) ? "도면 파일(DWG·DXF)을 이 창에 끌어다 놓거나 [도면 파일 올리기]를 누르세요."
    : "도면 파일을 끌어다 놓거나 [도면 파일 올리기]를 누르세요. 이미 있는 폴더는 목록에서 고른 뒤 [폴더 열기]를 누르세요.";
  const a = S.assembly || {};
  if (a.status === "running") return "조립 중입니다. 끝나면 [트윈 화면 열기]가 나타납니다.";
  if (a.status === "ok" && a.twin_url) return "조립이 끝났습니다. 왼쪽 [트윈 화면 열기]로 장면을 엽니다. 상태 색은 태그 표 틀(tags.csv)의 태그 칸을 채운 뒤 붙고, ! 표시 행은 왼쪽 설비 조립 칸의 할 일을 보세요.";
  const j = S.job || {};
  if (!S.stem) return "왼쪽 도면 목록에서 도면을 고르세요.";
  if (j.status === "running") return "실행 중입니다. 오른쪽 단계 칸에 단계가 끝날 때마다 표시됩니다.";
  if ((!j.status || j.status === "none") && isAssemblyStem(S.stem))
    return "이 도면은 조립도로 보입니다. 조립도는 부품 모델을 만들지 않습니다. 왼쪽 설비 조립 칸의 [조립 실행]으로 부품도들을 배치하세요.";
  if (!j.status || j.status === "none") return "가운데 [실행]을 누르면 도면을 읽고 부품 모델을 만듭니다.";
  if (j.status === "fail") return "실행이 실패했습니다. 아래 상태 줄의 이유를 보고 도면 파일을 확인하세요.";
  if (j.assembly_sheet) return "이 도면은 조립도입니다. 왼쪽 [조립 실행]을 누르면 부품도를 찾아 배치합니다.";
  const ps = S.parts || [];
  if (ps.length && ps.every((p) => !p.code)) return "LLM이 없어 모델을 만들지 않았습니다. 부품 모델 칸의 [코드 고치기]로 코드를 직접 넣어 돌릴 수 있습니다.";
  if (S.lastRerun && ps.some((p) => p.code && p.code !== "MODEL_PASS"))
    return `다시 돌렸습니다(${S.lastRerun.label}: ${CODE_TEXT[S.lastRerun.code] || "결과"}). 아직 기준 미달이면 [겹쳐 보기]에서 빨강·주황 선을 보고 코드를 더 고치세요. 이대로 쓰려면 왼쪽 내려받기에서 받으면 됩니다(조립도가 있는 설비 폴더면 [조립 실행]으로 이어 갑니다).`;
  if (ps.some((p) => p.code && p.code !== "MODEL_PASS")) return "기준 미달 부품이 있습니다. 부품 모델 칸의 [겹쳐 보기]로 빨강(도면에만)·주황(모델에만) 선을 보고 [코드 고치기]로 고치세요.";
  return "모든 부품이 통과했습니다. 3D를 확인하고 내려받으세요. 조립도가 있는 설비라면 왼쪽 [조립 실행]을 누르세요.";
}
function renderNext() { const n = $("nextStep"); if (n) n.textContent = "다음 할 일: " + nextText(); }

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
  if (S.viewer && typeof attach3dTools !== "undefined") attach3dTools($("btnResetView").parentNode, S.viewer, "eqtwin_part");
  $("btnPickFiles").onclick = () => $("fileInput").click();
  $("btnPickDir").onclick = () => $("dirInput").click();
  $("fileInput").onchange = (e) => onPicked(e.target);
  $("dirInput").onchange = (e) => onPicked(e.target);
  $("btnOpen").onclick = () => openFolder();
  $("btnRun").onclick = () => runDrawing();
  $("btnRegionSave").onclick = () => saveRegions();
  $("btnRegionClear").onclick = () => clearRegions();
  $("btnAssembly").onclick = () => runAssembly();
  $("tabSheet").onclick = () => showDetail(false);
  $("tabDetail").onclick = () => showDetail(true);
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
      await refreshAssembly();
    }
    renderNext();
  } catch (e) { status("시작 실패: " + e.message + ". 작업대 서버(python run.py ui)가 켜져 있는지 확인하세요", true); }
}

if (typeof window !== "undefined" && !window.__EQTWIN_TEST__) window.addEventListener("load", init);
if (typeof module !== "undefined") module.exports = {
  S, init, api, loadFolders, openFolder, selectDrawing, addRegion, editRegion, removeRegion, saveRegions, clearRegions,
  runDrawing, refreshRun, waitRun, refreshModel, groupFiles, handleDrop, onPicked, uploadGroups,
  refreshParts, showOverlay, showCode, rerunCode, runAssembly, refreshAssembly, nextText,
};
