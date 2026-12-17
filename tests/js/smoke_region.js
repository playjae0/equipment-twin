// R12 도면 고르기·상자 그리기·제안 카드 시나리오 시험.
// node smoke_region.js <mode> <서버 URL> <폴더> <index.html> [상자 JSON]
//   pick  : D2 섞인 폴더 → [도면 고르기] → 처리 가능성 표 → 영역 지정 필요 도면에 상자 → 저장·실행
//   cards : 정답을 낮은 신뢰도로 내는 mock LLM → 큐 → 카드 [OK]만 눌러 큐 0·자동 다시 실행 (+건너뛰기)
//   box   : S02를 사람 자리로 → 큐 항목 고르고 도면에 뷰 상자 그리기 → [다시 실행] → 자기 대조 통과
// 결과는 JSON 한 줄. 마우스 끌기는 finishBox(상자 좌표)로 대신한다(좌표 변환은 브라우저 점검표에서 확인).
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [mode, base, folder, htmlPath, boxArg] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel() {} setInstances() {} setHighlight() {} resetView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = (p, opt) => realFetch(base + p, opt);

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const failed = () => $("status").className === "err";
const openQ = () => S.queue.filter((q) => !q.applied && !q.answered);

async function pick(R) {
  const crop = JSON.parse(boxArg);   // {file, box}
  $("folderPath").value = folder;
  await app.surveyFolder();
  R.survey_ok = !failed() && !!S.survey;
  R.rows = $("pickList").children.length;
  R.files = S.survey.files.length;
  R.badges = $("pickList").querySelectorAll(".badge").map((b) => b.textContent);
  R.tab_pick = !$("tabPick").classList.contains("hidden");
  R.proposed = S.pickDraft.sheets.length;
  // 고르기 해제·다시 고르기
  const other = S.survey.files.find((f) => !f.selected);
  if (other) { app.togglePick(other.file, true); R.toggle_on = S.pickDraft.sheets.length; app.togglePick(other.file, false); }
  R.toggle_back = S.pickDraft.sheets.length;
  // 영역 지정: 도면 미리보기 → 상자 모드 → 상자
  await app.showPickFile(crop.file);
  R.preview_lines = $("svg").querySelectorAll("polyline").length;
  R.box_enabled = !$("btnBox").disabled;
  app.setBoxMode(true);
  R.box_mode = S.boxMode && $("btnBox").classList.contains("on");
  await app.finishBox(crop.box);
  R.box_ok = !failed();
  const sh = S.pickDraft.sheets.filter((x) => x.file === crop.file);
  R.draft_crop = sh.length === 1 ? sh[0].crop : null;
  R.crop_drawn = $("svg").querySelectorAll(".crop").length;
  R.row_verdict = (S.survey.files.find((f) => f.file === crop.file) || {}).verdict;
  // 저장·실행
  await app.savePick();
  R.run_ok = !failed() && S.state && S.state.opened === true;
  R.units = S.state.summary.units;
  R.prep_sheets = (S.state.summary.prep || {}).sheets;
  R.prep_cropped = (S.state.summary.prep || {}).cropped;
  R.verify = `${S.state.summary.verify_ok}/${S.state.summary.verify_sheets}`;
  R.box_off_after = !S.boxMode;
}

async function cards(R) {
  $("folderPath").value = folder;
  $("optLlm").value = "mock";
  $("optFixture").checked = true;
  await app.openFolder();
  R.open_ok = S.state && S.state.opened === true;
  R.queue_before = openQ().length;
  R.can_ok = S.queue.filter((q) => q.can_ok).length;
  app.switchTab("queue");
  app.showQueue(openQ()[0].key);
  R.card_text = $("qCard").textContent;
  R.ok_enabled = !$("btnOk").disabled;
  R.edit_closed = !$("qEdit").open;
  // 건너뛰기 → 다른 항목, 고치기 → JSON 열림
  const first = S.qkey;
  app.skipCard();
  R.skip_moves = S.qkey !== first;
  app.fixCard();
  R.fix_opens = $("qEdit").open === true;
  let clicks = 0, reran = false;
  while (openQ().length && clicks < 200) {
    if (!S.qkey || !openQ().find((q) => q.key === S.qkey)) app.showQueue(openQ()[0].key);
    const before = S.state;
    await app.okAnswer();
    clicks += 1;
    if (failed()) { R.ok_error = $("status").textContent; break; }
    if (S.state !== before && S.state.summary) { reran = true; break; }
  }
  R.ok_clicks = clicks;
  R.reran = reran;
  R.queue_after = openQ().length;
  R.units = S.state.summary.units;
  R.verify = `${S.state.summary.verify_ok}/${S.state.summary.verify_sheets}`;
  R.status = $("status").textContent;
}

async function box(R) {
  const views = JSON.parse(boxArg);   // {scope: [{bbox, kind}]}
  $("folderPath").value = folder;
  await app.openFolder();
  R.open_ok = S.state && S.state.opened === true;
  R.units_before = S.state.summary.units;
  const s02 = S.queue.filter((q) => q.site === "S02" && !q.answered);
  R.s02_items = s02.length;
  let boxes = 0;
  for (const q of s02) {
    app.showQueue(q.key);
    await new Promise((r) => setTimeout(r, 30));     // showQueue가 도면을 바꾸면 그리기 기다림
    if (S.sheet !== q.sheet) { S.sheet = q.sheet; }
    R.box_enabled = !$("btnBox").disabled;
    R.kind_shown = !$("boxKind").classList.contains("hidden");
    app.setBoxMode(true);
    for (const v of views[q.scope]) {
      $("boxKind").value = v.kind;
      await app.finishBox(v.bbox);
      if (failed()) { R.box_error = $("status").textContent; break; }
      boxes += 1;
    }
    R.card_after_box = $("qCard").textContent;
  }
  R.boxes = boxes;
  app.setBoxMode(false);
  await app.rerun();
  R.rerun_ok = !failed();
  R.units = S.state.summary.units;
  R.queue_after = openQ().length;
  R.verify = `${S.state.summary.verify_ok}/${S.state.summary.verify_sheets}`;
}

(async () => {
  const R = { mode };
  try {
    await app.init();
    R.init_ok = !failed();
    await ({ pick, cards, box })[mode](R);
  } catch (e) { R.fatal = String(e && e.stack || e); }
  console.log(JSON.stringify(R));
})();
