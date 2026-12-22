// R30: twin.js를 실제 서버에 붙여 돌린다(WebGL 대신 뷰어 흉내). node smoke_twin.js <base> <twin.html> <glb> <tags>
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");
const [base, htmlPath, glb, tags] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub {
  constructor() { this.colors = []; this.hl = []; this.model = null; }
  setModel(m) { this.model = m; } resetView() {} setView() {}
  setColors(c) { this.colors.push(c); } setHighlight(h) { this.hl.push(h); }
}
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
global.fetch = (p, o) => realFetch(base + p, o);
const tw = require(path.resolve(__dirname, "../../eqtwin/ui/static/twin.js"));
const $ = (id) => doc.getElementById(id);
(async () => {
  const R = {};
  tw.T.viewer = new ViewerStub();
  R.open = await tw.openTwin(glb, tags);
  clearTimeout(tw.T.timer);
  R.instances = tw.T.viewer.model ? tw.T.viewer.model.instances.length : 0;
  R.warn_text = $("twinWarnings").textContent;
  const s0 = await tw.tick(0);
  const c0 = JSON.stringify(tw.T.viewer.colors[tw.T.viewer.colors.length - 1]);
  const s1 = await tw.tick(13);
  const c1 = JSON.stringify(tw.T.viewer.colors[tw.T.viewer.colors.length - 1]);
  R.states0 = Object.fromEntries(Object.entries(s0.nodes).map(([k, v]) => [k, v.state]));
  R.states1 = Object.fromEntries(Object.entries(s1.nodes).map(([k, v]) => [k, v.state]));
  R.colors_changed = c0 !== c1;
  R.colored = Object.keys(JSON.parse(c1)).sort();
  await tw.select("U1.P2");
  R.info = $("nodeInfo").textContent;
  R.hl = tw.T.viewer.hl[tw.T.viewer.hl.length - 1];
  R.state_rows = $("stateList").children.length;
  R.open_no_tags = await tw.openTwin(glb, "");
  clearTimeout(tw.T.timer);
  R.warn_no_tags = $("twinWarnings").textContent;
  R.open_bad = await tw.openTwin(path.join(path.dirname(glb), "nothing.glb"), "");
  R.bad_status = $("status").textContent;
  console.log(JSON.stringify(R));
  process.exit(0);
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); process.exit(0); });
