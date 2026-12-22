// dom_stub 상태 → 원래 HTML에 끼워 넣은 정적 HTML(캡처용).
"use strict";
const fs = require("fs");
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const VOID = new Set(["INPUT", "IMG", "BR"]);
function ser(e, base) {
  if (e.tagName === "#TEXT") return esc(e._text);
  const tag = e.tagName.toLowerCase();
  let a = "";
  const attrs = Object.assign({}, e.attrs);
  if (e.className) attrs.class = e.className;
  for (const k in attrs) {
    if (k.startsWith("on")) continue;
    let v = attrs[k];
    if ((k === "src" || k === "href") && v.startsWith("/")) v = base + v;
    a += ` ${k}="${esc(v)}"`;
  }
  if (tag === "input") return `<input${a} value="${esc(e.value || attrs.value || "")}">`;
  if (tag === "select") {   // 고른 값을 selected로 옮긴다
    const opts = e.children.map((c) => {
      const v = c.attrs.value != null ? c.attrs.value : c._text;
      return `<option value="${esc(v)}"${String(v) === String(e.value) ? " selected" : ""}>${esc(c._text)}</option>`;
    }).join("");
    return `<select${a}>${opts}</select>`;
  }
  if (tag === "textarea") return `<textarea${a}>${esc(e.value || "")}</textarea>`;
  if (VOID.has(e.tagName)) return `<${tag}${a}>`;
  return `<${tag}${a}>${esc(e._text)}${e.children.map((c) => ser(c, base)).join("")}</${tag}>`;
}
const DYN = ["drawList", "regionList", "stageList", "partList", "partDetail", "downloads", "summary", "sheetName", "runHead", "ver",
  "status", "regionMsg", "nodeInfo", "stateList", "twinWarnings", "twinSummary", "folderSel", "regionKind",
  "nextStep", "assyInfo", "twinLink", "btnTwinPause", "sheetWrap", "tabSheet", "tabDetail",
  "tree", "selHead", "sizeHelp", "scaleNote", "saveInfo", "viewNote", "lnkTwin", "sceneSel", "onTopSel", "aNode", "aCorner",
  "bNode", "bCorner", "scScope", "pGrade", "layoutInfo", "ulSel", "ulFace", "ulNote", "ulPreview", "refSel"];
function snapHtml(doc, htmlPath, base, extra) {
  let html = fs.readFileSync(htmlPath, "utf8");
  // CSS는 파일 내용을 그대로 넣는다(렌더할 때 서버가 꺼져 있다)
  const css = fs.readFileSync(require("path").join(require("path").dirname(htmlPath), "style.css"), "utf8");
  html = html.replace(/<link rel="stylesheet" href="\/static\/style.css">/, `<style>\n${css}\n</style>`)
    .replace(/<script[^>]*><\/script>/g, "");
  for (const id of DYN) {
    const e = doc.byId[id]; if (!e) continue;
    const re = new RegExp(`(<(\\w+)([^>]*)\\sid="${id}"([^>]*)>)([\\s\\S]*?)(</\\2>)`);
    const cls = e.className ? ` class="${esc(e.className)}"` : "";
    html = html.replace(re, (m, open, tag, a1, a2, inner, close) => {
      let attrs = e.className ? `${a1.replace(/\sclass="[^"]*"/, "")} id="${id}"${a2.replace(/\sclass="[^"]*"/, "")}${cls}` : `${a1} id="${id}"${a2}`;
      if (e.attrs.href) attrs = attrs.replace(/\shref="[^"]*"/, "") + ` href="${esc(e.attrs.href)}"`;
      if (e.attrs.src) attrs = attrs.replace(/\ssrc="[^"]*"/, "") + ` src="${esc(e.attrs.src.startsWith("/") ? base + e.attrs.src : e.attrs.src)}"`;
      const body = e.tagName === "SELECT" ? ser(e, base).replace(/^<select[^>]*>|<\/select>$/g, "")
        : e._text || e.children.length ? esc(e._text) + e.children.map((c) => ser(c, base)).join("") : inner;
      return `<${tag}${attrs}>${body}${close}`;
    });
  }
  for (const id of Object.keys(doc.byId)) {
    const e = doc.byId[id]; if (!e || e.tagName !== "INPUT" || !e.value) continue;
    html = html.replace(new RegExp(`(<input[^>]*id="${id}")([^>]*)>`), (m, a1, a2) => `${a1}${a2.replace(/\svalue="[^"]*"/, "")} value="${esc(e.value)}">`);
  }
  // 화면 코드가 바꾼 단추의 누를 수 있음(disabled) 상태를 옮긴다
  for (const id of ["btnAssembly", "btnRun", "btnDup", "btnDel", "btnArray", "btnOnTop", "btnApply", "btnLoad", "btnFromAssy", "btnScale", "btnPickA", "btnPickB",
    "btnUlDel", "btnUlApply"]) {
    const e = doc.byId[id]; if (!e) continue;
    const off = e.disabled === true || (e.attrs && "disabled" in e.attrs);
    html = html.replace(new RegExp(`<button([^>]*)id="${id}"([^>]*)>`), (m, a1, a2) =>
      `<button${a1.replace(/\sdisabled(="[^"]*")?/, "")}id="${id}"${a2.replace(/\sdisabled(="[^"]*")?/, "")}${off ? " disabled" : ""}>`);
  }
  if (extra && extra.sheetPng) html = html.replace(/<svg id="sheet"[^>]*><\/svg>/,
    `<img id="sheetImg" src="${extra.sheetPng}" style="position:absolute;inset:0;width:100%;height:100%;object-fit:contain">`);
  html = html.replace(/<canvas id="edCanvas"([^>]*)><\/canvas>/, `<div id="edCanvas"$1 style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;border:1px solid #99a;color:var(--muted, #333)">3D 캔버스(이 캡처에서는 그리지 않음)</div>`);
  html = html.replace(/<canvas id="viewer"([^>]*)><\/canvas>/, `<div id="viewer"$1 style="display:flex;align-items:center;justify-content:center;border:1px solid #99a;color:var(--muted, #333)">3D 캔버스(이 캡처에서는 그리지 않음)</div>`);
  if (extra && extra.dark) html = html.replace("<html", '<html data-theme="dark"');
  return html;
}
module.exports = { snapHtml };
