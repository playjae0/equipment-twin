// R17 도면 고르기의 DWG 변환 실패 표시: 서버 없이 fetch를 흉내 낸다.
// node smoke_convert.js <index.html> → 결과 JSON 한 줄
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel() {} setInstances() {} setHighlight() {} resetView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
let mode = "partial";
const json = (code, body) => ({ ok: code < 400, status: code, statusText: "", json: async () => body });
const SURVEY = (convert) => ({
  folder: "설비 A", src: "C:/x", files: [{ file: "a.dxf", stem: "a", verdict: "auto", reasons: [], frames: [], crops: [] }],
  counts: { files: 1, selected: 1, auto: 1, needs_region: 0, hard: 0 }, queue: [], proposed_group: null,
  prep: { sheets: [{ file: "a.dxf" }] }, saved_prep: null, convert,
});
global.fetch = async (p) => {
  if (p === "/api/survey") {
    if (mode === "all") return json(400, { error: "DWG 2개 중 2개를 DXF로 바꾸지 못함: b.dwg DWG_NO_OUTPUT — 변환 기록 x" });
    if (mode === "none") return json(200, SURVEY(null));
    return json(200, SURVEY({ total: 2, ok: 1, codes: { DWG_OK: 1, DWG_NO_OUTPUT: 1 },
      message: "DWG 2개 중 1개를 DXF로 바꾸지 못함: b.dwg DWG_NO_OUTPUT", failed: [{ file: "b.dwg", code: "DWG_NO_OUTPUT" }] }));
  }
  return json(200, {});
};
const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const $ = (id) => doc.getElementById(id);
(async () => {
  const R = {};
  $("folderPath").value = "C:/x";
  mode = "partial";
  await app.surveyFolder();
  R.partial_err = $("status").className === "err";
  R.partial_status = $("status").textContent;
  R.partial_head = $("pickHead").textContent;
  R.partial_msg = $("pickMsg").textContent;
  mode = "all";
  await app.surveyFolder();
  R.all_err = $("status").className === "err";
  R.all_status = $("status").textContent;
  mode = "none";
  await app.surveyFolder();
  R.none_err = $("status").className === "err";
  console.log(JSON.stringify(R));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); });
