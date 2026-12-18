// eqtwin 작업대 화면 로직. 서버(eqtwin/ui/app.py)의 /api/* 를 부른다.
// 모든 계산(명세 검사, 자기 대조, 3D 행렬)은 서버가 CLI와 같은 코드로 한다(D-059). 화면은 그리기와 입력만.
"use strict";

const $ = (id) => document.getElementById(id);
const S = {
  state: null, sheets: [], sheet: null, sheetData: {}, spec: null, queue: [], model: null,
  unit: null, qkey: null, viewer: null, vb: null, q: {},
  survey: null, pickDraft: null, pickFile: null, boxMode: false, skipped: {},
  flowMode: null, cropOk: {}, flow: null,   // R13 단계 막대: pick(도면 고르는 중)·run(실행 결과 보는 중)
  mode: "agent", agent: null, aSteps: [], aTimer: null, aStep: null, aModelN: -1,   // R20 LLM 작업자
  fjob: null, fRegions: [], fDirty: false, fSheet: null, fTimer: null,              // R24 워크플로우
};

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
function status(msg, err) { const f = $("status"); f.textContent = msg || ""; f.className = err ? "err" : ""; renderFlow(); }
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) {
    if (k === "class") e.className = attrs[k]; else if (k.startsWith("on")) e[k] = attrs[k]; else e.setAttribute(k, attrs[k]);
  }
  if (text !== undefined) e.textContent = text;
  return e;
}
function svgEl(tag, attrs) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  return e;
}
async function guard(label, fn) {
  status(label + " …");
  // fn이 문자열을 돌려주면 그것을 완료 문장으로 쓴다(다음 할 일 안내)
  try { const m = await fn(); status(typeof m === "string" ? m : label + " 완료"); } catch (e) { status(label + " 실패: " + e.message, true); }
}

// 유닛 0개(NO_UNITS)면 3D가 없으므로 막힌 단계와 다음 할 일을 오류 줄로 보인다
function noUnitsMsg() {
  const s = (S.state && S.state.summary) || {};
  if (!s.no_units) return null;
  return `${s.error} → [사람 확인 큐] 탭에서 답하고 [답 반영해 다시 만들기]`;
}

// ---- 폴더·실행 -------------------------------------------------------------------------
async function loadFolders() {
  const d = await api("GET", "/api/folders");
  const sel = $("folderSel");
  sel.innerHTML = "";
  sel.appendChild(el("option", { value: "" }, `폴더 목록 (${d.folders.length}개, 기준 ${d.root})`));
  for (const f of d.folders) {
    const tag = f.source === "upload" ? "올림: " : "";
    sel.appendChild(el("option", { value: f.path }, `${tag}${f.name} · DXF ${f.dxf}${f.dwg ? ` · DWG ${f.dwg}` : ""}${f.labels ? " · 정답" : ""}`));
  }
  sel.onchange = () => { if (sel.value) $("folderPath").value = sel.value; };
  S.folderNote = d.note || "";
  return d;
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
  S.lastUpload = { groups: groups.length, files: 0, skipped: skipped.length, paths: [] };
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
  const rest0 = groups.length > 1 ? ` · 나머지 ${groups.length - 1}대는 폴더 목록에 있음` : "";
  if (S.mode === "flow") {
    // 워크플로우 방식: 올리면 첫 장을 바로 돌린다(영역 확인이 켜져 있으면 영역 제안에서 멈춤)
    await flowStart();
    S.lastUpload.opened = $("status").className !== "err";
    if (S.lastUpload.opened) status(`올리기 ${S.lastUpload.files}개 → 워크플로우를 돌리는 중입니다. 가운데 [워크플로우] 탭에 단계가 보입니다${rest0}`);
    return S.lastUpload;
  }
  if (S.mode === "agent") {
    // LLM 작업자 방식: 올리면 바로 LLM에게 맡긴다(도면 종류·범위·유닛을 LLM이 도구로 정함)
    await agentStart(false);
    S.lastUpload.opened = $("status").className !== "err";
    if (S.lastUpload.opened) status(`올리기 ${S.lastUpload.files}개 → LLM이 일하는 중입니다. 가운데 [LLM 작업 과정]에 단계가 쌓입니다${rest0}`);
    return S.lastUpload;
  }
  // 먼저 도면을 조사한다. 한 설비 도면뿐(모두 자동 가능·범위 없음)이면 바로 실행, 섞여 있으면 도면 고르기에서 멈춤
  await surveyFolder();
  if ($("status").className === "err") return S.lastUpload;
  const rest = groups.length > 1 ? ` · 나머지 ${groups.length - 1}대는 폴더 목록에 있음` : "";
  const sk = skipped.length ? ` · 도면이 아닌 파일 ${skipped.length}개 제외` : "";
  if (cleanSurvey()) {
    await openFolder();
    if ($("status").className !== "err") status(`올리기 ${S.lastUpload.files}개 → ${groups[0].name} 3D 만들기 완료${rest}${sk}`);
    S.lastUpload.opened = true;
  } else {
    status(`올리기 ${S.lastUpload.files}개 → 다른 도면이 섞여 있거나 범위가 필요해 도면 검사 결과에서 멈췄습니다. 위 막대의 안내를 따르세요${rest}${sk}`);
    S.lastUpload.opened = false;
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

async function openFolder() {
  const path = $("folderPath").value.trim();
  if (!path) { status("설비 폴더 경로가 비었습니다", true); return; }
  await guard("3D 만들기", async () => {
    S.state = await api("POST", "/api/open", {
      path, llm: $("optLlm").value || null, fixture: $("optFixture").checked ? "auto" : null,
      diag: $("optDiag").checked, resume: $("optResume").checked,
    });
    S.sheetData = {}; S.unit = null; S.qkey = null; S.q = {}; S.skipped = {};
    S.flowMode = "run";
    await refreshAll(true);
    const nu = noUnitsMsg();
    if (nu) throw new Error(nu);
  });
}

async function rerun() {
  await guard("답 반영해 다시 만들기", async () => {
    S.state = await api("POST", "/api/rerun");
    S.sheetData = {}; S.q = {};
    await refreshAll(false);
    const nu = noUnitsMsg();
    if (nu) throw new Error(nu);
  });
}

async function refreshAll(newSheets) {
  if (!S.state || !S.state.opened) return;
  renderSummary();
  S.sheets = await api("GET", "/api/sheets");
  if (newSheets || !S.sheets.find((s) => s.stem === S.sheet)) S.sheet = S.sheets.length ? S.sheets[0].stem : null;
  renderSheetTabs();
  await Promise.all([loadSheet(), refreshSpec(), refreshQueue(), refreshModel()]);
  highlight();
}

function renderSummary() {
  const st = S.state, s = st.summary || {};
  const parts = [
    `설비 ${st.src}`, `유닛 ${s.units ?? "-"}`, `자리 호출 ${s.site_calls ?? "-"} (채택 ${s.accepted ?? "-"})`,
    `사람 확인 대기 ${s.human_queue ?? "-"}`, `자기 대조 ${s.verify_ok ?? "-"}/${s.verify_sheets ?? "-"} (최소 IoU ${s.min_view_iou ?? "-"})`, `남은 문제 ${s.open_issues ?? "-"}`,
    `사람 답 ${st.answers} · 명세 수정 ${st.edits}`,
  ];
  if (s.diag) parts.push(`진단 ${s.diag.status} (${s.diag.iterations}회)`);
  if (st.edit_error) parts.push(`수정 적용 실패: ${st.edit_error}`);
  if (s.no_units) parts.push("3D 없음(유닛 0개)");
  $("summary").textContent = parts.join("  |  ");
  const files = $("files");
  files.innerHTML = "";
  for (const n of st.files || []) {
    if (/\.(json|jsonl|glb)$/.test(n)) files.appendChild(el("a", { href: "/api/file/" + encodeURIComponent(n), download: n }, n));
  }
}

// ---- 도면(SVG) ----------------------------------------------------------------------
function renderSheetTabs() {
  const t = $("sheetTabs");
  t.innerHTML = "";
  for (const s of S.sheets) {
    t.appendChild(el("button", {
      class: "sheet" + (s.stem === S.sheet ? " on" : ""), title: `이 도면 보기 · ${s.type} · 유닛 ${s.units}`,
      onclick: async () => { S.sheet = s.stem; renderSheetTabs(); await loadSheet(); highlight(); },
    }, s.stem));
  }
}

async function loadSheet() {
  S.pickFile = null;   // 실행 결과 도면을 보면 도면 고르기 미리보기는 닫힌다
  if (!S.sheet) { $("svg").innerHTML = ""; setBoxTarget(); return; }
  if (!S.sheetData[S.sheet]) S.sheetData[S.sheet] = await api("GET", "/api/sheet/" + encodeURIComponent(S.sheet));
  drawSheet(S.sheetData[S.sheet]);
  setBoxTarget();
}

function drawSheet(d) {
  const svg = $("svg");
  svg.innerHTML = "";
  const [x0, y0, x1, y1] = d.extents;
  const g = svgEl("g", { transform: `scale(1,-1)` }); // DXF는 y가 위, SVG는 아래
  svg.appendChild(g);
  for (const v of d.views) {
    if (!v.bbox) continue;
    const [a, b, c, e] = v.bbox;
    g.appendChild(svgEl("rect", { class: "vb", x: a, y: b, width: c - a, height: e - b }));
  }
  for (const bb of d.crops || []) {
    g.appendChild(svgEl("rect", { class: "crop", x: bb[0], y: bb[1], width: bb[2] - bb[0], height: bb[3] - bb[1] }));
  }
  for (const u of d.units) {
    for (const bb of u.bboxes) {
      const r = svgEl("rect", { class: "ubox", x: bb[0], y: bb[1], width: bb[2] - bb[0], height: bb[3] - bb[1] });
      r.dataset.unit = u.unit; r.dataset.key = u.key;
      g.appendChild(r);
    }
  }
  for (const e of d.entities) {
    for (const p of e.p) {
      const pts = [];
      for (let i = 0; i < p.length; i += 2) pts.push(p[i] + "," + p[i + 1]);
      const pl = svgEl("polyline", { points: pts.join(" "), class: e.u ? "u" : "" });
      if (e.u) pl.dataset.unit = e.u.split("@")[0];
      pl.dataset.id = e.id;
      g.appendChild(pl);
    }
  }
  for (const dm of d.dims) {
    const pts = dm.p.map((p) => p[0] + "," + p[1]).join(" ");
    g.appendChild(svgEl("polyline", { points: pts, class: "dim" }));
  }
  const gt = svgEl("g", {}); // 글자는 뒤집지 않은 좌표계에서 그린다
  svg.appendChild(gt);
  for (const t of d.texts) {
    const tx = svgEl("text", { x: t.x, y: -t.y, "font-size": t.h, class: "dimt",
      transform: t.r ? `rotate(${-t.r} ${t.x} ${-t.y})` : "" });
    tx.textContent = t.t;
    gt.appendChild(tx);
  }
  for (const dm of d.dims) {
    if (!dm.t || !dm.p.length) continue;
    const p = dm.p[dm.p.length - 1];
    const tx = svgEl("text", { x: p[0], y: -p[1], "font-size": Math.max((x1 - x0) / 150, 2), class: "dimt" });
    tx.textContent = dm.t;
    gt.appendChild(tx);
  }
  const pad = Math.max(x1 - x0, y1 - y0) * 0.03;
  S.vbHome = [x0 - pad, -y1 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad];
  setViewBox(S.vbHome.slice());
}

function setViewBox(vb) { S.vb = vb; $("svg").setAttribute("viewBox", vb.join(" ")); }

function svgPoint(evt) {
  const r = $("svg").getBoundingClientRect(), vb = S.vb;
  const k = Math.max(vb[2] / r.width, vb[3] / r.height);
  const ox = vb[0] + (vb[2] - r.width * k) / 2, oy = vb[1] + (vb[3] - r.height * k) / 2;
  return { x: ox + (evt.clientX - r.left) * k, y: oy + (evt.clientY - r.top) * k, k };
}

function bindSvg() {
  const svg = $("svg");
  let drag = null;
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (!S.vb) return;
    const p = svgPoint(e), f = e.deltaY > 0 ? 1.15 : 1 / 1.15, vb = S.vb;
    setViewBox([p.x - (p.x - vb[0]) * f, p.y - (p.y - vb[1]) * f, vb[2] * f, vb[3] * f]);
  }, { passive: false });
  svg.addEventListener("mousedown", (e) => {
    if (S.boxMode && S.vb) {
      const p = svgPoint(e);
      drag = { box: true, x0: p.x, y0: -p.y, rect: svgEl("rect", { class: "boxTmp" }) };
      const g = svg.firstChild;
      if (g) g.appendChild(drag.rect);
      return;
    }
    drag = { x: e.clientX, y: e.clientY, moved: false };
  });
  window.addEventListener("mousemove", (e) => {
    if (!drag || !S.vb) return;
    if (drag.box) {
      const p = svgPoint(e), x = p.x, y = -p.y;
      drag.x1 = x; drag.y1 = y;
      drag.rect.setAttribute("x", Math.min(drag.x0, x)); drag.rect.setAttribute("y", Math.min(drag.y0, y));
      drag.rect.setAttribute("width", Math.abs(x - drag.x0)); drag.rect.setAttribute("height", Math.abs(y - drag.y0));
      return;
    }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
    if (!drag.moved) return;
    const k = svgPoint(e).k;
    setViewBox([S.vb[0] - dx * k, S.vb[1] - dy * k, S.vb[2], S.vb[3]]);
    drag.x = e.clientX; drag.y = e.clientY;
  });
  window.addEventListener("mouseup", (e) => {
    if (drag && drag.box) {
      const d = drag; drag = null;
      if (d.x1 === undefined) return;
      const box = [Math.min(d.x0, d.x1), Math.min(d.y0, d.y1), Math.max(d.x0, d.x1), Math.max(d.y0, d.y1)];
      finishBox(box);
      return;
    }
    if (drag && !drag.moved && e.target.closest && e.target.closest("#svg")) pickSheet(e);
    drag = null;
  });
}

// 클릭 위치를 품는 유닛 상자 중 가장 작은 것을 고른다
function pickSheet(e) {
  const d = S.sheetData[S.sheet];
  if (!d) return;
  const p = svgPoint(e), x = p.x, y = -p.y;
  let best = null, area = Infinity;
  for (const u of d.units) for (const bb of u.bboxes) {
    if (x >= bb[0] && x <= bb[2] && y >= bb[1] && y <= bb[3]) {
      const a = (bb[2] - bb[0]) * (bb[3] - bb[1]);
      if (a < area) { area = a; best = u.unit; }
    }
  }
  selectUnit(best);
}

// ---- 명세(유닛 목록·편집) ---------------------------------------------------------------
async function refreshSpec() {
  S.spec = await api("GET", "/api/spec");
  renderUnits();
  renderIssues();
  if (S.unit) await showUnit(S.unit);
}

function badge(cls, text, title) { return el("span", { class: "badge " + cls, title: title || "" }, text); }

function renderUnits() {
  const box = $("unitList");
  box.innerHTML = "";
  for (const u of S.spec.units) {
    const row = el("div", { class: "row" + (u.id === S.unit ? " on" : ""), onclick: () => selectUnit(u.id) });
    row.dataset.unit = u.id;
    row.style.paddingLeft = (4 + u.depth * 14) + "px";
    row.appendChild(el("span", {}, `${u.id} ${u.name || "(이름 없음)"} · ${u.class}`));
    if (u.joint && u.joint !== "fixed") row.appendChild(badge("b-j", u.joint, "관절"));
    if (u.queued.length) row.appendChild(badge("b-q", "확인 " + u.queued.join(","), "사람 확인 대기 자리"));
    if (u.flags.length) row.appendChild(badge("b-f", "대조 " + u.flags.length, u.flags.join("\n")));
    if (u.human.length) row.appendChild(badge("b-h", "수정 " + u.human.join(","), "사람이 고친 필드"));
    box.appendChild(row);
  }
}

async function showUnit(uid) {
  const d = await api("GET", "/api/unit/" + encodeURIComponent(uid));
  $("unitTitle").textContent = uid;
  $("unitJson").value = JSON.stringify(d.fields, null, 2);
  const prov = Object.entries(d.provenance || {}).map(([k, v]) => `${k}: ${v}`).join(" · ");
  $("unitProv").textContent = prov ? "출처 " + prov : "";
}

async function applyEdit() {
  if (!S.unit) { status("유닛을 먼저 고르세요", true); return; }
  let value;
  try { value = JSON.parse($("unitJson").value); } catch (e) { setMsg("unitMsg", "JSON 형식 오류: " + e.message, true); return; }
  await guard("수정 적용", async () => {
    try {
      const r = await api("POST", "/api/edit", { unit: S.unit, value });
      S.state = r;
      setMsg("unitMsg", r.ops.length ? `적용 ${r.ops.length}건: ` + r.ops.map((o) => o.path).join(", ") : "바뀐 필드 없음");
      await afterChange();
    } catch (e) { setMsg("unitMsg", e.message, true); throw e; }
  });
}

async function undoEdit() {
  await guard("수정 되돌리기", async () => {
    S.state = await api("POST", "/api/edit/undo");
    setMsg("unitMsg", "마지막 수정을 되돌렸습니다");
    await afterChange();
  });
}

async function afterChange() {
  renderSummary();
  await Promise.all([refreshSpec(), refreshModel()]);
  highlight();
}

function setMsg(id, text, err) { const m = $(id); m.textContent = text; m.className = "msg " + (err ? "err" : "ok"); }

// ---- 사람 확인 큐 -----------------------------------------------------------------------
async function refreshQueue() {
  S.queue = await api("GET", "/api/queue");
  const open = S.queue.filter((q) => !q.applied);
  $("qCount").textContent = `(${open.filter((q) => !q.answered).length}/${open.length})`;
  const box = $("queueList");
  box.innerHTML = "";
  for (const q of S.queue) {
    const row = el("div", { class: "row" + (q.key === S.qkey ? " on" : ""), onclick: () => showQueue(q.key) });
    row.appendChild(el("span", {}, `${q.site} ${q.site_name} · ${q.scope}`));
    if (q.applied) row.appendChild(badge("b-h", "반영됨"));
    else if (q.answered) row.appendChild(badge("b-h", "답 있음(다시 실행 필요)"));
    else row.appendChild(badge("b-q", "대기"));
    box.appendChild(row);
  }
  if (S.qkey && !S.queue.find((q) => q.key === S.qkey)) S.qkey = null;
  if (S.qkey) showQueue(S.qkey);
}

function showQueue(key) {
  S.qkey = key;
  const q = S.queue.find((x) => x.key === key);
  if (!q) return;
  for (const r of $("queueList").children) r.classList.toggle("on", r.firstChild.textContent.endsWith(q.scope) && r.firstChild.textContent.startsWith(q.site + " "));
  $("qTitle").textContent = `${q.site} ${q.site_name} · ${q.scope}`;
  $("qDesc").textContent = q.description || "";
  const who = q.answered ? "저장된 답" : q.provisional ? "제안" : "";
  $("qCard").textContent = q.summary ? `${who}: ${q.summary}` :
    (q.box ? "제안 없음 — 도면에 [범위 상자 그리기]로 범위를 그리거나 [답 직접 쓰기]로 직접 답하세요" : "제안 없음 — [답 직접 쓰기]로 직접 답하세요");
  $("btnOk").disabled = !q.can_ok;
  $("qEdit").open = !q.summary && !q.box;
  $("qJson").value = JSON.stringify(q.template, null, 2);
  $("qCtx").textContent = q.context_preview || "";
  $("qSchema").textContent = q.schema ? JSON.stringify(q.schema, null, 2) : "";
  setMsg("qMsg", q.applied ? "다시 실행에서 반영되었습니다" : q.answered ? "답을 저장했습니다. 남은 항목에 답한 뒤 [답 반영해 다시 만들기]로 반영하세요" : "");
  setBoxTarget();
  if (q.unit) selectUnit(q.unit, true);
  else if (q.sheet && (q.sheet !== S.sheet || S.pickFile) && S.sheets.find((s) => s.stem === q.sheet)) {
    S.sheet = q.sheet; S.pickFile = null; renderSheetTabs(); loadSheet().then(highlight);
  }
  renderFlow();
}

// 다음 답 안 한 항목(건너뛴 것은 뒤로). 없으면 null
function nextCard() {
  const open = S.queue.filter((q) => !q.applied && !q.answered);
  if (!open.length) return null;
  const i = Math.max(0, open.findIndex((q) => q.key === S.qkey));
  const order = open.slice(i + 1).concat(open.slice(0, i + 1));
  const n = order.find((q) => !S.skipped[q.key]) || order.find((q) => q.key !== S.qkey) || null;
  return n ? n.key : null;
}

function goNext(msg) {
  const n = nextCard();
  if (n) { showQueue(n); return msg + " — 다음 항목"; }
  const left = S.queue.filter((q) => !q.applied && !q.answered).length;
  return left ? msg : msg + " — 모든 항목에 답했습니다. [답 반영해 다시 만들기]로 반영하세요";
}

async function okAnswer() {
  const q = S.queue.find((x) => x.key === S.qkey);
  if (!q || !q.can_ok) { status("OK할 제안이 없습니다", true); return; }
  await guard("제안 OK", async () => {
    const r = await api("POST", "/api/answer/ok", { key: q.key, auto_rerun: true });
    if (!r.ok) { setMsg("qMsg", "검사 불통: " + r.errors.join(" / "), true); throw new Error("검사 불통"); }
    if (r.rerun) {
      S.state = r.state; S.sheetData = {}; S.q = {}; S.skipped = {};
      await refreshAll(false);
      const nu = noUnitsMsg();
      if (nu) throw new Error(nu);
      return `모든 확인이 끝나 다시 실행했습니다 (남은 확인 ${r.open}) — 3D와 유닛을 확인하세요`;
    }
    S.state.answers = r.answers; renderSummary();
    await refreshQueue();
    return goNext(`OK 저장 (남은 확인 ${r.open})`);
  });
}

function skipCard() {
  if (!S.qkey) return;
  S.skipped[S.qkey] = true;
  const n = nextCard();
  if (n && n !== S.qkey) showQueue(n); else status("다른 남은 항목이 없습니다");
}

function fixCard() { $("qEdit").open = true; }

async function saveAnswer() {
  const q = S.queue.find((x) => x.key === S.qkey);
  if (!q) { status("큐 항목을 먼저 고르세요", true); return; }
  let output;
  try { output = JSON.parse($("qJson").value); } catch (e) { setMsg("qMsg", "JSON 형식 오류: " + e.message, true); return; }
  await guard("답 저장", async () => {
    const r = await api("POST", "/api/answer", { key: q.key, output });
    if (!r.ok) { setMsg("qMsg", "검사 불통: " + r.errors.join(" / "), true); throw new Error("검사 불통"); }
    setMsg("qMsg", `저장했습니다(사람 답 ${r.answers}건). [답 반영해 다시 만들기]로 반영하세요`);
    S.state.answers = r.answers; renderSummary();
    await refreshQueue();
  });
}

async function clearAnswer() {
  const q = S.queue.find((x) => x.key === S.qkey);
  if (!q) return;
  await guard("답 지우기", async () => {
    const r = await api("POST", "/api/unanswer", { key: q.key, output: {} });
    S.state.answers = r.answers; renderSummary();
    await refreshQueue();
  });
}

// ---- 상자 그리기(R12) ---------------------------------------------------------------------
// 상자 대상: 도면 고르기에서 보는 도면(범위) 또는 고른 큐 항목(S02 뷰·S07 유닛·S26 범위)
function boxTarget() {
  if (S.mode === "flow") return S.fjob && S.fjob.file && S.fjob.status !== "running" && S.fSheet ? { kind: "flow" } : null;
  if (S.pickFile) return { kind: "survey", file: S.pickFile };
  const q = S.queue.find((x) => x.key === S.qkey);
  if (q && q.box && !q.applied && (!q.sheet || q.sheet === S.sheet)) return { kind: "queue", q };
  return null;
}

function setBoxTarget() {
  const t = boxTarget();
  $("btnBox").disabled = !t;
  if (!t && S.boxMode) setBoxMode(false);
  $("boxKind").classList.toggle("hidden", !(t && t.kind === "queue" && t.q.site === "S02"));
  const isUnit = t && t.kind === "queue" && t.q.site === "S07";
  $("boxUnit").classList.toggle("hidden", !isUnit);
  if (isUnit) {
    const cur = t.q.answer || t.q.provisional || {};
    const sel = $("boxUnit"), keep = sel.value;
    sel.innerHTML = "";
    sel.appendChild(el("option", { value: "" }, "새 유닛"));
    for (const u of cur.units || []) sel.appendChild(el("option", { value: u.unit_key }, u.unit_key.split("@")[0]));
    sel.value = keep;
  }
  const hint = !t ? "" : t.kind === "flow" ? "뷰 하나를 감싸게 끌어서 그리세요(종류·뷰 이름은 [영역] 표에서 고름)" : t.kind === "survey" ? `${t.file}: 3D로 만들 범위를 그리세요` :
    t.q.site === "S02" ? "뷰 하나를 감싸게 그리세요(종류 먼저 고르기)" :
    t.q.site === "S07" ? "유닛 하나를 한 뷰에서 감싸게 그리세요(뷰마다 한 번)" : "남길 범위를 그리세요";
  $("boxHint").textContent = S.boxMode ? hint : "";
  $("qBoxHint").textContent = t && t.kind === "queue" ? "도면에 [범위 상자 그리기]로 답할 수 있습니다: " + hint : "";
}

function setBoxMode(on) {
  S.boxMode = !!on && !!boxTarget();
  $("btnBox").classList.toggle("on", S.boxMode);
  $("svg").classList.toggle("boxing", S.boxMode);
  $("boxHint").textContent = "";
  if (S.boxMode) setBoxTarget();
  renderFlow();
}

async function finishBox(box) {
  const t = boxTarget();
  if (!t) { status("상자를 받을 항목이 없습니다 — 큐 항목이나 도면 고르기의 도면을 먼저 고르세요", true); return; }
  if (box[2] - box[0] <= 0 || box[3] - box[1] <= 0) { status("상자 크기가 0입니다", true); return; }
  if (t.kind === "flow") { flowAddBox(box); return; }
  if (t.kind === "survey") {
    await guard("범위 지정", async () => {
      const r = await api("POST", "/api/survey/box", { path: S.survey.src, file: t.file, box });
      S.survey = r.survey;
      S.pickDraft.sheets = S.pickDraft.sheets.filter((x) => x.file !== t.file).concat([{ file: t.file, crop: r.crop, name: null }]);
      S.cropOk[t.file] = true;
      setBoxMode(false);
      renderPick();
      await showPickFile(t.file);
      setMsg("pickMsg", `${t.file}: 범위를 지정했습니다. 다 고르면 [고른 도면으로 3D 만들기]`);
    });
    return;
  }
  const q = t.q;
  await guard("상자 답", async () => {
    const body = { key: q.key, box, auto_rerun: false };
    if (q.site === "S02") body.kind = $("boxKind").value || "front";
    if (q.site === "S07" && $("boxUnit").value) body.unit_key = $("boxUnit").value;
    const r = await api("POST", "/api/answer/box", body);
    if (!r.ok) { setMsg("qMsg", "검사 불통: " + r.errors.join(" / "), true); throw new Error("검사 불통"); }
    S.state.answers = r.answers; renderSummary();
    await refreshQueue();
    showQueue(q.key);
    const tie = r.ties && r.ties.length ? ` · 상자만으로 정할 수 없는 곳 ${r.ties.length}군데(같은 모양이 겹침) — [답 직접 쓰기]로 확인하세요` : "";
    setMsg("qMsg", `상자를 답으로 저장: ${r.summary}${tie}. 더 그리거나 [나중에 하기]로 다음 항목, 다 하면 [답 반영해 다시 만들기]`, !!tie);
  });
}

// ---- 도면 고르기(R11 조사 + R12 화면) --------------------------------------------------------
const VERDICT = { auto: "자동 가능", needs_region: "영역 지정 필요", hard: "3D화 어려움" };

async function surveyFolder() {
  const path = $("folderPath").value.trim();
  if (!path) { status("설비 폴더 경로가 비었습니다", true); return; }
  let warn = "";
  await guard("도면 검사하기", async () => {
    S.survey = await api("POST", "/api/survey", { path, llm: $("optLlm").value || null });
    S.pickDraft = JSON.parse(JSON.stringify(S.survey.saved_prep || S.survey.prep));
    S.pickFile = null; S.flowMode = "pick";
    // 저장된 고르기의 범위는 사람이 이미 확인한 것
    S.cropOk = {};
    if (S.survey.saved_prep) for (const x of S.survey.saved_prep.sheets) if (x.crop) S.cropOk[x.file] = true;
    renderPick();
    switchTab("pick");
    const c = S.survey.counts;
    setMsg("pickMsg", S.survey.saved_prep ? "저장된 고르기를 불러왔습니다" :
      `제안: ${c.selected}/${c.files}장 고름 (자동 가능 ${c.auto} · 영역 지정 필요 ${c.needs_region} · 3D화 어려움 ${c.hard})`);
    // DWG 일부를 DXF로 못 바꾼 경우(전부 실패는 서버가 오류로 돌려준다): 조용히 목록에서 빠지지 않게 알린다
    const cv = S.survey.convert;
    if (cv && cv.message) { warn = cv.message; setMsg("pickMsg", cv.message, true); }
  });
  if (warn) status(warn + " — 목록에는 바뀐 도면만 있습니다. 변환 기록: 작업 폴더 dxf/convert.json", true);
}

function draftOf(file) { return (S.pickDraft ? S.pickDraft.sheets : []).filter((x) => x.file === file); }

function renderPick() {
  const box = $("pickList");
  box.innerHTML = "";
  if (!S.survey) return;
  const c = S.survey.counts;
  $("pCount").textContent = `(${S.pickDraft.sheets.length}/${c.files})`;
  $("pickHead").textContent = `${S.survey.folder} · 도면 ${c.files}장 · 제안 묶음 ${S.survey.proposed_group || "없음"}` +
    (S.survey.queue.length ? ` · 사람 판정 필요 ${S.survey.queue.length}` : "") +
    (S.survey.convert && S.survey.convert.failed.length ? ` · DXF 변환 실패 ${S.survey.convert.failed.length}` : "");
  for (const f of S.survey.files) {
    const row = el("div", { class: "pick" + (f.file === S.pickFile ? " on" : ""), id: "pickRow_" + S.survey.files.indexOf(f) });
    row.dataset.file = f.file;
    const cb = el("input", { type: "checkbox" });
    cb.checked = draftOf(f.file).length > 0;
    cb.onclick = (e) => { if (e && e.stopPropagation) e.stopPropagation(); togglePick(f.file, cb.checked); };
    row.appendChild(cb);
    row.appendChild(el("span", {}, f.file));
    row.appendChild(badge("b-" + f.verdict, VERDICT[f.verdict] || f.verdict, (f.by || "") + (f.queued ? " (사람 확인 필요)" : "")));
    const crops = draftOf(f.file).filter((x) => x.crop).length;
    const why = [(f.reasons || []).join("; "), f.why, crops ? `범위 ${crops}개${S.cropOk[f.file] ? "(확인함)" : ""}` : ""].filter(Boolean).join(" · ");
    row.appendChild(el("span", { class: "why" }, why));
    row.onclick = () => showPickFile(f.file);
    box.appendChild(row);
  }
  renderFlow();
}

function togglePick(file, on) {
  const f = S.survey.files.find((x) => x.file === file);
  S.pickDraft.sheets = S.pickDraft.sheets.filter((x) => x.file !== file);
  if (on) {
    const crops = f && f.crops && f.crops.length ? f.crops : [null];
    for (const c of crops) S.pickDraft.sheets.push({ file, crop: c, name: null });
  }
  renderPick();
}

async function showPickFile(file) {
  S.pickFile = file;
  const d = await api("GET", `/api/survey/sheet?path=${encodeURIComponent(S.survey.src)}&file=${encodeURIComponent(file)}`);
  d.crops = draftOf(file).filter((x) => x.crop).map((x) => x.crop);
  drawSheet(d);
  for (const r of $("pickList").children) r.classList.toggle("on", r.dataset.file === file);
  setBoxTarget();
  const f = S.survey.files.find((x) => x.file === file) || {};
  status(`${file}: ${VERDICT[f.verdict] || "-"} — ${(f.reasons || []).join("; ")}` +
    (f.verdict === "needs_region" ? " → [범위 상자 그리기]로 3D로 만들 범위를 그리세요" : ""));
}

async function savePick() {
  if (!S.survey) { status("먼저 [도면 검사하기]를 누르세요", true); return; }
  await guard("고르기 저장", async () => {
    const r = await api("POST", "/api/prep", { path: S.survey.src, prep: S.pickDraft });
    setMsg("pickMsg", `저장: 도면 ${r.sheets}장(범위 ${r.cropped}) → 실행합니다`);
  });
  if ($("status").className === "err") return;
  S.pickFile = null; setBoxMode(false);
  $("folderPath").value = S.survey.src;
  await openFolder();
  if ($("status").className !== "err") switchTab(S.queue.some((q) => !q.applied && !q.answered) ? "queue" : "units");
}

async function clearPick() {
  if (!S.survey) return;
  await guard("고르기 지우기", async () => {
    await api("POST", "/api/prep/clear", { path: S.survey.src });
    S.survey.saved_prep = null;
    S.pickDraft = JSON.parse(JSON.stringify(S.survey.prep));
    renderPick();
    setMsg("pickMsg", "저장된 고르기를 지웠습니다(제안으로 돌아감)");
  });
}

// ---- 문제·대조 ------------------------------------------------------------------------
function renderIssues() {
  const box = $("issueList");
  box.innerHTML = "";
  const sp = S.spec;
  const vs = sp.verify || [];
  const bad = vs.filter((v) => !v.ok).length;
  $("iCount").textContent = `(${(sp.issues || []).length}${bad ? ", 대조 불통 " + bad : ""})`;
  box.appendChild(el("h4", {}, "자기 대조(도면 투영 vs 3D)"));
  for (const v of vs) {
    const row = el("div", { class: "row", onclick: () => {
      if (S.sheets.find((s) => s.stem === v.sheet)) { S.sheet = v.sheet; renderSheetTabs(); loadSheet().then(highlight); }
    } });
    row.appendChild(el("span", {}, `${v.sheet} · ${v.ok ? "통과" : "불통"} · 최소 IoU ${v.min_view_iou ?? "-"}${v.error ? " · 오류 " + v.error : ""}`));
    if ((v.flagged || []).length) row.appendChild(badge("b-f", `${v.flagged.length}건`, v.flagged.map((f) => f.join(" ")).join("\n")));
    box.appendChild(row);
  }
  if (sp.validation) {
    box.appendChild(el("h4", {}, "명세 검사"));
    box.appendChild(el("pre", { class: "small" }, JSON.stringify(sp.validation, null, 1)));
  }
  box.appendChild(el("h4", {}, "남은 문제(open_issues)"));
  for (const i of sp.issues || []) {
    const row = el("div", { class: "row", onclick: () => { if (i.unit) selectUnit(i.unit); } });
    row.appendChild(el("span", {}, `[${i.site || "-"}] ${i.unit || ""} ${i.message || i.text || JSON.stringify(i)}`));
    box.appendChild(row);
  }
  if (sp.diag) {
    box.appendChild(el("h4", {}, "진단 루프"));
    box.appendChild(el("pre", { class: "small" }, JSON.stringify(sp.diag, null, 1).slice(0, 4000)));
  }
}

// ---- 3D ----------------------------------------------------------------------------
async function refreshModel() {
  if (!S.viewer) return;
  S.model = await api("GET", S.mode === "agent" ? "/api/agent/model" : S.mode === "flow" ? "/api/flow/model" : "/api/model");
  S.viewer.setModel(S.model);
  renderJoints();
}

function renderJoints() {
  const box = $("joints");
  box.innerHTML = "";
  const js = S.model.joints || [];
  if (!js.length) { box.appendChild(el("div", { class: "small" }, "움직이는 관절 없음 (S20 운동 축이 정해지면 슬라이더가 나타납니다)")); return; }
  for (const j of js) {
    const lo = j.range ? j.range[0] : (j.type === "revolute" ? -180 : -1000);
    const hi = j.range ? j.range[1] : (j.type === "revolute" ? 180 : 1000);
    const row = el("div", { class: "row" });
    const val = el("span", { class: "small" }, String(j.q));
    const inp = el("input", { type: "range", min: lo, max: hi, step: (hi - lo) / 200, value: j.q });
    inp.dataset.unit = j.unit;
    inp.oninput = () => { val.textContent = inp.value; schedulePose(j.unit, parseFloat(inp.value)); };
    row.appendChild(el("span", { onclick: () => selectUnit(j.unit) }, `${j.unit} ${j.type} [${lo}, ${hi}]`));
    row.appendChild(inp);
    row.appendChild(val);
    box.appendChild(row);
  }
}

let poseTimer = null;
function schedulePose(uid, v) {
  S.q[uid] = v;
  if (poseTimer) return;
  poseTimer = setTimeout(async () => {
    poseTimer = null;
    try {
      const r = await api("POST", "/api/pose", { q: S.q });
      S.viewer.setInstances(r.instances.map((it) => ({ key: it.key, m: it.m })));
    } catch (e) { status("관절 이동 실패: " + e.message, true); }
  }, 40);
}

async function homePose() {
  if (!S.model) return;
  const q = {};
  for (const j of S.model.joints || []) q[j.unit] = j.home;
  S.q = q;
  if (Object.keys(q).length) {
    const r = await api("POST", "/api/pose", { q });
    S.viewer.setInstances(r.instances.map((it) => ({ key: it.key, m: it.m })));
    for (const inp of $("joints").querySelectorAll("input")) { inp.value = q[inp.dataset.unit]; inp.nextSibling.textContent = inp.value; }
  }
  S.viewer.resetView();
}

// ---- 선택·강조(도면·명세·3D 동시) ------------------------------------------------------
async function selectUnit(uid, keepTab) {
  S.unit = uid || null;
  highlight();
  if (S.mode === "agent") { if (S.unit) status(`선택: ${S.unit}`); return; }
  for (const r of $("unitList").children) r.classList.toggle("on", r.dataset.unit === S.unit);
  if (S.unit) {
    if (!keepTab) switchTab("units");
    try { await showUnit(S.unit); } catch (e) { status(e.message, true); }
    const sd = S.sheetData[S.sheet];
    if (sd && !sd.units.find((u) => u.unit === S.unit)) {
      // 지금 도면에 없는 유닛이면 그 유닛이 있는 도면으로
      for (const s of S.sheets) {
        if (!S.sheetData[s.stem]) S.sheetData[s.stem] = await api("GET", "/api/sheet/" + encodeURIComponent(s.stem));
        if (S.sheetData[s.stem].units.find((u) => u.unit === S.unit)) { S.sheet = s.stem; renderSheetTabs(); drawSheet(S.sheetData[s.stem]); break; }
      }
      highlight();
    }
  } else {
    $("unitTitle").textContent = "유닛을 고르세요"; $("unitJson").value = ""; $("unitProv").textContent = "";
  }
}

function highlight() {
  const uid = S.unit;
  for (const n of $("svg").querySelectorAll("[data-unit]")) n.classList.toggle("hl", !!uid && n.dataset.unit === uid);
  if (S.viewer) S.viewer.setHighlight(uid ? [uid] : []);
}

function switchTab(name) {
  for (const b of document.querySelectorAll(".tab")) b.classList.toggle("on", b.dataset.tab === name);
  $("tabAgent").classList.toggle("hidden", name !== "agent");
  $("tabFlow").classList.toggle("hidden", name !== "flow");
  $("tabPick").classList.toggle("hidden", name !== "pick");
  $("tabUnits").classList.toggle("hidden", name !== "units");
  $("tabQueue").classList.toggle("hidden", name !== "queue");
  $("tabIssues").classList.toggle("hidden", name !== "issues");
  // 큐를 열면 첫 남은 항목을 바로 보여 준다(무엇을 눌러야 할지 바로 보이게)
  if (name === "queue" && !S.qkey) {
    const first = S.queue.find((q) => !q.applied && !q.answered);
    if (first) showQueue(first.key);
  }
  renderFlow();
}
function curTab() { const b = Array.from(document.querySelectorAll(".tab")).find((x) => x.classList.contains("on")); return b ? b.dataset.tab : null; }
function tabBtn(name) { return Array.from(document.querySelectorAll(".tab")).find((x) => x.dataset.tab === name) || null; }

// ---- 단계 막대(R13) -------------------------------------------------------------------
// 지금 단계, 할 일 한 줄, 막힌 이유, 눌러야 할 것 하나(노란 테두리). 화면 상태만으로 계산한다(서버 호출 없음).
const FLOW_STEPS = ["도면 넣기", "고르기·진단", "범위 지정", "제안 확인", "명세·3D"];

function cleanSurvey() {
  const sv = S.survey;
  if (!sv || !S.pickDraft) return false;
  return sv.files.length > 0 && sv.files.every((f) => f.verdict === "auto" && !f.queued) &&
    S.pickDraft.sheets.length === sv.files.length && S.pickDraft.sheets.every((x) => !x.crop);
}

function computeFlow() {
  const F = (step, todo, act, why, done) => ({ step, todo, act: act || null, why: why || "", done: !!done, blocked: !!why && !done });
  if (S.mode === "agent") return agentFlow(F);
  if (S.mode === "flow") return flowFlow(F);
  const st = S.state || {};
  if (S.flowMode === "pick" && S.survey) {
    const sel = S.pickDraft.sheets;
    if (!sel.length) {
      const fs = S.survey.files;
      const allHard = fs.length > 0 && fs.every((x) => x.verdict === "hard");
      const i = Math.max(0, fs.findIndex((x) => x.verdict !== "hard"));
      const row = $("pickList").querySelectorAll("#pickRow_" + i)[0];
      return F(2, allHard ? "② 모든 도면이 '3D화 어려움'으로 판정됐습니다(이유는 각 행). 그래도 해 보려면 노란 테두리의 체크를 켜세요" :
        "② 이번 설비 도면 행의 체크를 켜세요(판정이 '자동 가능'·'영역 지정 필요'인 도면). 행을 누르면 가운데에 도면이 뜹니다.",
        row ? row.firstChild : null, "고른 도면이 없습니다");
    }
    const files = [...new Set(sel.map((x) => x.file))];
    const need = files.filter((f) => { const r = S.survey.files.find((x) => x.file === f) || {}; return (r.verdict === "needs_region" || r.queued) && !S.cropOk[f]; });
    if (need.length) {
      const f = need[0], i = S.survey.files.findIndex((x) => x.file === f);
      const has = draftOf(f).some((x) => x.crop);
      const more = need.length > 1 ? ` (범위 확인 남은 도면 ${need.length}장)` : "";
      if (S.pickFile !== f) return F(3, `③ '${f}'은 한 장에 다른 도면이 섞여 있어 3D로 만들 범위가 필요합니다. 노란 테두리의 이 행을 눌러 도면을 띄우세요${more}`, $("pickList").querySelectorAll("#pickRow_" + i)[0]);
      if (S.boxMode) return F(3, `③ 도면 위에서 마우스를 끌어 이번 설비 도곽(테두리)을 감싸세요${more}`, $("svg"));
      if (has) return F(3, `③ 가운데 붉은 상자가 제안 범위입니다. 이번 설비 도곽을 감싸고 있으면 [제안 범위 확정], 아니면 [범위 상자 그리기]로 다시 그리세요${more}`, $("btnCropOk"));
      return F(3, `③ [범위 상자 그리기]를 누른 뒤 도면에서 이번 설비 도곽을 끌어서 감싸세요${more}`, $("btnBox"));
    }
    const nc = sel.filter((x) => x.crop).length;
    return F(2, `② 고른 도면 ${files.length}장${nc ? `(범위 ${nc}개)` : ""}. 체크가 맞으면 [고른 도면으로 3D 만들기]을 누르세요`, $("btnPickSave"));
  }
  if (!st.opened) {
    if (!$("folderPath").value.trim()) return F(1, "① 도면(DWG·DXF) 파일이나 설비 폴더를 이 창에 끌어다 놓으세요. 이미 있는 폴더는 위 목록에서 고르세요.", $("folderSel"));
    return F(1, "① 폴더를 골랐습니다. [도면 검사하기]를 눌러 이 폴더 도면의 종류·변환 결과를 검사하세요(한 설비 도면뿐이면 [3D 만들기 시작]을 바로 눌러도 됩니다)", $("btnSurvey"));
  }
  const s = st.summary || {};
  const open = S.queue.filter((q) => !q.applied);
  const wait = open.filter((q) => !q.answered);
  const pend = open.filter((q) => q.answered);
  const stuck = s.no_units ? `막힌 이유: ${s.no_units.stage}` : "";
  if (wait.length) {
    const fresh = wait.filter((q) => !S.skipped[q.key]);
    if (!fresh.length) return F(4, `④ 건너뛴 항목 ${wait.length}건이 남았습니다. 답한 것을 반영하려면 [답 반영해 다시 만들기], 남은 것은 큐 목록에서 골라 답하세요`,
      pend.length ? $("btnRerun") : null, stuck);
    if (curTab() !== "queue") return F(4, `④ 확인할 제안 ${wait.length}건이 있습니다. 노란 테두리의 [사람 확인 큐] 탭을 누르세요`, tabBtn("queue"), stuck);
    const q = S.queue.find((x) => x.key === S.qkey && !x.applied && !x.answered);
    if (!q) return F(4, `④ 확인할 제안 ${wait.length}건: 목록에서 '대기' 항목을 고르세요`, $("queueList").firstChild, stuck);
    if (q.can_ok) return F(4, `④ 확인할 제안 ${wait.length}건. 카드 문장이 도면과 맞으면 [제안대로 저장], 틀리면 [답 직접 쓰기], 모르면 [나중에 하기]. 마지막 항목을 저장하면 자동으로 다시 만듭니다`, $("btnOk"), stuck);
    if (q.box) return F(4, S.boxMode ? "④ 도면 위에서 마우스를 끌어 카드 아래 안내대로 상자를 그리세요" :
      "④ 이 항목은 제안이 없습니다. [범위 상자 그리기]로 도면에 답하거나 [답 직접 쓰기]로 직접 쓰세요", S.boxMode ? $("svg") : $("btnBox"), stuck);
    return F(4, "④ 이 항목은 제안이 없습니다. [답 직접 쓰기]를 눌러 답을 직접 쓰고 [쓴 답 저장]", $("btnFix"), stuck);
  }
  if (pend.length) return F(4, `④ 저장한 답 ${pend.length}건이 아직 반영되지 않았습니다. [답 반영해 다시 만들기]을 누르세요`, $("btnRerun"), stuck);
  if (s.no_units) return F(5, "⑤ 확인할 항목은 없지만 유닛이 0개입니다. [도면 검사하기]로 범위를 다시 지정하세요", $("btnSurvey"), stuck);
  const bad = (s.verify_sheets || 0) - (s.verify_ok || 0);
  if (bad > 0) return F(5, `⑤ 유닛 ${s.units}개를 만들었지만 자기 대조 불통 도면 ${bad}장이 있습니다. [문제·대조] 탭에서 어느 뷰가 다른지 보세요`,
    curTab() === "issues" ? null : tabBtn("issues"), `자기 대조 ${s.verify_ok}/${s.verify_sheets} 통과`, false);
  return F(5, `⑤ 끝: 유닛 ${s.units}개, 자기 대조 ${s.verify_ok}/${s.verify_sheets} 통과. 가운데 유닛 목록과 오른쪽 3D를 확인하고, 위쪽 파일 이름(spec.json·model.glb)을 눌러 내려받으세요`, null, "", true);
}

function renderFlow() {
  if (typeof document === "undefined" || !document.getElementById) return;
  let f;
  try { f = computeFlow(); } catch (e) { return; }
  const prev = S.flow && S.flow.act;
  if (prev && prev.classList) prev.classList.remove("flowHl");
  S.flow = f;
  const names = S.mode === "agent" ? AGENT_STEPS : S.mode === "flow" ? FLOW08_STEPS : FLOW_STEPS;
  for (let i = 1; i <= FLOW_STEPS.length; i++) {
    $("flow" + i).textContent = "①②③④⑤"[i - 1] + " " + names[i - 1];
    const c = i < f.step || (i === f.step && f.done) ? "done" : i === f.step ? (f.blocked ? "blocked" : "now") : "";
    $("flow" + i).className = "step" + (c ? " " + c : "");
  }
  $("flowTodo").textContent = f.todo;
  $("flowWhy").textContent = f.why;
  if (f.act && f.act.classList) f.act.classList.add("flowHl");
}

function cropOk() {
  const f = S.pickFile;
  if (!f || !draftOf(f).some((x) => x.crop)) { status("확인할 범위가 없습니다 — 도면 고르기에서 범위가 있는 도면 행을 먼저 누르세요", true); return; }
  S.cropOk[f] = true;
  renderPick();
  status(`${f}: 범위를 확인했습니다`);
}

// ---- LLM 작업자(R20) ------------------------------------------------------------------
// LLM이 도구를 하나씩 불러 3D를 만든다. 화면은 과정(도구·이유·결과·그림·대조 점수)과 사람 지시만 다룬다.
const AGENT_STEPS = ["도면 넣기", "LLM 실행", "결과 확인", "지시·다시 실행", "내려받기"];
const END_TEXT = {
  done: "끝(대조 통과)", done_low: "끝(대조 미달인 채로 끝냄)", give_up: "LLM이 포기함", cap_steps: "단계 상한 도달",
  cap_time: "시간 상한 도달", format_fail: "LLM 답 형식 오류 반복", llm_error: "LLM 호출 실패", no_llm: "LLM 설정 없음", stopped: "사람이 멈춤",
};
const FILE_TEXT = { "spec.json": "명세 spec.json", "model.glb": "3D model.glb", "report.txt": "보고 report.txt",
  "trace.jsonl": "단계 기록 trace.jsonl", "result.json": "숫자 결과 result.json", "calls.jsonl": "LLM 기록 calls.jsonl" };

function setMode(m) {
  S.mode = ["sites", "agent", "flow"].includes(m) ? m : "flow";
  if (typeof document !== "undefined" && document.body && document.body.classList) {
    document.body.classList.toggle("mode-agent", S.mode === "agent");
    document.body.classList.toggle("mode-sites", S.mode === "sites");
    document.body.classList.toggle("mode-flow", S.mode === "flow");
  }
  if ($("optMode")) $("optMode").value = S.mode;
  if (S.mode === "agent" && curTab() !== "agent") switchTab("agent");
  if (S.mode === "flow" && curTab() !== "flow") switchTab("flow");
  if (S.mode === "sites" && (curTab() === "agent" || curTab() === "flow")) switchTab("units");
  renderFlow();
}

function agentRunning() { return !!(S.agent && S.agent.status === "running"); }

async function agentStart(cont) {
  const path = $("folderPath").value.trim();
  if (!path) { status("설비 폴더가 비었습니다. 도면을 끌어다 놓거나 위 목록에서 폴더를 고르세요", true); return; }
  const text = $("agentInstr").value.trim();
  await guard(cont ? "지시 반영해 이어서 하기" : "LLM에게 3D 맡기기", async () => {
    const st = await api("POST", "/api/agent/start", { path, llm: $("optLlm").value || null, instr: text ? [text] : [], cont: !!cont });
    $("agentInstr").value = "";
    S.aSteps = []; S.aStep = null; S.aModelN = -1;
    agentApply(st);
    switchTab("agent");
    agentPollLoop();
    return `LLM이 일하는 중입니다(실행 ${st.run}). 단계가 [LLM 작업 과정]에 쌓입니다`;
  });
}

async function agentInstr() {
  const text = $("agentInstr").value.trim();
  if (!text) { setMsg("agentMsg", "지시가 비었습니다. 위 칸에 한국어 문장으로 쓰세요", true); return; }
  try {
    const r = await api("POST", "/api/agent/instr", { text });
    $("agentInstr").value = "";
    setMsg("agentMsg", r.queued === "running" ? `지시 보냄: 다음 단계부터 LLM이 따릅니다 — "${text}"` :
      `지시 저장: [지시 반영해 이어서 하기]를 누르면 씁니다(쌓인 지시 ${r.pending.length}개)`);
    await agentPoll();
  } catch (e) { setMsg("agentMsg", "지시 실패: " + e.message, true); }
}

async function agentStop() {
  await guard("LLM 작업 멈추기", async () => {
    agentApply(await api("POST", "/api/agent/stop"));
    return "멈추라고 했습니다. 지금 단계가 끝나면 멈추고 보고를 남깁니다";
  });
}

// 서버 상태를 받아 화면에 반영(단계는 이어 붙임)
function agentApply(st) {
  const prev = S.agent;
  S.agent = st;
  if (st.steps && st.steps.length) {
    const have = new Set(S.aSteps.map((x) => x.n));
    for (const x of st.steps) if (!have.has(x.n)) S.aSteps.push(x);
  }
  if (!prev || prev.run !== st.run) S.aSteps = (st.steps || []).slice();
  renderAgent();
}

async function agentPoll() {
  const st = await api("GET", "/api/agent/state?since=" + S.aSteps.length);
  agentApply(st);
  // 3D는 단계 수가 바뀌었을 때만 다시 받는다
  if (S.viewer && st.n_steps !== S.aModelN) { S.aModelN = st.n_steps; await refreshModel(); }
  return st;
}

function agentPollLoop() {
  if (S.aTimer || typeof setInterval === "undefined" || (typeof window !== "undefined" && window.__EQTWIN_TEST__)) return;
  S.aTimer = setInterval(async () => {
    try {
      const st = await agentPoll();
      if (st.status !== "running") { clearInterval(S.aTimer); S.aTimer = null; status(agentEndLine()); }
    } catch (e) { clearInterval(S.aTimer); S.aTimer = null; status("상태 받기 실패: " + e.message, true); }
  }, 1000);
}

// 시험용: 끝날 때까지 상태를 받는다(브라우저에서는 agentPollLoop가 1초마다 한다)
async function agentWait(maxTries) {
  for (let i = 0; i < (maxTries || 600); i++) {
    const st = await agentPoll();
    if (st.status !== "running") { status(agentEndLine()); return st; }
    await new Promise((r) => setTimeout(r, 50));
  }
  return S.agent;
}

function agentEndLine() {
  const a = S.agent || {};
  if (a.error) return "LLM 작업 오류: " + a.error;
  const r = a.result || {};
  const sc = r.score == null ? "-" : r.score.toFixed(3);
  return `LLM 작업 ${END_TEXT[r.end] || r.end || "끝"}: 단계 ${r.steps || a.n_steps}, 유닛 ${r.units || 0}, 대조 ${sc}${r.pass ? " 통과" : " 미달"}, LLM 호출 ${r.llm_calls || 0}회`;
}

function renderAgent() {
  const a = S.agent || {};
  if ($("aCount")) $("aCount").textContent = a.n_steps ? `(${a.n_steps})` : "";
  const sc = a.score == null ? "-" : Number(a.score).toFixed(3);
  const head = !a.status || a.status === "idle" ? "[LLM에게 3D 맡기기]를 누르면 LLM이 도면을 보고 도구를 하나씩 부릅니다. 단계마다 무엇을 왜 했는지가 여기에 쌓입니다." :
    `${a.status === "running" ? "일하는 중" : "끝"} · 실행 ${a.run} · 단계 ${a.n_steps} · 도달: ${a.stage}/5 ${a.stage_name || ""} · 유닛 ${(a.units || []).length} · 대조 ${sc}${a.pass ? " 통과" : ""}` +
    ((a.instructions || []).length ? ` · 지시 ${a.instructions.length}개` : "") + ((a.inbox || []).length ? ` · 전달 대기 ${a.inbox.length}` : "") +
    ((a.pending || []).length ? ` · 다음 실행에 쓸 지시 ${a.pending.length}` : "");
  $("agentHead").textContent = head;
  const box = $("agentSteps");
  box.innerHTML = "";
  for (const x of S.aSteps) {
    const row = el("div", { class: "astep" + (x.ok ? "" : " err") + (S.aStep === x.n ? " on" : "") });
    row.dataset.n = String(x.n);
    const top = el("div", {});
    top.appendChild(el("b", {}, `${x.n}. ${x.tool}`));
    top.appendChild(document.createTextNode(" "));
    top.appendChild(badge(x.ok ? "ok" : "err", x.ok ? "성공" : "오류", x.error || ""));
    if (x.score != null) top.appendChild(badge(x.pass ? "ok" : "warn", `대조 ${Number(x.score).toFixed(3)}`));
    row.appendChild(top);
    if (x.instruction) row.appendChild(el("div", { class: "instr" }, "받은 지시: " + x.instruction));
    if (x.why) row.appendChild(el("div", { class: "why" }, "이유: " + x.why));
    row.appendChild(el("div", { class: "res", title: x.args || "" }, (x.error ? "오류: " + x.error : x.result || "") + (x.args ? `  · 인자 ${x.args}` : "")));
    for (const im of x.images || []) {
      const [n, k] = im.split("/");
      const img = el("img", { src: `/api/agent/img/${n}/${k}.png`, alt: `단계 ${n} 그림`, title: "누르면 가운데에 크게" });
      img.onclick = (e) => { if (e && e.stopPropagation) e.stopPropagation(); showAgentImg(n, k); };
      row.appendChild(img);
    }
    row.onclick = () => { S.aStep = x.n; if ((x.images || []).length) { const [n, k] = x.images[0].split("/"); showAgentImg(n, k); } renderAgent(); };
    box.appendChild(row);
  }
  if (a.status === "running" && box.lastChild && box.lastChild.scrollIntoView) box.lastChild.scrollIntoView({ block: "nearest" });
  const rep = $("agentReport");
  if (a.status === "finished" && (a.report || a.error)) {
    rep.classList.remove("hidden");
    rep.textContent = (a.error ? "오류: " + a.error + "\n" : "") + (a.report || "");
  } else rep.classList.add("hidden");
  const fb = $("agentFiles");
  fb.innerHTML = "";
  if ((a.files || []).length) {
    fb.appendChild(document.createTextNode("내려받기: "));
    for (const f of a.files) {
      const l = el("a", { href: "/api/agent/file/" + f, download: f }, FILE_TEXT[f] || f);
      fb.appendChild(l); fb.appendChild(document.createTextNode("  "));
    }
  }
  $("btnAgentStop").disabled = !agentRunning();
  $("btnAgent").disabled = agentRunning();
  $("btnAgentCont").disabled = agentRunning() || !a.run;
  $("btnAgentRestart").disabled = agentRunning() || !a.run;
  renderFlow();
}

function showAgentImg(n, k) {
  const img = $("agentImg");
  img.setAttribute("src", `/api/agent/img/${n}/${k}.png`);
  img.classList.remove("hidden");
  $("svg").classList.add("hidden");
}

function agentFlow(F) {
  const a = S.agent || {};
  const path = $("folderPath").value.trim();
  if (!a.run) {
    if (!path) return F(1, "① 도면(DWG·DXF) 파일이나 설비 폴더를 이 창에 끌어다 놓으세요(놓으면 LLM이 바로 일을 시작합니다). 이미 있는 폴더는 위 목록에서 고르세요.", $("folderSel"));
    return F(1, "① 폴더를 골랐습니다. 하고 싶은 말이 있으면 가운데 지시 칸에 쓰고 [LLM에게 3D 맡기기]를 누르세요", $("btnAgent"));
  }
  if (a.status === "running") return F(2, `② LLM이 일하는 중(단계 ${a.n_steps}, 도달 ${a.stage}/5 ${a.stage_name || ""}). 잘못 가면 지시 칸에 쓰고 [지시 보내기], 그만하려면 [LLM 작업 멈추기]`, null);
  if (a.error) return F(2, "② LLM 작업이 오류로 끝났습니다. 아래 보고의 오류 줄을 보고 설정·도면을 고친 뒤 [LLM에게 3D 맡기기]", $("btnAgent"), "오류: " + a.error);
  const r = a.result || {};
  if ((a.pending || []).length) return F(4, `④ 저장한 지시 ${a.pending.length}개가 있습니다. [지시 반영해 이어서 하기]를 누르세요`, $("btnAgentCont"));
  if (!r.pass) {
    const why = `끝난 이유: ${END_TEXT[r.end] || r.end || "-"} · 도달 ${a.stage}/5 ${a.stage_name || ""}`;
    return F(4, "④ 대조가 통과하지 못했습니다. 보고와 단계 그림을 보고, 고칠 점을 지시 칸에 써서 [지시 보내기] → [지시 반영해 이어서 하기]", $("agentInstr"), why);
  }
  return F(5, `⑤ 끝: 유닛 ${(a.units || []).length}개, 대조 ${Number(a.score).toFixed(3)} 통과. 오른쪽 3D를 확인하고 아래 [내려받기]에서 spec.json·model.glb를 받으세요. 고칠 점이 있으면 지시를 써서 이어서 하기`, null, "", true);
}

// ---- 워크플로우(R24, 문서 08) ------------------------------------------------------------
// 도면 1장을 정해진 단계로 돌린다. 화면은 영역 확인(표·상자), 계획·호출별 토큰·검증 결과 보기만 한다.
const FLOW08_STEPS = ["도면 넣기", "영역 확인", "LLM 계획", "검증·3D", "내려받기"];
const STAGE_TEXT = { S0: "번호 매기기", S1: "영역", S2: "해석 계획", S3: "치수 결합", S4: "형상", S5: "검증", S6: "수정", S7: "보고" };
const FSTATUS_TEXT = { idle: "대기", running: "도는 중", needs_region_check: "영역 확인 필요", pass: "검증 통과",
  fail: "검증 미통과", pending: "LLM 답 대기(파일 주고받기)", error: "오류" };
const FFILE_TEXT = { "model.glb": "3D model.glb", "report.json": "보고 report.json", "plan.json": "계획 plan.json",
  "regions.json": "영역 regions.json", "calls.jsonl": "LLM 호출 calls.jsonl", "verify.json": "검증 verify.json",
  "bound.json": "치수 결합 bound.json", "index.json": "번호 목록 index.json" };
const RKINDS = ["view", "frame", "other"];
const RVIEWS = ["front", "top", "side_right"];
const RVIEW_TEXT = { front: "정면", top: "평면", side_right: "우측면" };

function flowRunning() { return !!(S.fjob && S.fjob.status === "running"); }

async function flowStart() {
  const path = $("folderPath").value.trim();
  if (!path) { status("설비 폴더가 비었습니다. 도면을 끌어다 놓거나 위 목록에서 폴더를 고르세요", true); return; }
  await guard("워크플로우 시작", async () => {
    const st = await api("POST", "/api/flow/start", { path, llm: $("optLlm").value || null, file: $("flowFile").value || null,
      confirm: $("flowConfirm").checked ? "human" : "none", instr: $("flowInstr").value.trim() });
    S.fDirty = false; S.fSheet = null;
    flowApply(st);
    switchTab("flow");
    flowPollLoop();
    return `워크플로우 도는 중: ${st.file}`;
  });
}

async function flowConfirm() {
  if (!S.fjob || !S.fjob.file) { status("먼저 [워크플로우 시작]을 누르세요", true); return; }
  if (!S.fRegions.some((r) => r.kind === "view")) { setMsg("flowMsg", "뷰 영역이 하나는 있어야 합니다", true); return; }
  const bad = S.fRegions.find((r) => r.kind === "view" && !r.view);
  if (bad) { setMsg("flowMsg", `${bad.id}: 뷰 영역은 뷰 이름(정면·평면·우측면)을 고르세요`, true); return; }
  await guard("영역 확정", async () => {
    const st = await api("POST", "/api/flow/regions", { regions: S.fRegions.map((r) => ({ id: r.id, box: r.box, kind: r.kind, view: r.kind === "view" ? r.view : null })) });
    S.fDirty = false;
    setBoxMode(false);
    flowApply(st);
    flowPollLoop();
    return "영역을 확정했습니다. 다음 단계(계획 → 형상 → 검증)를 돌리는 중입니다";
  });
}

function flowApply(st) {
  S.fjob = st;
  if (st.status !== "running" && !S.fDirty) {
    S.fRegions = (((st.regions || {}).regions) || []).map((r) => ({ id: r.id, box: r.box.slice(), kind: r.kind, view: r.view || null, source: r.source || "rule" }));
  }
  const sel = $("flowFile");
  if (sel && (st.choices || []).length && sel.children.length !== st.choices.length + 1) {
    sel.innerHTML = "";
    sel.appendChild(el("option", { value: "" }, "첫 장"));
    for (const f of st.choices) sel.appendChild(el("option", { value: f }, f));
  }
  if (sel && st.file) sel.value = st.file;
  renderFlowJob();
}

async function flowPoll() { const st = await api("GET", "/api/flow/state"); flowApply(st); return st; }

async function flowAfterEnd() {
  try { await flowLoadSheet(); } catch (e) { setMsg("flowMsg", "도면 그리기 실패: " + e.message, true); }
  await refreshModel();
}

function flowPollLoop() {
  if (S.fTimer || typeof setInterval === "undefined" || (typeof window !== "undefined" && window.__EQTWIN_TEST__)) return;
  S.fTimer = setInterval(async () => {
    try {
      const st = await flowPoll();
      if (st.status !== "running") { clearInterval(S.fTimer); S.fTimer = null; await flowAfterEnd(); status(flowEndLine()); }
    } catch (e) { clearInterval(S.fTimer); S.fTimer = null; status("상태 받기 실패: " + e.message, true); }
  }, 1000);
}

// 시험용: 끝날 때까지 상태를 받는다(브라우저에서는 flowPollLoop가 1초마다 한다)
async function flowWait(maxTries) {
  for (let i = 0; i < (maxTries || 1200); i++) {
    const st = await flowPoll();
    if (st.status !== "running") { await flowAfterEnd(); status(flowEndLine()); return st; }
    await new Promise((r) => setTimeout(r, 50));
  }
  return S.fjob;
}

function flowTotalsText(t) {
  if (!t || !t.calls) return "LLM 호출 0회";
  const kind = t.tokens === "measured" ? "실측" : t.tokens === "mixed" ? "일부 추정" : "추정";
  return `LLM ${t.calls}회 · 입력 ${t.in_tokens} · 출력 ${t.out_tokens} 토큰(${kind}) · ${t.seconds} s`;
}

function flowEndLine() {
  const f = S.fjob || {};
  if (f.status === "error") return "워크플로우 오류: " + (f.error || "-");
  return `워크플로우 ${FSTATUS_TEXT[f.status] || f.status}: ${f.file || ""} · ${flowTotalsText(f.totals)}`;
}

async function flowLoadSheet() {
  S.fSheet = await api("GET", "/api/flow/sheet");
  drawFlowSheet(true);
  setBoxTarget();
  $("btnFlowBox").disabled = flowRunning() || !S.fSheet;
}

// 도면 선 위에 영역 상자(종류별 색)와 이름을 그린다. 상자를 고치면 다시 그린다(확대 위치 유지)
function drawFlowSheet(fit) {
  if (!S.fSheet) return;
  const keep = S.vb && !fit ? S.vb.slice() : null;
  drawSheet({ ...S.fSheet, views: [], crops: [], units: [] });
  if (keep) setViewBox(keep);
  const svg = $("svg"), g = svg.firstChild;
  const gt = svgEl("g", {});
  svg.appendChild(gt);
  const [x0, , x1] = S.fSheet.extents;
  for (const r of S.fRegions) {
    const [a, b, c, d] = r.box;
    g.appendChild(svgEl("rect", { class: `rgn ${r.kind}${r.source === "human" ? " human" : ""}`, x: a, y: b, width: c - a, height: d - b }));
    const tx = svgEl("text", { x: a, y: -d - (x1 - x0) / 200, "font-size": Math.max((x1 - x0) / 60, 3), class: "rgnt" });
    tx.textContent = `${r.id} ${r.kind === "view" ? (RVIEW_TEXT[r.view] || "뷰 이름 없음") : r.kind}`;
    gt.appendChild(tx);
  }
}

function flowAddBox(box) {
  const used = new Set(S.fRegions.filter((r) => r.kind === "view").map((r) => r.view));
  const view = RVIEWS.find((v) => !used.has(v)) || null;
  const n = S.fRegions.reduce((m, r) => Math.max(m, parseInt(String(r.id).slice(1), 10) || 0), 0) + 1;
  S.fRegions.push({ id: "R" + n, box: box.map((v) => Math.round(v * 1000) / 1000), kind: "view", view, source: "human" });
  S.fDirty = true;
  setBoxMode(false);
  drawFlowSheet(false);
  renderFlowJob();
  setMsg("flowMsg", `R${n}을 그렸습니다(종류 view${view ? ", " + RVIEW_TEXT[view] : ""}). 표에서 고친 뒤 [영역 확정하고 계속]`);
}

function flowEditRegion(i, key, value) {
  const r = S.fRegions[i];
  if (!r) return;
  if (key === "delete") S.fRegions.splice(i, 1);
  else { r[key] = value || null; if (key === "kind" && value !== "view") r.view = null; r.source = "human"; }
  S.fDirty = true;
  drawFlowSheet(false);
  renderFlowJob();
}

function flowSelect(opts, cur, onchange, labels) {
  const s = el("select", {});
  for (const o of opts) s.appendChild(el("option", { value: o }, (labels && labels[o]) || o || "-"));
  s.value = cur || "";
  s.onchange = () => onchange(s.value);
  return s;
}

function renderFlowJob() {
  if (typeof document === "undefined" || !$("tabFlow")) return;
  const f = S.fjob || {};
  if ($("fCount")) $("fCount").textContent = f.status && f.status !== "idle" ? `(${FSTATUS_TEXT[f.status] || f.status})` : "";
  $("flowHead").textContent = !f.status || f.status === "idle" ?
    "[워크플로우 시작]을 누르면 도면 한 장을 정해진 단계로 돌립니다: 번호 매기기 → 영역(뷰·도곽) → LLM 계획(번호·형상 종류만) → 치수 결합 → 형상 → 검증." :
    `${f.file} · ${FSTATUS_TEXT[f.status] || f.status} · LLM ${f.llm} · ${flowTotalsText(f.totals)}` + (f.error ? ` · 오류: ${f.error}` : "");
  // 단계
  const sb = $("flowStages");
  sb.innerHTML = "";
  for (const st of f.stages || []) {
    sb.appendChild(badge(st.ok ? "ok" : "err", `${st.stage} ${STAGE_TEXT[st.stage] || ""} ${st.sec}s`, st.error || st.summary || ""));
  }
  for (const n of f.notes || []) sb.appendChild(el("div", { class: "small" }, "참고: " + n));
  // 영역 표
  const rb = $("flowRegions");
  rb.innerHTML = "";
  if (S.fRegions.length) {
    const h = el("div", { class: "frow head" });
    for (const t of ["영역", "종류", "뷰", "상자 [x0, y0, x1, y1]", "출처", ""]) h.appendChild(el("span", { class: "c" }, t));
    rb.appendChild(h);
  }
  const ro = flowRunning();
  S.fRegions.forEach((r, i) => {
    const row = el("div", { class: "frow" });
    row.appendChild(el("span", { class: "c" }, r.id));
    const ks = flowSelect(RKINDS, r.kind, (v) => flowEditRegion(i, "kind", v));
    const vs = flowSelect([""].concat(RVIEWS), r.view || "", (v) => flowEditRegion(i, "view", v), { "": "-", ...RVIEW_TEXT });
    if (ro) { ks.disabled = true; vs.disabled = true; }
    if (r.kind !== "view") vs.disabled = true;
    row.appendChild(ks); row.appendChild(vs);
    row.appendChild(el("span", { class: "w" }, "[" + r.box.map((v) => Number(v).toFixed(1)).join(", ") + "]"));
    row.appendChild(el("span", { class: "c" }, r.source === "human" ? "사람" : r.source === "llm" ? "LLM" : "규칙"));
    const del = el("button", { title: "이 영역을 지웁니다" }, "지우기");
    del.onclick = () => flowEditRegion(i, "delete");
    del.disabled = ro;
    row.appendChild(del);
    rb.appendChild(row);
  });
  // 계획
  const pb = $("flowPlan");
  pb.innerHTML = "";
  for (const p of f.plan || []) {
    const refs = Object.entries(p.ref || {}).map(([k, v]) => `${k}=${v}`).join(", ");
    const feats = (p.features || []).map((x) => `${x.kind}${x.circles.length ? " " + x.circles.join("·") : ""}${x.through ? " 관통" : ""}`).join(" / ");
    pb.appendChild(el("div", {}, `부품 ${p.part}: ${p.kind} · 축 ${p.axis || "-"}${p.outline ? " · 윤곽 " + p.outline : ""} · 영역 ${(p.regions || []).join(",") || "-"}` +
      (refs ? ` · 치수 ${refs}` : "") + (feats ? ` · 특징 ${feats}` : "")));
  }
  if (!(f.plan || []).length) pb.appendChild(el("div", { class: "small" }, f.status === "needs_region_check" ? "영역을 확정하면 계획을 세웁니다" : "-"));
  // 호출
  const cb = $("flowCalls");
  cb.innerHTML = "";
  if ((f.calls || []).length) {
    const h = el("div", { class: "frow head" });
    for (const t of ["번호", "단계", "입력", "출력", "토큰", "시간", "그림", "결과"]) h.appendChild(el("span", { class: "c" }, t));
    cb.appendChild(h);
    for (const c of f.calls) {
      const row = el("div", { class: "frow" });
      for (const v of [c.n, `${c.stage} ${STAGE_TEXT[c.stage] || ""}`, c.in_tokens, c.out_tokens, c.measured ? "실측" : "추정",
        `${c.seconds} s`, c.images, c.ok ? "성공" : "실패" + (c.error ? ": " + c.error : "")]) row.appendChild(el("span", { class: "c" }, String(v)));
      cb.appendChild(row);
    }
    cb.appendChild(el("div", { class: "frow head" }, "합계: " + flowTotalsText(f.totals)));
  } else cb.appendChild(el("div", {}, f.llm === "none" ? "LLM none: 규칙 기준선(호출 없음)" : "호출 없음"));
  // 검증
  const vb = $("flowVerify");
  vb.innerHTML = "";
  if (f.verify) {
    vb.appendChild(el("div", {}, f.verify.pass ? "V1~V5 모두 통과" : "미통과 항목 있음"));
    for (const it of f.verify.items || []) {
      const row = el("div", { class: "frow" });
      row.appendChild(badge(it.pass ? "ok" : "err", it.pass ? "통과" : "미통과"));
      row.appendChild(el("span", { class: "c" }, `${it.check}${it.view ? " · " + (RVIEW_TEXT[it.view] || it.view) : ""}`));
      row.appendChild(el("span", { class: "w" }, it.detail || ""));
      vb.appendChild(row);
    }
  } else vb.appendChild(el("div", {}, "-"));
  // 파일
  const fb = $("flowFiles");
  fb.innerHTML = "";
  if ((f.files || []).length) {
    fb.appendChild(document.createTextNode("내려받기: "));
    for (const x of f.files) { fb.appendChild(el("a", { href: "/api/flow/file/" + x, download: x }, FFILE_TEXT[x] || x)); fb.appendChild(document.createTextNode("  ")); }
  }
  $("btnFlow").disabled = ro;
  $("btnFlowConfirm").disabled = ro || !f.file || !S.fRegions.length;
  $("btnFlowBox").disabled = ro || !S.fSheet;
  renderFlow();
}

function flowFlow(F) {
  const f = S.fjob || {};
  const path = $("folderPath").value.trim();
  if (!f.status || f.status === "idle") {
    if (!path) return F(1, "① 도면(DWG·DXF) 파일이나 설비 폴더를 이 창에 끌어다 놓으세요(놓으면 첫 장을 바로 돌립니다). 이미 있는 폴더는 위 목록에서 고르세요.", $("folderSel"));
    return F(1, "① 폴더를 골랐습니다. [워크플로우 시작]을 누르세요(폴더에 도면이 여러 장이면 위 '도면' 목록에서 한 장을 고릅니다)", $("btnFlow"));
  }
  if (f.status === "running") return F(S.fRegions.length ? 3 : 2, `워크플로우 도는 중: ${f.file} · ${flowTotalsText(f.totals)}`, null);
  if (f.status === "needs_region_check") {
    if (S.boxMode) return F(2, "② 도면 위에서 마우스를 끌어 뷰 하나를 감싸세요", $("svg"));
    const why = (f.stages || []).filter((x) => x.stage === "S1").map((x) => x.summary || "").join("") ||
      ((f.stages || []).slice(-1)[0] || {}).summary || "";
    return F(2, "② 영역 확인: 가운데 도면의 색 상자가 뷰(정면·평면·우측면)와 도곽을 맞게 감쌌는지 보세요. 틀리면 [영역] 표에서 종류·뷰를 고치거나 [영역 상자 추가]로 그리고, 맞으면 [영역 확정하고 계속]",
      $("btnFlowConfirm"), why);
  }
  if (f.status === "pending") return F(3, `③ LLM 답 대기(파일 주고받기): 요청 파일에 답을 넣은 뒤 [워크플로우 시작]을 다시 누르세요`, $("btnFlow"), String(f.pending || ""));
  if (f.status === "error") return F(S.fRegions.length ? 3 : 2, "워크플로우가 오류로 멈췄습니다. 이유를 보고 영역을 고쳐 [영역 확정하고 계속] 하거나 설정을 고친 뒤 [워크플로우 시작]",
    S.fRegions.length ? $("btnFlowConfirm") : $("btnFlow"), "오류: " + (f.error || "-"));
  if (f.status === "fail") return F(4, "④ 검증 미통과: 아래 [검증]에서 떨어진 항목을 보세요. 영역이 틀렸으면 표를 고쳐 [영역 확정하고 계속], 형상 판단이 틀렸으면 덧붙일 말을 쓰고 다시",
    $("btnFlowConfirm"), "검증 미통과");
  return F(5, `⑤ 끝: 검증 V1~V5 통과 · ${flowTotalsText(f.totals)}. 오른쪽 3D를 확인하고 아래 [내려받기]에서 model.glb 등을 받으세요`, null, "", true);
}

// ---- 시작 ----------------------------------------------------------------------------
async function init() {
  for (const b of document.querySelectorAll(".tab")) b.onclick = () => switchTab(b.dataset.tab);
  $("btnOpen").onclick = openFolder;
  $("btnRerun").onclick = rerun;
  $("btnApply").onclick = applyEdit;
  $("btnUndo").onclick = undoEdit;
  $("btnAnswer").onclick = saveAnswer;
  $("btnUnanswer").onclick = clearAnswer;
  $("btnOk").onclick = okAnswer;
  $("btnFix").onclick = fixCard;
  $("btnSkip").onclick = skipCard;
  $("btnSurvey").onclick = surveyFolder;
  $("btnPickSave").onclick = savePick;
  $("btnPickClear").onclick = clearPick;
  $("btnCropOk").onclick = cropOk;
  $("btnBox").onclick = () => setBoxMode(!S.boxMode);
  $("btnBox").disabled = true;
  $("btnFit").onclick = () => { if (S.vbHome) setViewBox(S.vbHome.slice()); };
  $("btnHome").onclick = () => homePose().catch((e) => status(e.message, true));
  for (const [id, v] of [["btnViewIso", "iso"], ["btnViewFront", "front"], ["btnViewTop", "top"], ["btnViewSide", "side_right"]]) {
    $(id).onclick = () => { if (S.viewer && S.viewer.setView) S.viewer.setView(v); };
  }
  $("btnAgent").onclick = () => agentStart(false);
  $("btnAgentStop").onclick = agentStop;
  $("btnAgentInstr").onclick = agentInstr;
  $("btnAgentCont").onclick = () => agentStart(true);
  $("btnAgentRestart").onclick = () => agentStart(false);
  $("btnFlow").onclick = flowStart;
  $("btnFlowBox").onclick = () => setBoxMode(!S.boxMode);
  $("btnFlowConfirm").onclick = flowConfirm;
  $("optMode").onchange = () => setMode($("optMode").value);
  $("folderSel").addEventListener && $("folderSel").addEventListener("change", () => renderFlow());
  $("btnPickFiles").onclick = () => $("fileInput").click();
  $("btnPickDir").onclick = () => $("dirInput").click();
  $("fileInput").onchange = () => onPicked($("fileInput"));
  $("dirInput").onchange = () => onPicked($("dirInput"));
  bindDrop();
  bindSvg();
  try {
    S.viewer = new Viewer($("gl"));
    S.viewer.onPick = (hit) => selectUnit(hit ? hit.unit : null);   // LLM 작업자 방식이면 강조만
  } catch (e) { status("3D 뷰어를 켤 수 없습니다: " + e.message, true); }
  try {
    await loadFolders();
    S.state = await api("GET", "/api/state");
    setMode(S.state.mode || "flow");
    if (S.mode === "flow") {
      if (S.state.start) { $("folderPath").value = S.state.start; $("folderSel").value = S.state.start; }
      const fl = S.state.flow || {};
      if (fl.status && fl.status !== "idle") {
        const st = await api("GET", "/api/flow/state");
        if (st.src) $("folderPath").value = st.src;
        flowApply(st);
        if (st.status === "running") flowPollLoop(); else await flowAfterEnd();
      }
      renderFlowJob();
      status(S.state.start ? `시작 폴더: ${S.state.start} — [워크플로우 시작]을 누르세요` : "도면을 끌어다 놓거나 설비 폴더를 고른 뒤 [워크플로우 시작]");
    } else if (S.mode === "agent") {
      if (S.state.start) { $("folderPath").value = S.state.start; $("folderSel").value = S.state.start; }
      const ag = S.state.agent || {};
      if (ag.run) {
        if (ag.src) $("folderPath").value = ag.src;
        S.aSteps = []; agentApply(await api("GET", "/api/agent/state"));
        await refreshModel();
        if (agentRunning()) agentPollLoop();
      }
      renderAgent();
      status(S.state.start ? `시작 폴더: ${S.state.start} — [LLM에게 3D 맡기기]를 누르세요` : "도면을 끌어다 놓거나 설비 폴더를 고른 뒤 [LLM에게 3D 맡기기]");
    } else if (S.state.opened) {
      $("folderPath").value = S.state.src;
      await refreshAll(true);
      status("준비됨");
    } else status(S.folderNote ? `${S.folderNote} — 도면을 끌어다 놓아도 됩니다` : "도면을 끌어다 놓거나 설비 폴더를 고르세요");
  } catch (e) { status("초기화 실패: " + e.message, true); }
}

if (typeof window !== "undefined" && !window.__EQTWIN_TEST__) window.addEventListener("DOMContentLoaded", init);
if (typeof module !== "undefined") module.exports = {
    noUnitsMsg, S, init, computeFlow, renderFlow, cropOk, cleanSurvey, curTab, surveyFolder, togglePick, showPickFile, savePick, clearPick, finishBox, setBoxMode,
    setMode, flowStart, flowConfirm, flowApply, flowPoll, flowWait, flowAddBox, flowEditRegion, renderFlowJob, flowFlow, flowEndLine, drawFlowSheet, FLOW08_STEPS,
    agentStart, agentInstr, agentStop, agentPoll, agentWait, agentApply, renderAgent, agentFlow, agentEndLine, showAgentImg, AGENT_STEPS,
    okAnswer, skipCard, fixCard, nextCard, showQueue, groupFiles, takeDrop, collectDrop, handleDrop, uploadGroups, onPicked, selectUnit, openFolder, rerun, applyEdit, undoEdit, saveAnswer, clearAnswer, homePose, switchTab, highlight, pickSheet };
