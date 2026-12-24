// 공용 3D 도구 줄(작업대·트윈·장면 편집기가 같은 모듈을 씀): 그림 받기, 불투명도, 단면 보기.
// 작은 아이콘 단추 세 개. 불투명·단면은 누르면 바로 옆에 조절 칸이 열린다.
// 그리는 쪽(viewer.js의 Viewer, editor_view.js의 three.js)이 adapter를 준다:
//   capture() → PNG data URL, setOpacity(0.1~1), setSection(axis "x"|"y"|"z"|null, frac 0~1, flip)
"use strict";

function attach3dTools(head, adapter, name) {
  const mk = (tag, attrs, text) => {
    const e = document.createElement(tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text) e.textContent = text;
    return e;
  };
  const box = mk("span", { class: "tools3d" });
  const bCap = mk("button", { type: "button", class: "ico", title: "지금 보이는 3D를 PNG 그림으로 받기" }, "⤓");
  const bOp = mk("button", { type: "button", class: "ico", title: "비쳐 보기(불투명도)" }, "◐");
  const bSec = mk("button", { type: "button", class: "ico", title: "단면 보기" }, "⊘");
  const pOp = mk("span", { class: "t3Pop hidden" });
  const rOp = mk("input", { type: "range", min: "10", max: "100", value: "100", title: "불투명도 %" });
  pOp.appendChild(rOp);
  const pSec = mk("span", { class: "t3Pop hidden" });
  const sAx = mk("select", { title: "자르는 축" });
  for (const [v, t] of [["", "끔"], ["x", "X"], ["y", "Y"], ["z", "Z"]]) {
    const o = mk("option", { value: v }, t); o.value = v; sAx.appendChild(o);
  }
  const rPos = mk("input", { type: "range", min: "0", max: "100", value: "50", title: "자르는 위치(외곽 범위의 %)" });
  const bFlip = mk("button", { type: "button", class: "ico", title: "남기는 쪽 바꾸기" }, "⇄");
  pSec.appendChild(sAx); pSec.appendChild(rPos); pSec.appendChild(bFlip);
  for (const e of [bCap, bOp, bSec, pOp, pSec]) box.appendChild(e);
  rOp.value = "100"; rPos.value = "50";
  head.appendChild(box);

  let flip = false;
  const toggle = (pop, btn) => {
    const open = pop.classList.contains("hidden");
    pop.classList.toggle("hidden", !open);
    btn.classList.toggle("on", open);
  };
  const sec = () => {
    const ax = sAx.value || null;
    bSec.classList.toggle("act", !!ax);
    adapter.setSection(ax, Number(rPos.value) / 100, flip);
  };
  bOp.onclick = () => toggle(pOp, bOp);
  bSec.onclick = () => toggle(pSec, bSec);
  rOp.oninput = () => {
    const v = Number(rOp.value) / 100;
    bOp.classList.toggle("act", v < 1);
    adapter.setOpacity(v);
  };
  sAx.onchange = sec;
  rPos.oninput = sec;
  bFlip.onclick = () => { flip = !flip; bFlip.classList.toggle("on", flip); sec(); };
  bCap.onclick = () => {
    const url = adapter.capture();
    if (!url) return;
    const a = mk("a");
    const t = new Date(), p = (n) => String(n).padStart(2, "0");
    a.download = `${name || "eqtwin_3d"}_${t.getFullYear()}${p(t.getMonth() + 1)}${p(t.getDate())}_${p(t.getHours())}${p(t.getMinutes())}${p(t.getSeconds())}.png`;
    a.href = url;
    document.body.appendChild(a); a.click(); if (a.remove) a.remove();
  };
  return { box, capture: bCap, opacity: rOp, opacityBtn: bOp, sectionBtn: bSec, axis: sAx, pos: rPos, flip: bFlip };
}

if (typeof window !== "undefined") window.attach3dTools = attach3dTools;
if (typeof module !== "undefined") module.exports = { attach3dTools };
