// 화면 로직(app.js) 시험용 최소 DOM. 실제 브라우저가 없는 CI에서 app.js를 실제 서버에 붙여 돌린다.
"use strict";
const fs = require("fs");

class ClassList {
  constructor(el) { this.el = el; }
  _get() { return (this.el.className || "").split(/\s+/).filter(Boolean); }
  contains(c) { return this._get().includes(c); }
  add(c) { if (!this.contains(c)) this.el.className = this._get().concat([c]).join(" "); }
  remove(c) { this.el.className = this._get().filter((x) => x !== c).join(" "); }
  toggle(c, on) { if (on === undefined) on = !this.contains(c); on ? this.add(c) : this.remove(c); return on; }
}

class Elem {
  constructor(tag, doc) {
    this.tagName = tag.toUpperCase(); this.ownerDocument = doc; this.children = []; this.parentNode = null;
    this.attrs = {}; this.dataset = {}; this.style = {}; this.className = ""; this._text = "";
    this.classList = new ClassList(this); this.listeners = {}; this.value = ""; this.checked = false;
  }
  get id() { return this.attrs.id || ""; }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === "class") this.className = String(v);
    if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(v);
  }
  getAttribute(k) { return k === "class" ? this.className : (this.attrs[k] ?? null); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  get firstChild() { return this.children[0] || null; }
  get nextSibling() {
    if (!this.parentNode) return null;
    const s = this.parentNode.children; return s[s.indexOf(this) + 1] || null;
  }
  set innerHTML(v) { if (v !== "") throw new Error("stub: innerHTML only clears"); this.children = []; this._text = ""; }
  get innerHTML() { return ""; }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  click() { if (this.onclick) return this.onclick({ target: this }); }
  matches(sel) {
    let m;
    if ((m = /^\[data-([\w-]+)\]$/.exec(sel))) return m[1].replace(/-(\w)/g, (_, c) => c.toUpperCase()) in this.dataset;
    if ((m = /^\.([\w-]+)$/.exec(sel))) return this.classList.contains(m[1]);
    if ((m = /^#([\w-]+)$/.exec(sel))) return this.id === m[1];
    return this.tagName === sel.toUpperCase();
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (e) => { for (const c of e.children) { if (c.matches(sel)) out.push(c); walk(c); } };
    walk(this); return out;
  }
  closest(sel) { let e = this; while (e) { if (e.matches && e.matches(sel)) return e; e = e.parentNode; } return null; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 600 }; }
  getContext() { return null; }
}

function makeDocument(htmlPath) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const doc = { byId: {}, tabs: [], listeners: {} };
  doc.root = new Elem("body", doc);
  doc.createElement = (t) => new Elem(t, doc);
  doc.createElementNS = (_ns, t) => new Elem(t, doc);
  doc.createTextNode = (t) => { const e = new Elem("#text", doc); e.textContent = t; return e; };
  doc.body = doc.root;
  // index.html의 id를 모두 만든다(없는 id를 app.js가 찾으면 오류)
  for (const m of html.matchAll(/<(\w+)[^>]*\sid="([\w-]+)"[^>]*>/g)) {
    const e = new Elem(m[1], doc); e.setAttribute("id", m[2]);
    const chk = /type="checkbox"/.test(m[0]) && /\schecked/.test(m[0]);
    e.checked = chk; doc.byId[m[2]] = e; doc.root.appendChild(e);
  }
  for (const m of html.matchAll(/<button class="([^"]*)" data-tab="(\w+)"/g)) {
    const b = new Elem("button", doc); b.setAttribute("class", m[1]); b.setAttribute("data-tab", m[2]);
    doc.tabs.push(b); doc.root.appendChild(b);
  }
  doc.getElementById = (id) => {
    const e = doc.byId[id];
    if (!e) throw new Error("index.html에 없는 id: " + id);
    return e;
  };
  doc.querySelectorAll = (sel) => (sel === ".tab" ? doc.tabs : doc.root.querySelectorAll(sel));
  doc.addEventListener = (t, f) => { (doc.listeners[t] = doc.listeners[t] || []).push(f); };
  return doc;
}

module.exports = { Elem, makeDocument };
