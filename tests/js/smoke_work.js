// 작업대 흐름 시험: 폴더 열기 → 도면 그림 위 마우스 끌기로 영역 → 저장 → 실행 → 단계 표시 → 3D 모델 받기.
// node smoke_work.js <서버 URL> <시험 세트 폴더> <index.html>
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, folder, htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
const views = [];
class ViewerStub { constructor() { this.models = []; } setModel(m) { this.models.push(m); } setInstances() {} setHighlight() {} resetView() {} setView(v) { views.push(v); } }
const winL = {};
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); } };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = (p, opt) => realFetch(base + p, opt);
const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const fire = (el, t, e) => (el.listeners[t] || []).forEach((f) => f(e));

(async () => {
  const R = {};
  await app.init();
  R.open = await app.openFolder(folder);
  R.drawings = S.state.drawings.length;
  await app.selectDrawing("m07_flange");
  R.stem = S.stem;
  R.kinds = S.kinds.join(",");
  const [x0, y0, x1, y1] = S.info.extent;
  // 마우스 끌기(stub에는 화면 변환이 없어 clientX·clientY를 도면 좌표로 씀, y는 -y)
  const svg = $("sheet");
  fire(svg, "mousedown", { clientX: x0 + 1, clientY: -(y1 - 1) });
  fire(svg, "mousemove", { clientX: (x0 + x1) / 2, clientY: -((y0 + y1) / 2) });
  (winL.mouseup || []).forEach((f) => f({}));
  R.drag_added = S.regions.length;
  R.drag_box_ok = S.regions.length === 1 && S.regions[0].box[0] < S.regions[0].box[2] && S.regions[0].box[1] < S.regions[0].box[3];
  app.addRegion([x1 - 1, y0 + 1, (x0 + x1) / 2 + 1, (y0 + y1) / 2 - 1], "part");
  app.editRegion(1, "label", "P1");
  R.dirty = S.dirty;
  R.saved = await app.saveRegions();
  R.saved_n = S.regions.length;
  R.saved_label = S.regions[1].label;
  R.badge = $("drawList").children.some((r) => r.textContent.includes("m07_flange"));
  R.run = await app.runDrawing();
  if (S.timer) { clearTimeout(S.timer); S.timer = null; }
  const j = await app.waitRun(600);
  R.status = j.status;
  R.stages = (j.stages || []).map((s) => s.status).join(",");
  R.stage_rows = $("stageList").children.length;
  R.instances = (S.model.instances || []).length;
  R.viewer_got_model = S.viewer.models.some((m) => (m.instances || []).length > 0);
  await app.refreshModel();
  await new Promise((r) => setTimeout(r, 300));
  R.downloads = $("downloads").children.length;
  R.next = $("nextStep").textContent;
  R.run_head = $("runHead").textContent;
  app.removeRegion(0);
  await app.saveRegions();
  R.after_remove = S.regions.length;
  console.log(JSON.stringify(R));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); process.exit(1); });
