// 장면 편집기 화면(E1 블록 쌓기·E2 두 점 배율·E5 트윈 연결). 장면 다루기는 editor_core.js, 3D는 editor_view.js(three.js).
// 3D가 없어도(three.js를 못 읽거나 시험용 가짜 DOM) 모든 조작은 왼쪽·오른쪽 칸만으로 끝까지 된다.
(function () {
"use strict";
const C = (typeof module !== "undefined" && typeof require !== "undefined") ? require("./editor_core.js") : window.EditorCore;
const E = { scene: null, sel: null, dirty: false, saved: null, view: null, pick: null, ver: "" };
const $ = (id) => document.getElementById(id);
function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) {
    if (k === "onclick") e.onclick = attrs[k];
    else if (k === "class") e.className = attrs[k];
    else e.setAttribute(k, attrs[k]);
  }
  if (text != null) e.textContent = text;
  return e;
}
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || j.detail || `서버 응답 ${r.status}`);
  return j;
}
function status(msg, err) { const s = $("status"); s.textContent = msg; s.className = err ? "err" : ""; }
function formErr(msg) { status(msg, true); const h = $("sizeHelp"); h.textContent = "값을 넣지 못했습니다: " + msg; h.className = "pad small msg warn"; return false; }
const nums = (txt) => String(txt || "").split(/[,\s]+/).filter((x) => x !== "").map(Number);
const fmt = (v) => (Math.round(v * 10) / 10).toString();
const grid = () => { const g = Number($("grid").value); return g > 0 ? g : 0; };

// ---- 그리기 -------------------------------------------------------------------------------------------------
function nodeLabel(n) {
  const kind = n.kind === "part" ? C.SHAPE_TEXT[n.shape.type] : C.KIND_TEXT[n.kind];
  return `${n.name || n.id} (${n.id} · ${kind}${n.tag ? " · 태그 " + n.tag : ""})`;
}
function renderTree() {
  const box = $("tree");
  box.innerHTML = "";
  const walk = (id, depth) => {
    const n = C.byId(E.scene, id);
    const r = el("div", { class: "row" + (E.sel === id ? " on" : ""), "data-id": id, onclick: () => select(id) },
      `${"\u00a0\u00a0".repeat(depth)}${depth ? "└ " : ""}${nodeLabel(n)}`);
    box.appendChild(r);
    for (const c of C.children(E.scene, id)) walk(c.id, depth + 1);
  };
  walk(C.rootId(E.scene), 0);
}
function fillSelect(sel, items, keep) {
  const old = keep !== undefined ? keep : sel.value;
  sel.innerHTML = "";
  for (const [v, t] of items) { const o = el("option", { value: v }, t); sel.appendChild(o); }
  const ok = items.some(([v]) => v === old);
  sel.value = ok ? old : (items[0] ? items[0][0] : "");
}
function renderSelects() {
  const ps = C.parts(E.scene).map((n) => [n.id, `${n.name || n.id} (${n.id})`]);
  fillSelect($("onTopSel"), ps.filter(([id]) => id !== E.sel));
  fillSelect($("aNode"), ps);
  fillSelect($("bNode"), ps);
  const cs = C.CORNERS.map((c) => [c.key, c.text]);
  fillSelect($("aCorner"), cs);
  fillSelect($("bCorner"), cs, $("bCorner").value || "100");   // 처음에는 A와 다른 꼭짓점(오른쪽·앞·아래)
  const scope = [["", "장면 전체"]];
  if (E.sel && E.sel !== C.rootId(E.scene)) scope.push([E.sel, `고른 항목만: ${C.byId(E.scene, E.sel).name || E.sel}`]);
  fillSelect($("scScope"), scope);
  fillSelect($("pGrade"), Object.entries(C.GRADE_TEXT));
}
function renderProps() {
  const n = E.sel ? C.byId(E.scene, E.sel) : null;
  $("selHead").textContent = n ? `(${nodeLabel(n)})` : "(없음: 왼쪽 장면 구성에서 고르세요)";
  for (const id of ["pName", "pTag", "pLabel", "pDwg", "pSize", "pPos", "pRot"]) $(id).value = "";
  if (!n) { $("sizeHelp").textContent = ""; return; }
  $("pName").value = n.name || "";
  $("pTag").value = n.tag || "";
  $("pLabel").value = n.label || "";
  $("pDwg").value = n.dwg_no || "";
  $("pGrade").value = n.grade || "hand";
  $("pPos").value = n.pos.map(fmt).join(",");
  $("pRot").value = n.rot.map(fmt).join(",");
  const f = C.sizeFields(n.shape);
  $("pSize").value = f.map(([k]) => fmt(n.shape[k])).join(",");
  $("sizeHelp").className = "pad small";
  $("sizeHelp").textContent = n.kind !== "part" ? "유닛·설비는 크기가 없고, 위치·회전은 안의 부품 전체를 옮깁니다."
    : n.shape.type === "ref" ? "STEP 부품은 크기를 바꾸지 않습니다(정밀 부품). 위치·회전만 바꿉니다."
      : `크기 칸 순서: ${f.map(([, t]) => t).join(", ")}.${n.shape.type === "extrude" ? " 윤곽 모양은 [윤곽 압출] 기본 꼴이고, 두께만 바꿉니다." : ""}`;
}
function counts() {
  const s = E.scene;
  return { units: s.nodes.filter((n) => n.kind === "unit").length, parts: C.parts(s).length, tagged: C.tagged(s).length };
}
function renderSummary() {
  const c = counts();
  $("summary").textContent = `장면: ${$("sceneName").value || E.scene.name} · 설비 1 · 유닛 ${c.units} · 부품 ${c.parts} · 태그 연결 ${c.tagged}` +
    ` · 배율 기준 ${(E.scene.scale_refs || []).length}개${E.dirty ? " · 저장하지 않은 바뀜 있음" : ""}`;
}
function nextText() {
  const c = counts();
  if (E.pick) return `3D에서 점 ${E.pick}가 될 부품의 꼭짓점 근처를 누르세요. 3D가 안 보이면 오른쪽 점 ${E.pick} 칸에서 부품과 꼭짓점을 고르면 됩니다.`;
  if (!c.units) return "왼쪽 [유닛 추가]로 유닛을 만든 뒤, 그 유닛을 고르고 [상자]·[원통]·[윤곽 압출]로 부품을 쌓으세요.";
  if (!c.parts) return "왼쪽 장면 구성에서 유닛을 고르고 [상자]·[원통]·[윤곽 압출]로 부품을 더하세요.";
  if (!(E.scene.scale_refs || []).length && !E.saved)
    return "크기를 알면 부품을 골라 오른쪽 [크기]에 넣고 [값 넣기]를 누르세요. 모르면 실제 길이를 아는 두 꼭짓점을 [두 점 배율]에서 고르고 [배율 맞추기]를 누르세요.";
  if (!c.tagged) return "상태 색을 붙일 부품을 골라 오른쪽 [태그] 칸을 채우고 [값 넣기]를 누르세요. 태그 없이도 [저장·내보내기]는 됩니다.";
  if (E.dirty || !E.saved) return "[저장·내보내기]를 누르면 삼면도 DXF·STEP·glb·태그 표가 만들어지고 트윈 화면으로 갈 수 있습니다.";
  return "저장했습니다. 위 [트윈 화면 열기]로 상태 색을 보거나, 오른쪽 저장 결과에서 파일을 받으세요.";
}
function render() {
  renderTree(); renderSelects(); renderProps(); renderSummary();
  $("nextStep").textContent = "다음 할 일: " + nextText();
  const noPart = !C.parts(E.scene).length;
  for (const id of ["btnScale", "btnPickA", "btnPickB"]) $(id).disabled = noPart;
  for (const id of ["btnDup", "btnDel", "btnArray", "btnOnTop", "btnApply"]) $(id).disabled = !E.sel || (id !== "btnApply" && E.sel === C.rootId(E.scene));
  $("btnOnTop").disabled = !E.sel || E.sel === C.rootId(E.scene) || !$("onTopSel").value;
  renderScaleNote();
  if (E.view) E.view.update(E.scene, E.sel);
}
function renderScaleNote() {
  const a = C.corner(E.scene, $("aNode").value, $("aCorner").value), b = C.corner(E.scene, $("bNode").value, $("bCorner").value);
  const L = Number($("scLen").value);
  if (!a || !b) { $("scaleNote").textContent = "부품이 생기면 두 점을 고를 수 있습니다."; return; }
  const d = C.dist(a, b);
  $("scaleNote").textContent = d < 1e-6 ? "점 A와 점 B가 같은 자리입니다. 다른 꼭짓점이나 다른 부품을 고르세요."
    : `지금 두 점 거리 ${fmt(d)} mm` + (L > 0 ? ` → 실제 ${fmt(L)} mm로 맞추면 ${(L / d).toFixed(3)}배` : ". 실제 길이를 넣으세요.");
}
function changed(msg) { E.dirty = true; render(); if (msg) status(msg); }
function select(id) { E.sel = id; render(); }

// ---- 조작 ---------------------------------------------------------------------------------------------------
function targetParent() {
  const n = E.sel ? C.byId(E.scene, E.sel) : null;
  if (!n) return C.rootId(E.scene);
  return n.kind === "part" ? n.parent : n.id;
}
function addUnit() { const id = C.addUnit(E.scene); E.sel = id; changed(`유닛을 더했습니다: ${C.byId(E.scene, id).name}. 이제 [상자]·[원통]·[윤곽 압출]로 부품을 더하세요.`); return id; }
function addPart(type) {
  const id = C.addPart(E.scene, targetParent(), type, { grid: grid() || 10 });
  E.sel = id;
  changed(`${C.SHAPE_TEXT[type]}를 더했습니다(${C.byId(E.scene, id).name}). 크기·위치는 오른쪽 칸에서 고칩니다.`);
  return id;
}
function applyProps() {
  const n = C.byId(E.scene, E.sel);
  if (!n) return false;
  const pos = nums($("pPos").value), rot = nums($("pRot").value), size = nums($("pSize").value);
  if (pos.length !== 3 || pos.some(isNaN)) { return formErr("위치는 숫자 3개(x,y,z mm)여야 합니다. 예: 0,0,100 꼴로 다시 넣으세요."); }
  if (rot.length !== 3 || rot.some(isNaN)) { return formErr("회전은 숫자 3개(x,y,z 도)여야 합니다. 예: 0,0,90 꼴로 다시 넣으세요."); }
  const f = C.sizeFields(n.shape);
  if (n.kind === "part" && n.shape.type !== "ref") {
    if (size.length !== f.length || size.some((v) => !(v > 0))) {
      return formErr(`크기는 0보다 큰 숫자 ${f.length}개(${f.map(([, t]) => t).join(", ")})여야 합니다. 다시 넣으세요.`);
    }
    if (n.shape.type === "extrude") {
      n.shape.h = size[0];
    } else f.forEach(([k], i) => { n.shape[k] = size[i]; });
    n.scale_source = "user_input";
  }
  n.name = $("pName").value.trim() || n.id;
  n.tag = $("pTag").value.trim();
  n.label = $("pLabel").value.trim();
  n.dwg_no = $("pDwg").value.trim();
  n.grade = $("pGrade").value || n.grade;
  n.pos = pos; n.rot = rot;
  changed(`값을 넣었습니다: ${n.name}${n.tag ? ` (태그 ${n.tag})` : ""}.`);
  return true;
}
function duplicate() { const id = C.duplicate(E.scene, E.sel, grid() || 10); E.sel = id; changed(`복제했습니다: ${C.byId(E.scene, id).name}. 태그는 복사하지 않으니 필요하면 새로 넣으세요.`); return id; }
function makeArray() {
  const n = Math.round(Number($("arrN").value)), st = nums($("arrStep").value);
  if (!(n >= 2) || n > 100) { status("배열 개수는 2~100 사이 숫자여야 합니다(고른 항목 포함 개수). 다시 넣으세요.", true); return null; }
  if (st.length !== 3 || st.some(isNaN)) { status("간격은 숫자 3개(x,y,z mm)여야 합니다. 예: 300,0,0 꼴로 다시 넣으세요.", true); return null; }
  const ids = C.array(E.scene, E.sel, n, st);
  changed(`배열을 만들었습니다: 같은 것 ${n}개(새로 ${ids.length}개, 태그는 복사하지 않음).`);
  return ids;
}
function remove() {
  const n = C.byId(E.scene, E.sel);
  const k = C.subtree(E.scene, E.sel).length;
  C.remove(E.scene, E.sel);
  E.sel = n.parent;
  changed(`지웠습니다: ${n.name || n.id}${k > 1 ? `와 안의 항목 ${k - 1}개` : ""}.`);
}
function onTop() {
  const t = $("onTopSel").value;
  if (!t || !C.placeOnTop(E.scene, E.sel, t)) { status("위에 올릴 대상 부품을 고르세요. 대상은 부품이어야 합니다.", true); return false; }
  changed(`${C.byId(E.scene, E.sel).name}을(를) ${C.byId(E.scene, t).name} 위에 올렸습니다.`);
  return true;
}
function applyScale() {
  const a = C.corner(E.scene, $("aNode").value, $("aCorner").value), b = C.corner(E.scene, $("bNode").value, $("bCorner").value);
  const L = Number($("scLen").value);
  if (!a || !b) { status("점 A·점 B의 부품과 꼭짓점을 고르세요.", true); return null; }
  const r = C.twoPointScale(E.scene, a, b, L, $("scScope").value || null);
  if (!r.ok) {
    status(r.why === "same_point" ? "점 A와 점 B가 같은 자리라 배율을 정할 수 없습니다. 다른 꼭짓점을 고르세요."
      : "실제 길이는 0보다 큰 숫자(mm)여야 합니다. 다시 넣으세요.", true);
    return null;
  }
  const scope = $("scScope").value;
  const nParts = scope ? C.subtree(E.scene, scope).filter((k) => C.byId(E.scene, k).kind === "part").length : C.parts(E.scene).length;
  changed(`배율 ${r.k.toFixed(3)}배로 맞췄습니다(두 점 = ${fmt(L)} mm). ${scope ? "고른 항목" : "장면 전체"}의 부품 ${nParts}개 크기${scope ? "" : "·위치"}가 바뀌었습니다.` +
    (r.ref_not_scaled.length ? ` STEP 부품 ${r.ref_not_scaled.length}개는 크기를 그대로 두었습니다(정밀 부품).` : ""));
  return r;
}
// 3D에서 점 찍기: editor_view.js가 누른 부품과 가장 가까운 꼭짓점을 알려 준다
function startPick(which) { E.pick = which; render(); status(`3D에서 점 ${which}를 누르세요.`); }
function picked(id, key) {
  if (!E.pick) return;
  $(E.pick === "A" ? "aNode" : "bNode").value = id;
  $(E.pick === "A" ? "aCorner" : "bCorner").value = key;
  const w = E.pick; E.pick = null;
  renderScaleNote(); $("nextStep").textContent = "다음 할 일: " + nextText();
  status(`점 ${w}: ${C.byId(E.scene, id).name}의 ${C.CORNERS.find((c) => c.key === key).text} 꼭짓점.`);
}
function moved(id, pos, rot) {   // 3D에서 끌어 옮긴 뒤
  const n = C.byId(E.scene, id);
  const g = grid();
  n.pos = pos.map((v) => (g ? C.snap(v, g) : v));
  if (rot) n.rot = rot.map((v) => Math.round(v / 15) * 15);
  E.sel = id;
  changed(`옮겼습니다: ${n.name} 위치 ${n.pos.map(fmt).join(", ")} mm.`);
}

// ---- 저장·열기 ----------------------------------------------------------------------------------------------
async function save() {
  const name = $("sceneName").value.trim();
  if (!name) { status("장면 이름을 넣으세요. 저장 폴더 이름이 됩니다.", true); return null; }
  E.scene.name = name;
  const root = C.byId(E.scene, C.rootId(E.scene));
  if (!root.name || root.name === "새 설비") root.name = name;
  const ck = C.check(E.scene);
  if (ck.errors.length) { status(`저장 못 함: 크기가 0이거나 빈 부품 ${ck.errors.length}개. 그 부품을 골라 크기를 넣으세요.`, true); return null; }
  try {
    status("저장·내보내기 중… (삼면도 DXF·STEP·glb를 만드는 데 몇 초 걸립니다)");
    const r = await api("POST", "/api/scene/save", { name, scene: E.scene });
    E.saved = r; E.dirty = false;
    renderSave(); render();
    const bad = r.files.filter((f) => !f.ok).map((f) => f.name);
    status(bad.length ? `저장했지만 ${bad.join(", ")}를 못 만들었습니다. 저장 결과 칸의 이유를 보고 그 부품의 크기·모양을 고친 뒤 다시 저장하세요.`
      : `저장했습니다: ${r.dir}. 부품 ${r.parts}개 · 태그 연결 ${r.tagged}개.`, bad.length > 0);
    await refreshList();
    return r;
  } catch (e) { status("저장 실패: " + e.message + ". 장면 이름에 쓸 수 없는 글자가 있는지 확인하세요.", true); return null; }
}
function renderSave() {
  const r = E.saved, box = $("saveInfo");
  box.innerHTML = "";
  if (!r) { box.textContent = "아직 저장하지 않았습니다."; $("lnkTwin").className = "button hidden"; return; }
  box.appendChild(el("div", {}, `저장 폴더: ${r.dir}`));
  for (const f of r.files) {
    const d = el("div", { class: f.ok ? "" : "warnItem" });
    if (f.ok) d.appendChild(el("a", { href: `/api/scene/file?${new URLSearchParams({ name: r.name, file: f.name })}` }, `${f.label} (${f.kb} KB)`));
    else d.textContent = `${f.label}: 만들지 못함 (${f.error || "이유 모름"}) → 그 부품의 크기·모양을 고친 뒤 다시 저장`;
    box.appendChild(d);
  }
  if (r.no_dwg) box.appendChild(el("div", { class: "small" }, `도면번호 없는 부품 ${r.no_dwg}개: 트윈에서 "(없음: 장면 편집기에서 만든 부품)"으로 보입니다. 도면이 있는 부품이면 그 부품의 [도면번호]를 넣고 다시 저장하세요(손으로 만든 부품이면 그대로 둬도 됨).`));
  if (r.untagged) box.appendChild(el("div", { class: "small" }, `태그 없는 부품 ${r.untagged}개는 트윈에서 원래 색으로 보입니다. 색을 붙이려면 그 부품의 [태그]를 채우고 다시 저장하세요.`));
  const a = $("lnkTwin");
  a.setAttribute("href", r.twin_url);
  a.className = "button primary";
}
async function refreshList() {
  try {
    const r = await api("GET", "/api/scene/list");
    fillSelect($("sceneSel"), r.scenes.length ? r.scenes.map((s) => [s.name, `${s.name} (부품 ${s.parts})`]) : [["", "(저장한 장면 없음)"]]);
    $("btnLoad").disabled = !r.scenes.length;
    $("btnFromAssy").disabled = !r.assembly;
    return r;
  } catch (e) { return null; }
}
async function load(name) {
  name = name || $("sceneSel").value;
  if (!name) { status("열 장면이 없습니다. 먼저 [저장·내보내기]로 저장하세요.", true); return false; }
  try {
    const r = await api("GET", `/api/scene/load?${new URLSearchParams({ name })}`);
    E.scene = r.scene; E.sel = null; E.dirty = false; E.saved = r.saved || null;
    $("sceneName").value = name;
    renderSave(); render(); if (E.view) E.view.fit();
    status(`장면을 열었습니다: ${name}${r.warnings && r.warnings.length ? ` · 확인할 점 ${r.warnings.length}개(태그 없음 등, 그대로 써도 됨)` : ""}.`);
    return true;
  } catch (e) { status("장면 열기 실패: " + e.message + ". 목록에서 다시 고르거나 새 장면으로 시작하세요.", true); return false; }
}
async function fromAssembly() {
  try {
    const r = await api("POST", "/api/scene/from-assembly", {});
    E.scene = r.scene; E.sel = null; E.dirty = true; E.saved = null;
    $("sceneName").value = r.name;
    renderSave(); render(); if (E.view) E.view.fit();
    status(`조립 결과로 장면을 만들었습니다: 부품 ${C.parts(E.scene).length}개. 고친 뒤 [저장·내보내기]를 누르세요.`);
    return true;
  } catch (e) { status("조립 결과에서 시작 못 함: " + e.message + ". 작업대에서 설비 폴더를 열고 [조립 실행]을 먼저 하세요.", true); return false; }
}
function newScene() {
  E.scene = C.newScene($("sceneName").value.trim() || "새 설비"); E.sel = null; E.dirty = false; E.saved = null;
  renderSave(); render(); status("새 장면입니다. [유닛 추가]부터 시작하세요.");
}

function bind() {
  $("btnNew").onclick = newScene;
  $("sceneName").oninput = () => {   // 설비(맨 위) 이름은 따로 고치지 않았으면 장면 이름을 따른다
    const r = C.byId(E.scene, C.rootId(E.scene));
    if (r && (!r.name || r.name === E.scene.name || r.name === "새 설비")) r.name = $("sceneName").value.trim() || r.name;
    E.scene.name = $("sceneName").value.trim() || E.scene.name;
    render();
  };
  $("btnLoad").onclick = () => load();
  $("btnFromAssy").onclick = fromAssembly;
  $("btnSave").onclick = save;
  $("btnAddUnit").onclick = addUnit;
  $("btnAddBox").onclick = () => addPart("box");
  $("btnAddCyl").onclick = () => addPart("cylinder");
  $("btnAddExt").onclick = () => addPart("extrude");
  $("btnDup").onclick = duplicate;
  $("btnDel").onclick = remove;
  $("btnArray").onclick = makeArray;
  $("btnOnTop").onclick = onTop;
  $("btnApply").onclick = applyProps;
  $("btnScale").onclick = applyScale;
  $("btnPickA").onclick = () => startPick("A");
  $("btnPickB").onclick = () => startPick("B");
  for (const id of ["aNode", "aCorner", "bNode", "bCorner", "scLen"]) { $(id).onchange = renderScaleNote; $(id).oninput = renderScaleNote; }
  $("btnModeMove").onclick = () => E.view && E.view.mode("translate");
  $("btnModeRot").onclick = () => E.view && E.view.mode("rotate");
  for (const b of document.querySelectorAll("[data-view]")) b.onclick = () => E.view && E.view.setView(b.dataset.view);
}
async function init() {
  E.scene = C.newScene("새 설비");
  bind();
  try { const st = await api("GET", "/api/state"); E.ver = st.version || ""; $("ver").textContent = E.ver ? "v" + E.ver : ""; } catch (e) { /* 판 번호는 보조 */ }
  await refreshList();
  render();
  if (E.view) E.view.fit();
  if (!E.view) { const n = $("viewNote"); n.textContent = "3D를 그리는 중입니다. 3D 없이도 왼쪽·오른쪽 칸만으로 모든 조작이 됩니다."; n.classList.remove("hidden"); }
}
function attachView(v) {   // editor_view.js가 three.js를 읽은 뒤 부른다
  E.view = v;
  $("viewNote").classList.add("hidden");
  if (E.scene) { render(); v.fit(); }
}
const ED = { E, init, render, select, addUnit, addPart, applyProps, duplicate, makeArray, remove, onTop, applyScale, startPick, picked,
  moved, save, load, fromAssembly, newScene, attachView, refreshList };
if (typeof module !== "undefined") module.exports = ED;
if (typeof window !== "undefined") {
  window.Editor = ED;
  if (!window.__EQTWIN_TEST__) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  }
}
})();
