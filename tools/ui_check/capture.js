// UI 점검: 처음 쓰는 사람 시나리오를 화면 코드(app.js·twin.js)로 실제 서버에 붙여 따라가며, 상태마다 정적 HTML을 남긴다.
// node capture.js <base URL> <시나리오 A~F> <자료 JSON> <출력 폴더>
// 브라우저가 없는 환경용. 3D 캔버스·끌어다 놓기는 다루지 않는다(사내 브라우저 확인).
"use strict";
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "../..") + "/";
const { makeDocument } = require(ROOT + "tests/js/dom_stub");
const { snapHtml } = require("./snaphtml");
const [base, scen, dataJson, outdir] = process.argv.slice(2);
const D = JSON.parse(fs.readFileSync(dataJson, "utf8"));
fs.mkdirSync(outdir, { recursive: true });
class V { constructor() { this.models = []; } setModel(m) { this.models.push(m); } setHighlight() {} resetView() {} setView() {} setColors() {} }
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {}, location: { href: base + "/" } };
global.Viewer = V;
const realFetch = global.fetch;
const R = { scenario: scen, shots: [], http_errors: [], exceptions: [], steps: [], completed: false };
global.fetch = async (p, o) => {
  const r = await realFetch(base + p, o);
  if (r.status >= 400) R.http_errors.push([(o && o.method) || "GET", p.split("?")[0], r.status]);
  return r;
};
const IDX = ROOT + "eqtwin/ui/static/index.html", TWIN = ROOT + "eqtwin/ui/static/twin.html", EDH = ROOT + "eqtwin/ui/static/editor.html";
let doc;
const pending = [];
const save = (html, name, extra) => {
  const f = path.join(outdir, `${String(R.shots.length + 1).padStart(2, "0")}_${name}.html`);
  R.shots.push(path.basename(f));
  pending.push(inline(snapHtml(doc, html, base, extra)).then((h) => fs.writeFileSync(f, h)));
};
// 그림(도면·겹쳐 보기)을 data URI로 넣는다: 렌더할 때는 서버가 꺼져 있다
async function inline(h) {
  const urls = [...new Set([...h.matchAll(/src="(http[^"]+)"/g)].map((m) => m[1]))];
  for (const u of urls) {
    try {
      const r = await realFetch(u.replace(/&amp;/g, "&"));
      if (!r.ok) { R.http_errors.push(["GET(그림)", u.replace(base, "").split("?")[0], r.status]); continue; }
      const ct = r.headers.get("content-type") || "image/png";
      const b = Buffer.from(await r.arrayBuffer()).toString("base64");
      h = h.split(`src="${u}"`).join(`src="data:${ct.split(";")[0]};base64,${b}"`);
    } catch (e) { R.http_errors.push(["GET(그림)", u, String(e)]); }
  }
  return h;
}
const step = (name, ok, note) => { R.steps.push({ name, ok: !!ok, note: ok ? "" : note || "" }); return ok; };

async function workbench(folder, flow) {
  doc = makeDocument(IDX); global.document = doc;
  const app = require(ROOT + "eqtwin/ui/static/app.js");
  const $ = (id) => doc.getElementById(id);
  const sp = () => (app.S.info ? { sheetPng: `${base}/api/sheet.png?stem=${encodeURIComponent(app.S.stem)}&px=1200` } : null);
  await app.init(); save(IDX, "작업대_처음");
  $("folderPath").value = folder;
  step("폴더 열기", await app.openFolder(folder)); save(IDX, "폴더_연_뒤", sp());
  const stems = app.S.state && app.S.state.drawings ? app.S.state.drawings.map((d) => d.stem) : [];
  const targets = flow.stems ? stems.filter((s) => flow.stems.includes(s)) : stems.slice(0, 1);
  for (const stem of targets) {
    if (app.S.stem !== stem) { await app.selectDrawing(stem); save(IDX, "도면_고름_" + stem, sp()); }
    step("실행 " + stem, await app.runDrawing()); await app.waitRun(3000);
    step("실행 끝 " + stem, app.S.job && app.S.job.status !== "running"); save(IDX, "실행_끝_" + stem, sp());
    if (!flow.parts) continue;
    const p = (app.S.parts || [])[0];
    if (!step("부품 결과 " + stem, !!p)) continue;
    const hasModel = !!p.code && p.code !== "MODEL_FAIL";     // 사람처럼: 모델이 있으면 겹쳐 보기 먼저, 없으면 코드부터
    if (hasModel) { app.showOverlay(p); await new Promise((r) => setTimeout(r, 600)); save(IDX, "겹쳐_보기_" + stem, sp()); }
    await app.showCode(p); save(IDX, "코드_고치기_" + stem, sp());
    const ta = $("partDetail").children.find((c) => c.tagName === "TEXTAREA");
    step("다시 돌리기 " + stem, await app.rerunCode(p.part, ta ? ta.value : "")); save(IDX, "다시_돌린_뒤_" + stem, sp());
    const p2 = (app.S.parts || []).find((x) => x.part === p.part);
    if (!hasModel && p2 && p2.code && p2.code !== "MODEL_FAIL") { app.showOverlay(p2); await new Promise((r) => setTimeout(r, 600)); save(IDX, "겹쳐_보기_" + stem, sp()); }
  }
  if (flow.assembly) {
    if (!step("조립 단추", typeof app.runAssembly === "function", "작업대에 조립 실행이 없음")) return null;
    step("조립 실행", await app.runAssembly()); save(IDX, "조립_끝", sp());
    const link = app.S.assembly && app.S.assembly.twin_url;
    if (!step("트윈으로 가는 길", !!link, "조립 결과에서 트윈 화면으로 가는 링크가 없음")) return null;
    return link;
  }
  return null;
}

async function twin(link, tags) {
  doc = makeDocument(TWIN); global.document = doc;
  const tw = require(ROOT + "eqtwin/ui/static/twin.js");
  const $ = (id) => doc.getElementById(id);
  tw.T.viewer = new V();
  if (link) {
    const u = new URL(link, base);
    global.location = { search: u.search, href: u.href };
    global.window.location = global.location;
    await tw.init(); await new Promise((r) => setTimeout(r, 800));
  } else { await tw.init(); save(TWIN, "트윈_처음"); }
  if (!tw.T.summary && D.twin_glb) { $("twinPath").value = D.twin_glb; $("twinTags").value = tags || ""; step("장면 열기", await tw.openTwin(D.twin_glb, tags)); }
  clearTimeout(tw.T.timer);
  step("장면", !!tw.T.summary); save(TWIN, "트윈_연_뒤");
  const first = tw.T.keys && tw.T.keys[1] ? tw.T.keys[1] : (tw.T.keys || [])[0];
  if (step("노드 클릭", !!first)) { await tw.select(first); save(TWIN, "트윈_노드_클릭"); }
  clearTimeout(tw.T.timer);
}

// 시나리오 F(계획서 11 P2): 장면 편집기만으로 설비 1대(유닛 2·부품 7)를 쌓고 두 점 배율·태그 → 저장 → 트윈
async function editor() {
  doc = makeDocument(EDH); global.document = doc;
  const ed = require(ROOT + "eqtwin/ui/static/editor.js");
  const $ = (id) => doc.getElementById(id);
  const click = (id) => $(id).onclick({ target: $(id) });
  const props = (o) => { for (const k in o) $(k).value = o[k]; return click("btnApply"); };
  await ed.init(); save(EDH, "편집기_처음");
  $("sceneName").value = "시험 설비"; $("sceneName").oninput();
  click("btnAddUnit"); save(EDH, "유닛_더한_뒤");
  click("btnAddBox");
  step("베이스 값", props({ pName: "베이스", pSize: "800,500,60", pPos: "400,250,0", pTag: "BASE_TEMP", pLabel: "베이스 온도" }));
  click("btnAddCyl"); step("모터 값", props({ pName: "모터", pSize: "120,200", pTag: "MOTOR_CUR", pLabel: "모터 전류" }));
  $("onTopSel").value = "P1"; step("위에 올리기", click("btnOnTop"));
  click("btnAddExt"); step("브래킷 값", props({ pName: "브래킷", pPos: "100,100,60" }));
  $("arrN").value = "3"; $("arrStep").value = "0,150,0"; step("배열", (click("btnArray") || []).length === 2);
  save(EDH, "부품_쌓은_뒤");
  ed.select("U1"); click("btnAddUnit"); click("btnAddBox");
  step("컨베이어 값", props({ pName: "컨베이어", pSize: "1200,300,100", pPos: "600,800,0", pTag: "CONV_SPEED", pLabel: "컨베이어 속도" }));
  step("복제", !!click("btnDup"));
  props({ pSize: "0,1,1" }); save(EDH, "잘못된_크기");
  $("aNode").value = "P6"; $("aCorner").value = "000"; $("bNode").value = "P6"; $("bCorner").value = "100"; $("scLen").value = "1500";
  $("aNode").onchange({}); save(EDH, "두_점_고른_뒤");
  step("배율 맞추기", !!click("btnScale")); save(EDH, "배율_맞춘_뒤");
  // 계획서 11 P3: 설비 한 대 더(배치·간격·겹침), 밑그림 그림 깔고 두 점으로 크기 맞춤
  const eq2 = click("btnAddEq"); click("btnAddUnit"); click("btnAddBox");
  step("둘째 설비 부품", props({ pName: "포장기", pSize: "900,700,1100", pPos: "450,350,0", pTag: "PACK_TEMP", pLabel: "포장기 온도" }));
  ed.select(eq2); props({ pPos: "1000,200,0" }); save(EDH, "설비_겹침");
  ed.select(eq2); props({ pPos: "4200,200,0" });
  step("설비 옮기기(겹침 풀림)", !require(ROOT + "eqtwin/ui/static/editor_core.js").layout(ed.E.scene).some((x) => x.overlap));
  if (D.underlay_png) {
    const ul = await ed.uploadUnderlay(path.basename(D.underlay_png), fs.readFileSync(D.underlay_png));
    step("밑그림 올리기", ul === 0);
    $("ulFace").value = "floor"; $("ulPos").value = "-500,-1500,0"; $("ulOpacity").value = "0.5";
    $("ulA").value = "100,600"; $("ulB").value = "1100,600"; $("ulLen").value = "5000";
    step("밑그림 크기 맞춤", !!ed.applyUnderlay()); save(EDH, "밑그림_맞춘_뒤");
  }
  const r = await ed.save();
  step("저장", !!r && r.files.every((f) => f.ok)); save(EDH, "저장_뒤");
  return r ? r.twin_url : null;
}

(async () => {
  try {
    if (scen === "A") await workbench(D.voron, { parts: true });
    else if (scen === "B") await workbench(D.cr10, { parts: true, stems: D.cr10_stems });
    else if (scen === "C") await workbench(D.voron, { parts: true });
    else if (scen === "D") { const link = await workbench(D.assy, { stems: D.assy_stems, assembly: true }); if (link) await twin(link, null); }
    else if (scen === "E") await twin(null, "");
    else if (scen === "F") { const link = await editor(); if (step("트윈으로 가는 길", !!link)) await twin(link, null); }
    R.completed = R.steps.every((s) => s.ok) && R.steps.length > 0;
  } catch (e) { R.exceptions.push(String(e && e.stack || e).split("\n").slice(0, 3).join(" | ")); }
  await Promise.all(pending);
  fs.writeFileSync(path.join(outdir, "flow.json"), JSON.stringify(R, null, 1));
  console.log(JSON.stringify({ scenario: scen, completed: R.completed, shots: R.shots.length, http_errors: R.http_errors.length, exceptions: R.exceptions.length }));
  process.exit(0);
})();
