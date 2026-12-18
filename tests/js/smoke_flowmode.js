// R24 워크플로우 방식 화면 시나리오: 도면을 끌어다 놓으면 첫 장이 돌고 ② 영역 확인에서 멈춘다.
// 영역 표·상자(추가·지우기)를 다룬 뒤 [영역 확정하고 계속] → ⑤ 내려받기. 결과는 JSON 한 줄.
// node smoke_flowmode.js <서버 URL> <도면 폴더> <index.html>
"use strict";
const fs = require("fs");
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, folder, htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel(m) { this.m = m; } setInstances() {} setHighlight() {} resetView() {} setView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = async (p, opt) => realFetch(base + p, opt);

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const failed = () => $("status").className === "err";
const lit = () => doc.root.querySelectorAll(".flowHl");
const fileOf = (p) => new File([fs.readFileSync(p)], path.basename(p));
const count = (node, tag, cls) => {
  let n = 0;
  const walk = (e) => { for (const c of e.children || []) { if (c.tagName === tag && (!cls || (c.className || "").split(" ").includes(cls))) n++; walk(c); } };
  walk(node);
  return n;
};

async function main() {
  const R = {};
  await app.init();
  R.init_ok = !failed();
  R.mode = S.mode;
  R.tab = app.curTab();
  R.start_step = S.flow && S.flow.step;
  R.labels = [1, 2, 3, 4, 5].map((i) => $("flow" + i).textContent);
  const files = fs.readdirSync(folder).filter((f) => /\.(dxf|dwg)$/i.test(f)).sort().map((f) => fileOf(path.join(folder, f)));
  await app.handleDrop({ files });
  R.uploaded = S.lastUpload.files;
  R.started = !!S.lastUpload.opened;
  R.err = failed() ? $("status").textContent : null;
  const st = await app.flowWait();
  R.stop_status = st.status;
  R.stop_step = S.flow && S.flow.step;
  const hl = lit();
  R.stop_hl = hl.length === 1 ? hl[0].id : `노란 테두리 ${hl.length}개`;
  R.region_rows = S.fRegions.length;
  R.rects = count($("svg"), "RECT", "rgn");
  R.box_enabled = !$("btnFlowBox").disabled;
  // 상자 하나 더 그리기 → 표에 한 줄, 지우기 → 원래대로
  await $("btnFlowBox").click();
  const [x0, y0, x1, y1] = S.fSheet.extents;
  await app.finishBox([x0, y0, x0 + (x1 - x0) / 10, y0 + (y1 - y0) / 10]);
  R.added = S.fRegions.length;
  R.added_view = S.fRegions[S.fRegions.length - 1].view;
  app.flowEditRegion(S.fRegions.length - 1, "delete");
  R.after_delete = S.fRegions.length;
  // 노란 테두리(영역 확정하고 계속)를 누른다
  const hl2 = lit();
  if (hl2.length === 1) await hl2[0].click();
  const st2 = await app.flowWait();
  R.end_status = st2.status;
  R.end_error = st2.error;
  R.end_step = S.flow && S.flow.step;
  R.end_done = !!(S.flow && S.flow.done);
  R.plan_lines = $("flowPlan").children.length;
  R.verify_lines = $("flowVerify").children.length - 1;
  R.calls_text = $("flowCalls").textContent;
  R.links = $("flowFiles").children.filter((c) => c.tagName === "A").map((a) => a.getAttribute("download"));
  R.model_instances = S.model ? (S.model.instances || []).length : 0;
  R.end_line = $("status").textContent;
  console.log(JSON.stringify(R));
}

main().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); });
