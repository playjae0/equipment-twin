// eqtwin 트윈 화면: /api/twin/* 를 부른다. 부품 선택 → ID·도면번호·태그·값, 상태 신호 → 색.
"use strict";

const $ = (id) => document.getElementById(id);
const T = { summary: null, scene: null, state: null, viewer: null, timer: null, paused: false, sel: null, keys: [], names: {} };
const MODEL_STATE_TEXT = { pass: "모델 기준 통과", best: "모델 기준 미달(작업대에서 고칠 수 있음)", fail: "모델 실패(상자로 둠)" };
const STATE_TEXT = { normal: "정상", warn: "주의", alarm: "경보", no_value: "값 없음", none: "태그 없음" };
const SRC_TEXT = { models: "도면에서 만든 모델", llm: "도면에서 만든 모델", solid: "도면에서 만든 모델", box: "외곽 상자", purchased_step: "구매품 STEP",
  purchased_box: "구매품 상자", photo_box: "사진 근사(상자)", photo_cylinder: "사진 근사(원통)",
  scene_box: "장면 편집기 상자", scene_cylinder: "장면 편집기 원통", scene_extrude: "장면 편집기 윤곽 압출" };
const GRADE_TEXT = { precise: "정밀", inferred: "추론", hand: "손으로 만듦" };
const EDIT_SRC = (n) => /^scene_/.test(n.source || "");
const ONE_OFF = { no_tag_table: 1, no_assy_record: 1 };
const MODEL_SRC = { models: 1, llm: 1, solid: 1 };
const REASON_TEXT = { OUT_FREEFORM: "자유 곡선은 꺾은선으로 근사", OUT_MISSING_INFO: "도면에 없는 값(깊이 등)은 추정",
  OUT_ASSEMBLY_EXACT: "조립도에서 상자로 둠", OUT_PURCHASED: "구매품", OUT_THREAD_WELD: "나사·용접·거칠기는 표시만 있고 형상에 없음" };
// 경고: [무슨 일, 할 일]
const WARN_TEXT = {
  node_no_tag: ["태그가 연결되지 않은 부품", "태그 표에서 그 부품 ID 줄의 태그 칸을 채우면 상태 색이 붙습니다"],
  tag_no_node: ["장면에 없는 부품 ID를 가리키는 태그", "태그 표의 부품 ID 칸(node_id)이 장면의 부품 ID(예: U1.P2)와 같은지 확인하세요"],
  no_assy_record: ["작업대 [조립 실행] 기록(조립 결과 폴더의 ui_assembly.json)이 이 장면 옆에 없어 부품 모델의 기준 통과 여부를 모름", "장면은 그대로 써도 됩니다. 통과 여부를 보려면 작업대 [조립 실행] 뒤 [트윈 화면 열기]로 여세요"],
  model_best: ["모델 기준 미달인 부품", "작업대에서 그 부품도를 골라 [겹쳐 보기]·[코드 고치기]로 고친 뒤 다시 [조립 실행]하면 장면이 바뀝니다"],
  no_tag_table: ["태그 표를 주지 않음", "작업대 [조립 실행]이 만든 tags.csv의 태그 칸을 채운 뒤, 그 파일 경로를 위 [태그 표] 칸에 넣고 [장면 열기]를 누르면 상태 색이 붙습니다"],
  tag_table_missing: ["태그 표 파일을 찾지 못함", "태그 표 경로를 확인하세요"],
  bad_row: ["부품 ID나 태그가 비어 있는 태그 표 줄", "그 줄의 부품 ID 칸과 태그 칸을 채우거나 줄을 지우세요"],
  duplicate_node: ["같은 부품이 태그 표에 두 번 나옴", "한 부품에 한 줄만 남기세요"],
  bad_threshold: ["숫자가 아닌 기준값(warn·alarm)", "주의·경보 기준값 칸(warn·alarm)을 숫자로 고치세요. 비우면 75·90을 씁니다"],
  signal_file_missing: ["신호 파일을 찾지 못함", "신호 CSV 경로를 확인하세요. 비우면 가짜 신호로 봅니다"],
  bad_signal_row: ["읽지 못한 신호 줄", "태그(tag)와 값(value) 두 칸에 값이 있는지 확인하세요"],
  tag_no_signal: ["신호 값이 없는 태그", "신호 CSV에 그 태그 줄을 넣으세요"],
};

async function api(method, path, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { data = null; }
  if (!r.ok) throw new Error((data && (data.error || data.detail)) || `서버 응답 ${r.status}`);
  return data;
}
function status(msg, err) { const f = $("status"); f.textContent = msg || ""; f.className = err ? "err" : ""; }
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) { if (k === "class") e.className = attrs[k]; else if (k.startsWith("on")) e[k] = attrs[k]; else e.setAttribute(k, attrs[k]); }
  if (text !== undefined) e.textContent = text;
  return e;
}
function next(msg) { $("nextStep").textContent = "다음 할 일: " + msg; }

async function load(s) {
  T.summary = s;
  T.scene = await api("GET", "/api/twin/scene");
  T.keys = T.scene.instances.map((i) => i.key);
  T.names = {};
  for (const n of s.nodes || []) T.names[n.id] = n.name;
  if (T.viewer) { T.viewer.setModel(T.scene); T.viewer.resetView(); }
  renderSummary();
  await tick();
  loop();
}

async function openTwin(path, tags, signals) {
  if (!path) { status("장면 파일 경로가 비었습니다. 조립 결과의 assembly.glb나 장면 편집기가 저장한 scene.glb 경로를 넣으세요", true); return false; }
  try {
    const s = await api("POST", "/api/twin/open", { path, tags: tags || null, signals: signals || null });
    await load(s);
    status(`장면을 열었습니다: 부품 ${T.summary.parts}개 · 태그 연결 ${T.summary.tagged}개 · 신호 ${T.summary.mode === "fake" ? "가짜 신호" : "신호 파일"}`);
    return true;
  } catch (e) { status("장면 열기 실패: " + e.message + ". 경로가 장면 glb(assembly.glb·scene.glb) 또는 그 폴더인지 확인하세요", true); return false; }
}

function renderSummary() {
  const s = T.summary;
  const counts = {}, items = {};
  for (const w of s.warnings) {
    counts[w.code] = (counts[w.code] || 0) + 1;
    (items[w.code] = items[w.code] || []).push(w.node || w.tag || (w.line ? `${w.line}번째 줄` : ""));
  }
  const ms = s.model_states || {};
  for (const id in ms) if (ms[id] !== "pass") { counts.model_best = (counts.model_best || 0) + 1; (items.model_best = items.model_best || []).push(id); }
  if (s.assembly_record === false) { counts.no_assy_record = 1; items.no_assy_record = []; }
  const kinds = Object.keys(counts).length;
  $("twinSummary").textContent = `부품 ${s.parts}개 · 태그 연결 ${s.tagged}개 · 신호 ${s.mode === "fake" ? "가짜 신호(시험용, 실제 값은 위 [신호] 칸에 신호 CSV 경로를 넣고 [장면 열기])" : "신호 파일"} · 확인할 점 ${kinds}가지`;
  const box = $("twinWarnings");
  box.innerHTML = "";
  if (!kinds) box.appendChild(el("div", { class: "small" }, "확인할 점이 없습니다."));
  for (const c in counts) {
    const [what, todo] = WARN_TEXT[c] || ["기타 확인할 점", "태그 표와 신호 파일을 확인하세요"];
    const who = items[c].filter(Boolean).map((x) => (T.names[x] ? `${x}(${T.names[x]})` : x)).slice(0, 6).join(", ");
    const d = el("div", { class: "warnItem" }, `${what}${ONE_OFF[c] ? "" : " " + counts[c] + "건"}${who ? ": " + who : ""}`);
    d.appendChild(el("span", { class: "small" }, todo));
    box.appendChild(d);
  }
  next(s.tagged ? "부품을 누르면 도면번호와 태그 값이 나옵니다. 색은 1초마다 신호에 따라 바뀝니다."
    : counts.no_tag_table
      ? "태그 표가 없어 상태 색이 없습니다. 작업대 [조립 실행]이 만든 tags.csv의 태그 칸을 채운 뒤, 그 파일 경로를 위 [태그 표] 칸에 넣고 [장면 열기]를 누르세요. 부품을 누르면 도면번호는 지금도 볼 수 있습니다."
      : "넣은 태그 표에 채워진 태그가 없습니다. 조립이 만든 틀(tags.csv)이면 태그 칸이 아직 비어 있는 것입니다. 태그 칸을 채운 뒤 [장면 열기]를 다시 누르세요. 부품을 누르면 도면번호는 지금도 볼 수 있습니다.");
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
    if (!T.paused) { try { await tick(); } catch (e) { status("상태 읽기 실패: " + e.message + ". 작업대 서버가 켜져 있는지 확인하세요", true); } }
    T.timer = setTimeout(go, 1000);
  };
  T.timer = setTimeout(go, 1000);
}

function renderStates() {
  const box = $("stateList");
  box.innerHTML = "";
  for (const id of T.keys) {
    const s = T.state.nodes[id] || { state: "none" };
    const r = el("div", { class: "srow " + s.state + (id === T.sel ? " on" : ""), onclick: () => select(id) });
    r.appendChild(el("span", { class: "nm" }, `${T.names[id] || id} (${id})`));
    if (s.tag) {
      r.appendChild(el("span", {}, `${s.label || s.tag} ${s.value != null ? s.value : "값 없음"}`));
      r.appendChild(el("span", { class: "small" }, STATE_TEXT[s.state] || "확인 필요"));
    } else r.appendChild(el("span", { class: "small" }, "태그 없음"));
    box.appendChild(r);
  }
}

async function select(id) {
  T.sel = id;
  if (T.viewer) T.viewer.setHighlight(id ? [id] : []);
  if (id) { await renderInfo(id); renderStates(); } else $("nodeInfo").textContent = "3D나 아래 부품별 상태에서 부품을 누르세요.";
}

async function renderInfo(id) {
  const n = await api("GET", `/api/twin/info?id=${encodeURIComponent(id)}`);
  const s = (T.state && T.state.nodes[id]) || {};
  const rows = [["부품 ID", n.id], ["이름", n.name || "(없음)"], ["도면번호", n.dwg_no || (EDIT_SRC(n) ? "(없음: 장면 편집기에서 만든 부품, 편집기 [도면번호] 칸에서 넣음)" : "(도면에 없음)")], ["개정번호", n.rev || (EDIT_SRC(n) ? "(없음)" : "(도면에 없음)")],
    ["부품표 번호", n.item_no || "(없음)"], ["형상", (SRC_TEXT[n.source] || "기타") + (n.model_state ? " · " + (MODEL_STATE_TEXT[n.model_state] || "") : (MODEL_SRC[n.source] && T.summary && T.summary.assembly_record === false ? " · 기준 통과 여부 모름(ui_assembly.json 없음, 확인할 점 칸 참고)" : "")) +
      (n.grade && GRADE_TEXT[n.grade] ? ` · 등급 ${GRADE_TEXT[n.grade]}` : "")],
    ["참고", (n.reasons || []).map((r) => REASON_TEXT[r] || "기타").join(" · ") || "없음"],
    ["태그", s.tag ? `${s.label || ""} ${s.tag}`.trim() : "연결 안 됨(태그 표에서 연결)"], ["값", s.value != null ? String(s.value) : (s.tag ? "없음(신호가 아직 오지 않음)" : "없음(태그가 연결되지 않음)")],
    ["상태", STATE_TEXT[s.state] || "태그 없음"]];
  if (n.warn != null) rows.push(["상태 기준", `주의 ${n.warn} 이상 · 경보 ${n.alarm} 이상` +
    (n.limits_default ? " (기본값, 바꾸려면 태그 표의 주의·경보 기준 칸(warn·alarm)을 채움)" : " (태그 표 값)")]);
  const box = $("nodeInfo");
  box.innerHTML = "";
  const tb = el("table", { class: "kv" });
  for (const [k, v] of rows) { const tr = el("tr"); tr.appendChild(el("td", {}, k)); tr.appendChild(el("td", {}, v)); tb.appendChild(tr); }
  box.appendChild(tb);
  return n;
}

async function init() {
  if (typeof Viewer !== "undefined" && !T.viewer) {
    T.viewer = new Viewer($("viewer"));
    T.viewer.onPick = (hit) => select(hit ? hit.key : null);
    if (typeof attach3dTools !== "undefined") attach3dTools($("btnTwinReset").parentNode, T.viewer, "eqtwin_twin");
  }
  $("btnTwinOpen").onclick = () => openTwin($("twinPath").value.trim(), $("twinTags").value.trim(), $("twinSignals").value.trim());
  $("btnTwinPause").onclick = () => { T.paused = !T.paused; $("btnTwinPause").textContent = T.paused ? "상태 갱신 다시 시작" : "상태 갱신 멈추기"; };
  $("btnTwinReset").onclick = () => { if (T.viewer) T.viewer.resetView(); };
  for (const b of document.querySelectorAll(".vbtn")) b.onclick = () => { if (T.viewer) T.viewer.setView(b.dataset.view); };
  const loc = (typeof location !== "undefined" && location) || {};
  const q = new URLSearchParams(loc.search || "");
  if (q.get("path")) {
    $("twinPath").value = q.get("path"); $("twinTags").value = q.get("tags") || "";
    return openTwin(q.get("path"), q.get("tags"));
  }
  try {
    const s = await api("GET", "/api/twin/summary");            // 명령줄에서 이미 연 장면
    if (s.opened) { await load(s); return true; }
  } catch (e) { status("시작 실패: " + e.message, true); }
  return false;
}

if (typeof window !== "undefined" && !window.__EQTWIN_TEST__) window.addEventListener("load", init);
if (typeof module !== "undefined") module.exports = { T, init, openTwin, tick, select, renderInfo };
