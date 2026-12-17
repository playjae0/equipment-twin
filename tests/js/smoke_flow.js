// R13 처음 쓰는 사람 시나리오: 화면 위쪽 단계 막대의 안내 글자와 노란 테두리(.flowHl) 하나만 따라
// 섞인 도면 폴더(mock D2) 1대를 끌어다 놓기부터 3D까지 낸다.
// node smoke_flow.js <서버 URL> <D2 폴더> <index.html> <정답 범위 JSON {file: box}>
//   - 시험 장치가 하는 일은 셋뿐: (1) 도면 파일을 끌어다 놓기, (2) 노란 테두리가 목록(select)이면 하나뿐인 설비 고르기,
//     (3) 노란 테두리가 도면(svg)이면 정답 범위로 상자 그리기(사람 눈 대신). 그 밖에는 노란 테두리를 누르기만 한다.
//   - mock LLM의 정답 자료(labels.json)는 올림 폴더에 시험 장치가 넣는다(사내에서는 사내 LLM이 이 역할).
// 결과는 JSON 한 줄.
"use strict";
const fs = require("fs");
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, folder, htmlPath, cropArg, variant] = process.argv.slice(2);
// variant "redraw": 제안 범위를 믿지 않는 사람 — 안내 문장의 둘째 선택([상자 그리기]로 다시 그리기)을 따른다
const crops = JSON.parse(cropArg || "{}");
const doc = makeDocument(htmlPath);
class ViewerStub { setModel() {} setInstances() {} setHighlight() {} resetView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
let labelsPut = 0;
global.fetch = async (p, opt) => {
  // 올림 폴더를 처음 조사할 때 mock LLM 정답 자료를 넣는다
  if (p === "/api/survey" && opt && opt.body) {
    const dst = JSON.parse(opt.body).path;
    if (dst && !fs.existsSync(path.join(dst, "labels.json"))) {
      fs.copyFileSync(path.join(folder, "labels.json"), path.join(dst, "labels.json"));
      labelsPut += 1;
    }
  }
  return realFetch(base + p, opt);
};

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const failed = () => $("status").className === "err";

const fileOf = (p) => new File([fs.readFileSync(p)], path.basename(p));

function lit() { return doc.root.querySelectorAll(".flowHl"); }

async function main() {
  const R = { steps: [], clicks: 0, draws: 0, selects: 0, todos: [], stuck: null };
  $("optFixture").checked = true;   // 시험 환경: mock LLM이 정답 자료를 씀(사내 LLM 연결에 해당)
  await app.init();
  R.init_ok = !failed();
  R.start_step = S.flow && S.flow.step;
  R.start_todo = S.flow && S.flow.todo;
  // (1) 끌어다 놓기: 폴더 안 도면 전부
  const files = fs.readdirSync(folder).filter((f) => /\.(dxf|dwg)$/i.test(f)).sort().map((f) => fileOf(path.join(folder, f)));
  await app.handleDrop({ files });
  R.uploaded = S.lastUpload.files;
  R.after_drop_opened = !!S.lastUpload.opened;
  R.after_drop_step = S.flow && S.flow.step;
  R.labels_put = labelsPut;
  R.survey_counts = S.survey && S.survey.counts;
  R.draft_after_drop = S.pickDraft && S.pickDraft.sheets.length;
  const seen = {};
  for (let i = 0; i < 120; i++) {
    const f = S.flow;
    if (!f) { R.stuck = "단계 막대 없음"; break; }
    if (!R.steps.includes(f.step)) R.steps.push(f.step);
    if (R.todos.length < 40 && R.todos[R.todos.length - 1] !== f.todo) R.todos.push(f.todo);
    if (f.done) break;
    const hl = lit();
    if (hl.length !== 1) { R.stuck = `노란 테두리 ${hl.length}개: ${f.todo} ${f.why}`; break; }
    const e = hl[0];
    const sig = f.todo + "|" + (e.id || e.tagName);
    seen[sig] = (seen[sig] || 0) + 1;
    if (seen[sig] > 4) { R.stuck = "같은 안내 반복: " + f.todo; break; }
    if (e.tagName === "SELECT") {
      const opt = e.children.find((o) => o.attrs.value);
      if (!opt) { R.stuck = "목록이 비었음"; break; }
      e.value = opt.attrs.value; R.selects += 1;
      if (e.onchange) e.onchange();
      app.renderFlow();
    } else if (e.id === "svg") {
      const box = S.pickFile && crops[S.pickFile];
      if (!box) { R.stuck = "도면에 그릴 상자를 모름: " + f.todo; break; }
      await app.finishBox(box); R.draws += 1;
    } else if (variant === "redraw" && e.id === "btnCropOk") {
      if (!f.todo.includes("[범위 상자 그리기]")) { R.stuck = "다시 그리기 안내 없음"; break; }
      R.redraw_clicks = (R.redraw_clicks || 0) + 1;
      await $("btnBox").click();
    } else {
      R.clicks += 1;
      await e.click();
    }
    if (failed()) R.last_error = $("status").textContent;
  }
  const st = S.state || {};
  const s = st.summary || {};
  R.final_step = S.flow && S.flow.step;
  R.final_done = !!(S.flow && S.flow.done);
  R.final_todo = S.flow && S.flow.todo;
  R.flow_bar = [1, 2, 3, 4, 5].map((i) => $("flow" + i).className);
  R.units = s.units;
  R.verify = `${s.verify_ok}/${s.verify_sheets}`;
  R.queue_left = S.queue.filter((q) => !q.applied).length;
  R.prep = s.prep || null;
  R.src = st.src;
  R.work = st.work;
  R.answers = st.answers;
  R.model_instances = S.model ? (S.model.instances || []).length : 0;
  console.log(JSON.stringify(R));
}

main().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); });
