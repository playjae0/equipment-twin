// 끌어다 놓기·파일 올리기 시나리오 시험: node smoke_upload.js <서버 URL> <설비 폴더 A> <설비 폴더 B> <index.html> [유닛 0개 DXF]
// 브라우저가 drop 이벤트로 주는 DataTransfer·FileSystemEntry를 흉내 내 app.js의 올리기 흐름을 실제 서버에 붙여 돌린다.
"use strict";
const fs = require("fs");
const path = require("path");
const { makeDocument } = require("./dom_stub");

const [base, dirA, dirB, htmlPath, noUnitDxf] = process.argv.slice(2);
const doc = makeDocument(htmlPath);
class ViewerStub { setModel() {} setInstances() {} setHighlight() {} resetView() {} }
global.document = doc;
global.window = { __EQTWIN_TEST__: true, devicePixelRatio: 1, addEventListener() {} };
global.Viewer = ViewerStub;
const realFetch = global.fetch;
let uploads = 0;
global.fetch = (p, opt) => { if (p.startsWith("/api/upload/file")) uploads += 1; return realFetch(base + p, opt); };

const app = require(path.resolve(__dirname, "../../eqtwin/ui/static/app.js"));
const S = app.S;
const $ = (id) => doc.getElementById(id);
const failed = () => $("status").className === "err";

const fileOf = (p, rel) => {
  const f = new File([fs.readFileSync(p)], path.basename(p));
  if (rel) Object.defineProperty(f, "webkitRelativePath", { value: rel });
  return f;
};
const drawings = (d) => fs.readdirSync(d).filter((n) => /\.(dxf|dwg)$/i.test(n)).sort().map((n) => path.join(d, n));
// FileSystemEntry 흉내. readEntries는 2개씩 나눠 준다(실제 브라우저도 한 번에 다 주지 않음).
const fileEntry = (p) => ({ isFile: true, isDirectory: false, name: path.basename(p), file: (ok) => ok(fileOf(p)) });
const dirEntry = (name, kids) => ({
  isFile: false, isDirectory: true, name,
  createReader() { let i = 0; return { readEntries(ok) { const b = kids.slice(i, i + 2); i += 2; setTimeout(() => ok(b), 1); } }; },
});
const item = (entry, file) => ({ kind: "file", webkitGetAsEntry: () => entry, getAsFile: () => file || null });
const txt = path.join(path.dirname(htmlPath), "style.css");   // 도면이 아닌 파일

(async () => {
  const R = {};
  await app.init();
  R.init_ok = !failed();
  const before = S.lastUpload;

  // 1) 파일 여러 개 + 도면 아닌 파일 1개를 놓음 → 설비 1대로 올리고 바로 실행
  const filesA = drawings(dirA);
  let dt = { items: filesA.map((p) => item(fileEntry(p))).concat([item(fileEntry(txt))]) };
  await app.handleDrop(dt);
  R.files_ok = !failed() && S.state && S.state.opened === true;
  R.files_up = S.lastUpload.files; R.files_expected = filesA.length;
  R.files_groups = S.lastUpload.groups; R.files_skipped = S.lastUpload.skipped;
  R.files_units = S.state.summary.units; R.files_sheets = S.sheets.length;
  R.files_opened_upload = S.state.src === S.lastUpload.paths[0];

  // 2) 폴더 1개(하위에 설비 2대 + 빈 폴더)를 놓음 → 설비 2대 올림, 첫 설비 실행, 목록에 둘 다
  const tree = dirEntry("line1", [
    dirEntry("eqA", drawings(dirA).map(fileEntry)),
    dirEntry("eqB", drawings(dirB).map(fileEntry)),
    dirEntry("empty", []),
  ]);
  dt = { items: [item(tree)] };
  await app.handleDrop(dt);
  R.dir_ok = !failed() && S.state.opened === true;
  R.dir_groups = S.lastUpload.groups;
  R.dir_paths = S.lastUpload.paths.map((p) => path.basename(p));
  R.dir_opened_first = S.state.src === S.lastUpload.paths[0];
  const opts = $("folderSel").children.map((o) => o.textContent);
  R.list_upload_rows = opts.filter((t) => t.startsWith("올림: ")).length;
  R.status_rest = $("status").textContent.includes("나머지 1대");

  // 3) 같은 이름을 다시 놓으면 기존 폴더에 섞지 않고 새 폴더(_2)
  await app.handleDrop({ items: [item(dirEntry("eqA", drawings(dirA).map(fileEntry)))] });
  R.rename_ok = !failed() && path.basename(S.lastUpload.paths[0]) === "eqA_2";

  // 4) 도면이 아닌 파일만 놓으면 올리지 않고 이유 표시
  const nUp = uploads;
  await app.handleDrop({ items: [item(fileEntry(txt))] });
  R.reject_nodraw = failed() && uploads === nUp && $("status").textContent.includes(".dwg");

  // 5) [폴더 올리기] 선택창 결과(webkitRelativePath) → 설비 1대
  const picked = drawings(dirB).map((p) => fileOf(p, "pickB/" + path.basename(p)));
  await app.onPicked({ files: picked, value: "x" });
  R.picker_ok = !failed() && S.state.opened === true && path.basename(S.state.src) === "pickB";

  // 6) DataTransfer.items 없이 files만 주는 브라우저
  await app.handleDrop({ files: drawings(dirA).map((p) => fileOf(p)) });
  R.files_only_ok = !failed() && S.state.opened === true;
  // 7) 유닛 0개로 끝나는 도면 → 예외 없이 열림, 3D 비움, 막힌 단계를 오류 줄로 표시
  if (noUnitDxf) {
    await app.handleDrop({ files: [fileOf(noUnitDxf)] });
    // R13: 조사에서 자동 가능이 아니면 도면 고르기에서 멈춘다 → 사람이 체크를 켜고 저장·실행
    R.nounit_verdict = S.survey && S.survey.files.map((f) => f.verdict).join(",");
    if (!S.lastUpload.opened) {
      R.nounit_stopped_at_pick = S.flowMode === "pick" && S.flow && S.flow.step <= 3;
      R.nounit_pick_hl = S.flow && S.flow.act && S.flow.act.tagName === "INPUT" && S.flow.todo.includes("체크");
      for (const f of S.survey.files) if (!S.pickDraft.sheets.some((x) => x.file === f.file)) app.togglePick(f.file, true);
      await app.savePick();
    }
    R.nounit_opened = S.state.opened === true && !!(S.state.summary || {}).no_units;
    R.nounit_status = failed() && $("status").textContent.includes("NO_UNITS") && $("status").textContent.includes("다시 만들기");
    R.nounit_empty3d = !!S.model && (S.model.instances || []).length === 0;
    R.nounit_flow = S.flow && { step: S.flow.step, blocked: S.flow.blocked, why: S.flow.why, todo: S.flow.todo, act: S.flow.act ? S.flow.act.id : null };
  }
  R.total_uploads = uploads;
  console.log(JSON.stringify(R));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e && e.stack || e) })); process.exit(1); });
