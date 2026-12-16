// 작업대 화면 시나리오 시험: node smoke_ui.js <서버 URL> <설비 폴더> <index.html>
// app.js를 실제 작업대 서버에 붙여 사람 조작 순서대로 돌리고, 확인 결과를 JSON 한 줄로 출력한다.
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, folder, htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
const viewerLog = { setModel: [], setInstances: 0, highlight: [], reset: 0 };
class ViewerStub {
  constructor() { this.onPick = null; }
  setModel(m) { viewerLog.setModel.push({ meshes: Object.keys(m.meshes).length, inst: m.instances.length, joints: m.joints.length }); }
  setInstances(list) { viewerLog.setInstances += 1; viewerLog.lastInst = list; }
  setHighlight(u) { viewerLog.highlight.push(u.slice()); }
  resetView() { viewerLog.reset += 1; }
}
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = (p, opt) => realFetch(base + p, opt);

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const R = {};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const failed = () => $("status").className === "err";

(async () => {
  await app.init();
  R.init_ok = !failed();
  R.folders = $("folderSel").children.length - 1;

  // 1) 열기·실행
  $("folderPath").value = folder;
  await app.openFolder();
  R.open_ok = !failed() && S.state.opened === true;
  R.sheets = S.sheets.length;
  R.svg_nodes = $("svg").querySelectorAll("polyline").length;
  R.unit_rows = $("unitList").children.length;
  R.queue_rows = $("queueList").children.length;
  R.q_count_text = $("qCount").textContent;
  R.model = viewerLog.setModel[viewerLog.setModel.length - 1];
  R.summary_text = $("summary").textContent.length > 0;

  // 2) 명세 목록에서 유닛 선택 → 도면·3D 동시 강조
  await app.selectUnit("U02");
  const hl = $("svg").querySelectorAll("[data-unit]").filter((n) => n.classList.contains("hl"));
  R.select_2d_hl = hl.length;
  R.select_2d_only_unit = hl.every((n) => n.dataset.unit === "U02");
  R.select_3d_hl = viewerLog.highlight[viewerLog.highlight.length - 1];
  R.select_json_has_name = "name" in JSON.parse($("unitJson").value);

  // 3) 도면 클릭(가장 작은 유닛 상자 중심) → 같은 유닛 선택
  const d = S.sheetData[S.sheet];
  let best = null;
  for (const u of d.units) for (const bb of u.bboxes) {
    const a = (bb[2] - bb[0]) * (bb[3] - bb[1]);
    if (!best || a < best.a) best = { a, u: u.unit, cx: (bb[0] + bb[2]) / 2, cy: (bb[1] + bb[3]) / 2 };
  }
  const vb = S.vb, k = Math.max(vb[2] / 800, vb[3] / 600);
  const ox = vb[0] + (vb[2] - 800 * k) / 2, oy = vb[1] + (vb[3] - 600 * k) / 2;
  app.pickSheet({ clientX: (best.cx - ox) / k, clientY: (-best.cy - oy) / k });
  await sleep(50);
  R.pick_2d_expected = best.u; R.pick_2d_got = S.unit;

  // 4) 3D 클릭 → 유닛 선택 · 빈 곳 클릭 → 선택 해제
  S.viewer.onPick({ key: "U03", unit: "U03" });
  await sleep(50);
  R.pick_3d_got = S.unit;
  R.pick_3d_2d_hl = $("svg").querySelectorAll("[data-unit]").filter((n) => n.classList.contains("hl")).length
    + Object.values(S.sheetData).length * 0;
  S.viewer.onPick(null);
  await sleep(50);
  R.pick_none_cleared = S.unit === null && viewerLog.highlight[viewerLog.highlight.length - 1].length === 0;

  // 5) 사람 확인 큐: S08·S20 답 → 다시 실행 → 반영
  app.switchTab("queue");
  const before = S.state.summary.human_queue;
  const answers = {
    "S08|unit:U02": { name: "X GANTRY BEAM", function_class: "linear_axis" },
    "S20|unit:U02": { type: "prismatic", axis: [1.0, 0.0, 0.0] },
  };
  for (const [key, out] of Object.entries(answers)) {
    S.qkey = key;
    $("qJson").value = JSON.stringify(out);
    await app.saveAnswer();
  }
  R.answer_saved = S.state.answers;
  // 잘못된 답은 검사에서 거른다
  S.qkey = "S20|unit:U05";
  $("qJson").value = JSON.stringify({ type: "screw", axis: [0, 1, 0] });
  await app.saveAnswer();
  R.bad_answer_rejected = $("qMsg").className.includes("err");
  $("qJson").value = "{ 깨진 JSON";
  await app.saveAnswer();
  R.bad_json_rejected = $("qMsg").className.includes("err");

  await app.rerun();
  R.rerun_ok = !failed();
  R.queue_before = before; R.queue_after = S.state.summary.human_queue;
  const u2 = S.spec.spec.units.find((u) => u.id === "U02");
  R.u02_name = u2.name; R.u02_joint = u2.joint.type;
  R.applied_rows = S.queue.filter((q) => q.applied).length;
  R.joint_sliders = $("joints").querySelectorAll("input").length;

  // 6) 관절 슬라이더 → 서버 행렬로 3D 갱신
  const nInst = viewerLog.setInstances;
  const sl = $("joints").querySelectorAll("input")[0];
  if (sl) {
    sl.value = String(Number(sl.attrs.max) * 0.5 + Number(sl.attrs.min) * 0.5 + 10);
    sl.oninput();
    await sleep(400);
  }
  R.pose_updates = viewerLog.setInstances - nInst;
  R.pose_q = S.q;

  // 7) 명세 편집 → 적용 → 되돌리기 → 다시 적용
  await app.selectUnit("U01");
  const f = JSON.parse($("unitJson").value);
  f.name = "BASE FRAME EDITED";
  $("unitJson").value = JSON.stringify(f);
  await app.applyEdit();
  R.edit_ok = !failed();
  let u1 = S.spec.units.find((u) => u.id === "U01");
  R.edit_name = u1.name; R.edit_human = u1.human;
  await app.undoEdit();
  u1 = S.spec.units.find((u) => u.id === "U01");
  R.undo_name = u1.name; R.undo_human = u1.human;
  $("unitJson").value = JSON.stringify(f);
  await app.applyEdit();
  R.edits = S.state.edits;
  // 잘못된 편집(없는 부모)은 거절되고 명세는 그대로
  const bad = Object.assign({}, f, { parent: "U99" });
  $("unitJson").value = JSON.stringify(bad);
  await app.applyEdit();
  R.bad_edit_rejected = $("unitMsg").className.includes("err") && S.state.edits === R.edits;
  R.files = S.state.files;

  // 8) 원위치
  await app.homePose();
  R.home_reset = viewerLog.reset > 0;
  console.log(JSON.stringify(R));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); process.exit(1); });
