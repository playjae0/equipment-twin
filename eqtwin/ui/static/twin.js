// eqtwin 트윈 장면 화면: /api/twin/* 를 부른다. 노드 선택 → ID·도면번호·태그·값, 상태 신호 → 색.
"use strict";

const $ = (id) => document.getElementById(id);
const T = { summary: null, scene: null, state: null, viewer: null, timer: null, paused: false, sel: null, keys: [] };
const STATE_TEXT = { normal: "정상", warn: "주의", alarm: "경보", no_value: "값 없음", none: "태그 없음" };
const WARN_TEXT = { node_no_tag: "태그 없는 노드", tag_no_node: "장면에 없는 노드의 태그", no_tag_table: "태그 표 없음",
  tag_table_missing: "태그 표 파일 없음", bad_row: "빈 칸이 있는 줄", duplicate_node: "같은 노드 두 번",
  bad_threshold: "숫자가 아닌 기준값", signal_file_missing: "신호 파일 없음", bad_signal_row: "잘못된 신호 줄",
  tag_no_signal: "신호 없는 태그" };

async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) throw new Error((data && (data.error || data.detail)) || `${r.status}`);
  return data;
}
function status(msg, err) { const f = $("status"); f.textContent = msg || ""; f.className = err ? "err" : ""; }
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) { if (k === "class") e.className = attrs[k]; else if (k.startsWith("on")) e[k] = attrs[k]; else e.setAttribute(k, attrs[k]); }
  if (text !== undefined) e.textContent = text;
  return e;
}

async function openTwin(path, tags, signals) {
  try {
    T.summary = await api("POST", "/api/twin/open", { path, tags: tags || null, signals: signals || null });
    T.scene = await api("GET", "/api/twin/scene");
    T.keys = T.scene.instances.map((i) => i.key);
    if (T.viewer) { T.viewer.setModel(T.scene); T.viewer.resetView(); }
    renderSummary();
    await tick();
    loop();
    status(`장면: 부품 ${T.summary.parts} · 태그 연결 ${T.summary.tagged} · 신호 ${T.summary.mode === "fake" ? "가짜" : "파일"}`);
    return true;
  } catch (e) { status("장면 열기 실패: " + e.message, true); return false; }
}

function renderSummary() {
  const s = T.summary;
  $("twinSummary").textContent = `부품 노드 ${s.parts} · 태그 연결 ${s.tagged} · 경고 ${s.warnings.length}`;
  const box = $("twinWarnings");
  box.innerHTML = "";
  const counts = {};
  for (const w of s.warnings) counts[w.code] = (counts[w.code] || 0) + 1;
  for (const c in counts) box.appendChild(el("div", {}, `${WARN_TEXT[c] || c}: ${counts[c]}`));
}

async function tick(t) {
  T.state = await api("GET", "/api/twin/state" + (t !== undefined ? `?t=${t}` : ""));
  const colors = {};
  for (const id in T.state.nodes) { const c = T.state.nodes[id].color; if (c) colors[id] = c; }
  if (T.viewer) T.viewer.setColors(colors);
  renderStates();
  if (T.sel) renderInfo(T.sel);
  return T.state;
}

function loop() {
  if (T.timer) clearTimeout(T.timer);
  const go = async () => {
    if (!T.paused) { try { await tick(); } catch (e) { status("상태 읽기 실패: " + e.message, true); } }
    T.timer = setTimeout(go, 1000);
  };
  T.timer = setTimeout(go, 1000);
}

function renderStates() {
  const box = $("stateList");
  box.innerHTML = "";
  for (const id of T.keys) {
    const s = T.state.nodes[id] || { state: "none" };
    const txt = `${id} ${s.tag || "-"} ${s.value != null ? s.value : ""} ${STATE_TEXT[s.state] || s.state}`;
    box.appendChild(el("div", { class: "st " + s.state, onclick: () => select(id) }, txt));
  }
}

async function select(id) {
  T.sel = id;
  if (T.viewer) T.viewer.setHighlight(id ? [id] : []);
  if (id) await renderInfo(id); else $("nodeInfo").textContent = "3D에서 부품을 누르세요.";
}

async function renderInfo(id) {
  const n = await api("GET", `/api/twin/info?id=${encodeURIComponent(id)}`);
  const s = (T.state && T.state.nodes[id]) || {};
  const rows = [["ID", n.id], ["이름", n.name], ["도면번호", n.dwg_no || "(없음)"], ["개정", n.rev || "(없음)"],
    ["부품번호", n.item_no], ["형상 출처", n.source], ["사유 코드", (n.reasons || []).join(", ") || "-"],
    ["태그", s.tag || "(연결 안 됨)"], ["값", s.value != null ? String(s.value) : "-"], ["상태", STATE_TEXT[s.state] || "-"]];
  const box = $("nodeInfo");
  box.innerHTML = "";
  for (const [k, v] of rows) box.appendChild(el("div", {}, `${k}: ${v}`));
  return n;
}

function init() {
  if (typeof Viewer !== "undefined") {
    T.viewer = new Viewer($("viewer"));
    T.viewer.onPick = (hit) => select(hit ? hit.key : null);
  }
  $("btnTwinOpen").onclick = () => openTwin($("twinPath").value, $("twinTags").value, $("twinSignals").value);
  $("btnTwinPause").onclick = () => { T.paused = !T.paused; $("btnTwinPause").textContent = T.paused ? "갱신 다시" : "갱신 멈춤"; };
  $("btnTwinReset").onclick = () => { if (T.viewer) T.viewer.resetView(); };
  for (const b of document.querySelectorAll(".vbtn")) b.onclick = () => { if (T.viewer) T.viewer.setView(b.dataset.view); };
  const q = new URLSearchParams((typeof location !== "undefined" && location.search) || "");
  if (q.get("path")) { $("twinPath").value = q.get("path"); $("twinTags").value = q.get("tags") || ""; openTwin(q.get("path"), q.get("tags")); }
  else api("GET", "/api/twin/summary").then(async (s) => {           // 명령줄에서 이미 연 장면
    T.summary = s; T.scene = await api("GET", "/api/twin/scene"); T.keys = T.scene.instances.map((i) => i.key);
    if (T.viewer) { T.viewer.setModel(T.scene); T.viewer.resetView(); }
    renderSummary(); await tick(); loop();
  }).catch(() => {});
}

if (typeof window !== "undefined" && !window.__EQTWIN_TEST__) window.addEventListener("load", init);
if (typeof module !== "undefined") module.exports = { T, init, openTwin, tick, select, renderInfo };
