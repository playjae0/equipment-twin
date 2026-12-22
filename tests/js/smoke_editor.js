// R38(계획서 11 P2): 장면 편집기를 화면 조작만으로 따라가 mock 설비 1대(유닛 2·부품 7)를 쌓고 저장 → 트윈 화면으로 연다.
// node smoke_editor.js <base> <editor.html> <twin.html>
"use strict";
const path = require("path");
const { makeDocument } = require("./dom_stub");
const [base, edHtml, twHtml] = process.argv.slice(2);
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
const realFetch = global.fetch;
const errors = [];
global.fetch = async (p, o) => { const r = await realFetch(base + p, o); if (r.status >= 400) errors.push([p.split("?")[0], r.status]); return r; };
const STATIC = path.resolve(__dirname, "../../eqtwin/ui/static");
(async () => {
  const R = {};
  let doc = makeDocument(edHtml); global.document = doc;
  const ed = require(path.join(STATIC, "editor.js"));
  const C = require(path.join(STATIC, "editor_core.js"));
  const $ = (id) => doc.getElementById(id);
  const click = (id) => $(id).onclick({ target: $(id) });
  const setProps = (o) => { for (const k in o) $(k).value = o[k]; return click("btnApply"); };
  await ed.init();
  R.next0 = $("nextStep").textContent;
  $("sceneName").value = "시험 설비"; $("sceneName").oninput();
  click("btnAddUnit");                                   // U1
  click("btnAddBox");                                    // P1 베이스
  setProps({ pName: "베이스", pSize: "800,500,60", pPos: "400,250,0", pRot: "0,0,0", pTag: "BASE_TEMP", pLabel: "베이스 온도" });
  click("btnAddCyl");                                    // P2 모터
  setProps({ pName: "모터", pSize: "120,200", pTag: "MOTOR_CUR" });
  $("onTopSel").value = "P1"; R.on_top = click("btnOnTop");
  click("btnAddExt");                                    // P3 브래킷
  setProps({ pName: "브래킷", pPos: "100,100,60" });
  $("arrN").value = "3"; $("arrStep").value = "0,150,0"; R.array = (click("btnArray") || []).length;   // P4·P5
  ed.select("U1"); click("btnAddUnit");                  // U2
  click("btnAddBox");                                    // P6 컨베이어
  setProps({ pName: "컨베이어", pSize: "1200,300,100", pPos: "600,800,0", pTag: "CONV_SPEED", pLabel: "컨베이어 속도" });
  R.dup = click("btnDup");                               // P7
  R.bad_size = setProps({ pSize: "0,1,1" });             // 잘못된 값은 막고 이유를 보임
  R.bad_status = $("status").textContent;
  const s = ed.E.scene;
  R.units = s.nodes.filter((n) => n.kind === "unit").length;
  R.parts = C.parts(s).length;
  R.tagged = C.tagged(s).length;
  // 두 점 배율: 컨베이어 폭(앞 아래 왼쪽 → 오른쪽)을 1500 mm로
  $("aNode").value = "P6"; $("aCorner").value = "000"; $("bNode").value = "P6"; $("bCorner").value = "100";
  $("scLen").value = "1500"; $("scScope").value = "";
  const before = C.dist(C.corner(s, "P6", "000"), C.corner(s, "P6", "100"));
  const sc = click("btnScale");
  R.scale_k = sc && sc.k;
  R.scale_before = before;
  R.scale_after = C.dist(C.corner(s, "P6", "000"), C.corner(s, "P6", "100"));
  R.scale_note = $("scaleNote").textContent;
  R.next_before_save = $("nextStep").textContent;
  const r = await ed.save();
  R.saved = !!r;
  R.save = r && { tagged: r.tagged, parts: r.parts, files: r.files.map((f) => [f.name, f.ok]), dir: r.dir, twin_url: r.twin_url };
  R.save_status = $("status").textContent;
  R.next_after = $("nextStep").textContent;
  R.summary = $("summary").textContent;
  const lst = await ed.refreshList();
  R.listed = lst && lst.scenes.map((x) => x.name);
  R.loaded = await ed.load("시험 설비");
  R.loaded_parts = C.parts(ed.E.scene).length;
  // 트윈 화면: 저장 결과의 링크로 연다
  doc = makeDocument(twHtml); global.document = doc;
  class V { constructor() { this.colors = []; } setModel(m) { this.model = m; } setHighlight() {} resetView() {} setView() {} setColors(c) { this.colors.push(c); } }
  global.Viewer = V;
  const tw = require(path.join(STATIC, "twin.js"));
  tw.T.viewer = new V();
  const u = new URL(r.twin_url, base);
  R.twin_open = await tw.openTwin(u.searchParams.get("path"), u.searchParams.get("tags"));
  clearTimeout(tw.T.timer);
  R.twin_parts = tw.T.summary && tw.T.summary.parts;
  R.twin_tagged = tw.T.summary && tw.T.summary.tagged;
  const st = await tw.tick(5);
  R.twin_colored = Object.values(st.nodes).filter((n) => n.color).length;
  R.http_errors = errors;
  console.log(JSON.stringify(R));
  process.exit(0);
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); process.exit(0); });
