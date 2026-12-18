// 폴더 열기의 DWG 변환 실패 표시: 서버 없이 fetch를 흉내 낸다.
// node smoke_convert.js <index.html> → 결과 JSON 한 줄
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [htmlPath] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel() {} setInstances() {} setHighlight() {} resetView() {} setView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
let mode = "partial";
const json = (code, body) => ({ ok: code < 400, status: code, statusText: "", json: async () => body });
const STATE = (convert, drawings) => ({ version: "x", opened: true, src: "C:/x", dxf_dir: "C:/w", convert,
  drawings: drawings || [{ stem: "a", file: "a.dxf", kb: 1, regions: 0, model: false, answer: false }] });
const EMPTY = { meshes: {}, instances: [], bounds: null, joints: [] };
global.fetch = async (p) => {
  if (p === "/api/open") {
    if (mode === "all") return json(400, { error: "DWG 2개 중 2개를 DXF로 바꾸지 못함: b.dwg DWG_NO_OUTPUT" });
    if (mode === "none") return json(200, STATE(null));
    if (mode === "empty") return json(200, STATE(null, []));
    return json(200, STATE({ total: 2, ok: 1, codes: { DWG_OK: 1, DWG_NO_OUTPUT: 1 },
      message: "DWG 2개 중 1개를 DXF로 바꾸지 못함: b.dwg DWG_NO_OUTPUT", failed: [{ file: "b.dwg", code: "DWG_NO_OUTPUT" }] }));
  }
  if (p.startsWith("/api/sheet/info")) return json(200, { extent: [0, 0, 100, 50], px: 512 });
  if (p.startsWith("/api/regions")) return json(200, { regions: [], kinds: ["view", "part"] });
  if (p.startsWith("/api/run/state")) return json(200, { status: "none", stages: [] });
  if (p.startsWith("/api/model")) return json(200, EMPTY);
  return json(200, {});
};
const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const $ = (id) => doc.getElementById(id);
(async () => {
  const R = {};
  mode = "partial";
  R.partial_ret = await app.openFolder("C:/x");
  R.partial_err = $("status").className === "err";
  R.partial_status = $("status").textContent;
  R.partial_list = $("drawList").children.length;
  mode = "all";
  R.all_ret = await app.openFolder("C:/x");
  R.all_err = $("status").className === "err";
  R.all_status = $("status").textContent;
  mode = "empty";
  R.empty_ret = await app.openFolder("C:/x");
  R.empty_status = $("status").textContent;
  mode = "none";
  R.none_ret = await app.openFolder("C:/x");
  R.none_err = $("status").className === "err";
  R.none_stem = app.S.stem;
  console.log(JSON.stringify(R));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); });
