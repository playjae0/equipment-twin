// R20 LLM 작업자 방식 화면 시나리오: 도면을 끌어다 놓으면 LLM이 바로 일하고, 과정(도구·이유·그림)이 쌓이고,
// 끝나면 단계 막대 ⑤ 내려받기. 끝난 뒤 지시를 쓰면 ④ → [지시 반영해 이어서 하기] → 다시 ⑤.
// node smoke_agent.js <서버 URL> <대본 세트 폴더(truth.json 있음)> <index.html>
// 대본 LLM의 정답(truth.json)은 올림 폴더에 시험 장치가 넣는다(사내에서는 사내 LLM이 이 역할). 결과는 JSON 한 줄.
"use strict";
const fs = require("fs");
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, folder, htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel(m) { this.m = m; } setInstances() {} setHighlight() {} resetView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = async (p, opt) => {
  if (p === "/api/agent/start" && opt && opt.body) {
    const dst = JSON.parse(opt.body).path;
    if (dst && !fs.existsSync(path.join(dst, "truth.json"))) fs.copyFileSync(path.join(folder, "truth.json"), path.join(dst, "truth.json"));
  }
  return realFetch(base + p, opt);
};

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const failed = () => $("status").className === "err";
const lit = () => doc.root.querySelectorAll(".flowHl");
const fileOf = (p) => new File([fs.readFileSync(p)], path.basename(p));

async function main() {
  const R = {};
  await app.init();
  R.init_ok = !failed();
  R.mode = S.mode;
  R.start_step = S.flow && S.flow.step;
  R.start_todo = S.flow && S.flow.todo;
  R.labels = [1, 2, 3, 4, 5].map((i) => $("flow" + i).textContent);
  const files = fs.readdirSync(folder).filter((f) => /\.(dxf|dwg)$/i.test(f)).sort().map((f) => fileOf(path.join(folder, f)));
  await app.handleDrop({ files });
  R.uploaded = S.lastUpload.files;
  R.started = !!S.lastUpload.opened;
  R.err = failed() ? $("status").textContent : null;
  R.tab = app.curTab();
  R.running_step = S.flow && S.flow.step;
  const st = await app.agentWait();
  R.end = st.result && st.result.end;
  R.final_step = S.flow && S.flow.step;
  R.final_done = !!(S.flow && S.flow.done);
  R.final_todo = S.flow && S.flow.todo;
  R.flow_bar = [1, 2, 3, 4, 5].map((i) => $("flow" + i).className);
  const rows = $("agentSteps").children;
  R.rows = rows.length;
  R.rows_with_why = rows.filter((r) => r.children.some((c) => c.className === "why" && c.textContent.startsWith("이유: "))).length;
  R.thumbs = rows.reduce((a, r) => a + r.children.filter((c) => c.tagName === "IMG").length, 0);
  const withImg = rows.find((r) => r.children.some((c) => c.tagName === "IMG"));
  if (withImg) withImg.click();
  R.img_shown = !$("agentImg").classList.contains("hidden") && /\/api\/agent\/img\/\d+\/\d+\.png$/.test($("agentImg").getAttribute("src") || "");
  R.model_instances = S.model ? (S.model.instances || []).length : 0;
  R.links = $("agentFiles").children.filter((c) => c.tagName === "A").map((a) => a.getAttribute("download"));
  R.report_shown = !$("agentReport").classList.contains("hidden");
  R.end_line = $("status").textContent;
  // 끝난 뒤 지시 → ④
  $("agentInstr").value = "조립도 유닛 이름은 부품표 이름으로";
  await $("btnAgentInstr").click();
  R.instr_msg = $("agentMsg").textContent;
  R.after_instr_step = S.flow && S.flow.step;
  const hl = lit();
  R.after_instr_act = hl.length === 1 ? hl[0].id : `노란 테두리 ${hl.length}개`;
  if (hl.length === 1) await hl[0].click();
  const st2 = await app.agentWait();
  R.cont_run = st2.run;
  R.cont_instructions = st2.instructions;
  R.cont_end = st2.result && st2.result.end;
  R.cont_final_step = S.flow && S.flow.step;
  // 방식 바꾸기
  $("optMode").value = "sites";
  $("optMode").onchange();
  R.sites_labels = [1, 2, 3, 4, 5].map((i) => $("flow" + i).textContent);
  console.log(JSON.stringify(R));
}

main().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); });
