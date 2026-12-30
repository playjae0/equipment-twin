// 가상 예시 유닛의 형상. 단위 mm, 위쪽이 +Z.
const UNIT = (() => {
  const T = THREE, PI = Math.PI;
  const box = (w, d, h, x, y, z) => new T.BoxGeometry(w, d, h).translate(x, y, z + h / 2);
  const cyl = (r, l, ax, x, y, z, n = 40) => {
    const g = new T.CylinderGeometry(r, r, l, n);
    if (ax === "x") g.rotateZ(PI / 2); if (ax === "z") g.rotateX(PI / 2);
    return g.translate(x, y, z);
  };
  const hole = (x, y, r) => { const p = new T.Path(); p.absarc(x, y, r, 0, PI * 2, true); return p; };
  const slot = (x, y, l, w) => { // 세로 긴 구멍
    const p = new T.Path(), r = w / 2, k = l / 2 - r;
    p.moveTo(x - r, y - k); p.absarc(x, y - k, r, PI, 0, false); p.lineTo(x + r, y + k); p.absarc(x, y + k, r, 0, PI, false); p.lineTo(x - r, y - k); return p;
  };
  const hslot = (x, y, l, w) => {
    const p = new T.Path(), r = w / 2, k = l / 2 - r;
    p.moveTo(x - k, y - r); p.lineTo(x + k, y - r); p.absarc(x + k, y, r, -PI / 2, PI / 2, false); p.lineTo(x - k, y + r); p.absarc(x - k, y, r, PI / 2, PI * 1.5, false); return p;
  };
  const rr = (w, h, r, holes = []) => {
    const s = new T.Shape(), a = w / 2, b = h / 2;
    s.moveTo(-a + r, -b); s.lineTo(a - r, -b); if (r) s.absarc(a - r, -b + r, r, -PI / 2, 0, false); s.lineTo(a, b - r); if (r) s.absarc(a - r, b - r, r, 0, PI / 2, false);
    s.lineTo(-a + r, b); if (r) s.absarc(-a + r, b - r, r, PI / 2, PI, false); s.lineTo(-a, -b + r); if (r) s.absarc(-a + r, -b + r, r, PI, PI * 1.5, false);
    s.holes = holes; return s;
  };
  const poly = (pts, holes = []) => { const s = new T.Shape(pts.map(p => new T.Vector2(p[0], p[1]))); s.holes = holes; return s; };
  const YZ = new T.Matrix4().set(0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1); // (x,y,돌출) → (y,z,x)
  const XZ = new T.Matrix4().set(1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1);
  const ext = (s, d, pl, x, y, z) => {
    const g = new T.ExtrudeGeometry(s, { depth: d, bevelEnabled: false, curveSegments: 18 });
    if (pl === "yz") g.applyMatrix4(YZ); if (pl === "xz") g.applyMatrix4(XZ);
    return g.translate(x, y, z);
  };
  const merge = list => {
    const P = [], N = [];
    for (let g of list) { if (g.index) g = g.toNonIndexed(); for (const v of g.attributes.position.array) P.push(v); for (const v of g.attributes.normal.array) N.push(v); }
    const o = new T.BufferGeometry(); o.setAttribute("position", new T.Float32BufferAttribute(P, 3)); o.setAttribute("normal", new T.Float32BufferAttribute(N, 3));
    o.computeBoundingBox(); return o;
  };
  const four = (x, y, r) => [hole(x, y, r), hole(-x, y, r), hole(x, -y, r), hole(-x, -y, r)];

  const baseS = rr(600, 260, 12, [...four(284, 114, 6), ...four(140, 114, 5), hslot(-60, 0, 90, 26), hslot(70, 0, 90, 26)]);
  const tableS = rr(200, 220, 10, [...four(86, 96, 4.5), ...four(60, 60, 3.4), ...four(60, 20, 3.4), hole(0, 0, 13), ...four(86, 60, 4.5)]);
  const tableN = rr(200, 220, 10, [...four(86, 96, 4.5), ...four(60, 60, 3.4), ...four(60, 20, 3.4), ...four(86, 60, 4.5)]); // 가운데 구멍이 빠진 판
  const supS = (() => { // 앞에서 본 지지대: 발 + 둥근 머리
    const s = new T.Shape(); s.moveTo(-56, 0); s.lineTo(56, 0); s.lineTo(56, 13); s.lineTo(32, 13); s.lineTo(30, 28); s.absarc(0, 28, 30, 0, PI, false); s.lineTo(-32, 13); s.lineTo(-56, 13); s.lineTo(-56, 0);
    s.holes = [hole(0, 28, 17)]; return s;
  })();
  const brS = (() => { // 옆면 윤곽: 직선과 원호로만 이어진 S자 곡선
    const k = 2, X0 = 157.317, Y0 = 124.098, q = d => d * PI / 180, s = new T.Shape();
    const a = (cx, cy, r, a0, a1, cw) => s.absarc((cx - X0) * k - 25, (cy - Y0) * k, r * k, q(a0), q(a1), cw);
    s.moveTo(-25, 0); s.lineTo(-25, (163.018 - Y0) * k); a(160.317, 163.018, 3, 180, 90, true); a(174.317, 163.018, 3, 90, 7.07, true);
    a(200.137, 164.122, 22.994, 187.07, 204.08, false); a(145.857, 139.862, 36.46, 24.08, 0, true); s.lineTo(25, 0); s.lineTo(-25, 0);
    s.holes = [hole(6.6, 24, 4.2), slot(-5, 60.8, 25.2, 8.2)]; return s;
  })();
  const thread = () => { const p = [new T.Vector2(0, -172)]; for (let z = -172; z <= 172; z += 4) p.push(new T.Vector2((z / 4) % 2 ? 8 : 6.6, z)); p.push(new T.Vector2(0, 172)); return new T.LatheGeometry(p, 28).rotateZ(PI / 2).translate(-2, 0, 44); };
  const sup = x => p => p ? [ext(supS, 28, "yz", x, 0, 16), ...ring(x + 3, 17, 10.5, 22)] : [box(28, 112, 13, x + 14, 0, 16), box(28, 60, 45, x + 14, 0, 29)];
  const ring = (x, R, r, l) => { const s = new T.Shape(); s.absarc(0, 0, R - .05, 0, PI * 2, false); s.holes = [hole(0, 0, r)]; return [ext(s, l, "yz", x, 0, 44)]; };

  const D = [
    ["base", "베이스 판", 1, "TU-01-001", 0xb2b7bc, p => p ? [ext(baseS, 16, "xy", 0, 0, 0)] : [box(600, 260, 16, 0, 0, 0)], baseS, 0],
    ["bed", "레일 받침", 2, "TU-01-002", 0x9ba2a8, p => [85, -85].flatMap(y => p ? [ext(rr(500, 30, 2, [-210, -140, -70, 0, 70, 140, 210].map(x => hole(x, 11, 2.6))), 16, "xy", 0, y, 16)] : [box(500, 30, 16, 0, y, 16)]), null, 20],
    ["rail", "직선 레일", 2, "구매품", 0xe1e4e6, p => [85, -85].flatMap(y => p ? [ext(poly([[-7.5, 0], [7.5, 0], [7.5, 5], [5.4, 7], [5.4, 9], [7.5, 11], [7.5, 15], [-7.5, 15], [-7.5, 11], [-5.4, 9], [-5.4, 7], [-7.5, 5]]), 470, "yz", -240, y, 32)] : [box(470, 15, 15, -5, y, 32)]), null, 45],
    ["block", "레일 블록", 4, "구매품", 0x5f666d, p => [85, -85].flatMap(y => [-75, 35].flatMap(x => p ? [ext(poly([[-17, 0], [-9, 0], [-9, 11], [9, 11], [9, 0], [17, 0], [17, 26], [-17, 26]]), 44, "yz", x - 22, y, 37), box(5, 32, 22, x - 24.5, y, 39), box(5, 32, 22, x + 24.5, y, 39)] : [box(54, 34, 26, x, y, 37)])), null, 70],
    ["screw", "볼스크류", 1, "구매품", 0xe9ebec, p => p ? [thread(), cyl(5, 36, "x", -190, 0, 44), cyl(16, 34, "x", -20, 0, 44), box(16, 50, 32, -4, 0, 31)] : [cyl(8, 370, "x", -20, 0, 44, 16), box(40, 44, 32, -12, 0, 31)], null, 55],
    ["table", "이송 판", 1, "TU-01-004", 0xcfd3d7, p => p ? [ext(p === 2 ? tableN : tableS, 14, "xy", -20, 0, 63)] : [box(200, 220, 14, -20, 0, 63)], tableS, 105],
    ["supA", "지지대 앞", 1, "TU-01-008", 0x8b9299, sup(-200), supS, 60],
    ["supB", "지지대 뒤", 1, "TU-01-008", 0x8b9299, sup(174), supS, 60],
    ["motor", "모터", 1, "구매품", 0x2e3236, p => p ? [ext(poly([[-26, -18], [-18, -26], [18, -26], [26, -18], [26, 18], [18, 26], [-18, 26], [-26, 18]]), 52, "yz", -304, 0, 44), ext(rr(56, 56, 5), 6, "yz", -252, 0, 44), cyl(22, 12, "x", -310, 0, 44), cyl(5, 12, "x", -241, 0, 44), box(24, 22, 11, -284, 0, 70), cyl(4, 14, "x", -302, 0, 76)] : [box(70, 54, 54, -281, 0, 17)], null, 75],
    ["coup", "커플링", 1, "", 0xb9bdc1, p => p ? [cyl(15, 11, "x", -230, 0, 44), cyl(12, 7, "x", -221, 0, 44), cyl(15, 11, "x", -212, 0, 44)] : [cyl(15, 30, "x", -221, 0, 44, 20)], null, 90],
    ["br", "조절 브래킷", 1, "", 0xdadde0, p => p ? [ext(brS, 4, "yz", -64, 0, 77), ext(brS, 4, "yz", 20, 0, 77), box(80, 50, 4, -20, 0, 77)] : [box(4, 50, 84, -62, 0, 77), box(4, 50, 84, 22, 0, 77), box(80, 50, 4, -20, 0, 77)], brS, 150],
    ["sens", "위치 센서", 2, "", 0x44494e, p => [130, -130].flatMap(x => p ? [box(14, 22, 3, x, -117, 16), box(14, 4, 22, x, -108, 19), box(9, 10, 12, x, -114, 27), cyl(1.8, 16, "y", x, -124, 33, 14)] : [box(14, 24, 25, x, -117, 16)]), null, 35],
    ["duct", "배선 덕트", 1, "", 0x848b92, p => p ? [ext(rr(350, 28, 0, Array.from({ length: 16 }, (_, i) => slot(-157 + i * 21, 3, 20, 7))), 2, "xz", -5, 109, 30), ext(rr(350, 28, 0), 2, "xz", -5, 126, 30), box(350, 15, 2, -5, 117, 16), box(352, 20, 2, -5, 117, 44)] : [box(350, 19, 30, -5, 117, 16)], null, 40],
    ["stop", "스토퍼", 4, "", 0x6d747a, p => [85, -85].flatMap(y => [-245, 240].flatMap(x => p ? [box(8, 26, 24, x, y, 32), cyl(6, 8, "x", x + (x < 0 ? 8 : -8), y, 50, 20)] : [box(12, 26, 24, x, y, 32)])), null, 50],
    ["ctrl", "제어 박스", 1, "", 0xe4e6e8, p => p ? [box(80, 120, 126, 248, 0, 16), box(3, 108, 112, 289, 0, 23), box(3, 5, 20, 292, 44, 70), cyl(5, 5, "x", 292, -30, 118, 20), cyl(5, 5, "x", 292, -12, 118, 20)] : [box(82, 120, 126, 248, 0, 16)], null, 60]
  ].map(([id, name, qty, no, col, f, sh, lift]) => ({ id, name, qty, no, col, geo: p => merge(f(p).flat()), sh, lift }));
  return { D, merge, box, cyl };
})();

/* 화면이 쓰는 가상 예시. 다른 설비로 바꾸려면 이 객체만 바꾼다.
   parts: id, name, no 도면번호, qty 수량, src(draw 도면 | buy 구매품 | guess 추론), color, geo(v) → BufferGeometry, v 2 = 일부러 틀린 형상, dims 도면에 적힌 치수 수,
          view 부품도가 보여 주는 방향, len 부품도에 적힌 대표 길이, why 근거 한 줄, words 말로 부를 때의 이름
   files: n 이름, kb 크기, d 넣은 날, note 설명, pv [그림 방식(sheet 도면 | photo 사진 | slide PPT | solid STEP | plan 배치도), 부품 id들]
   units: ids 부품, files 자료 id, dir 폴더, d 고친 날, step 마지막 단계, bad 만든 뒤 도면과 다른 곳, vers 판 */
const MODEL = (() => {
  const { box, cyl, merge } = UNIT, SRC = { base: "draw", bed: "draw", table: "draw", supA: "draw", supB: "draw", rail: "buy", block: "buy", screw: "buy", motor: "buy" };
  const WORDS = { base: ["베이스 판", "베이스"], bed: ["레일 받침", "받침"], rail: ["직선 레일", "레일"], block: ["레일 블록", "블록"], screw: ["볼스크류", "스크류"], table: ["이송 판", "이송판", "테이블"], supA: ["지지대 앞", "앞 지지대"], supB: ["지지대 뒤", "뒤 지지대", "지지대"], motor: ["모터"], coup: ["커플링"], br: ["조절 브래킷", "브래킷"], sens: ["위치 센서", "센서"], duct: ["배선 덕트", "덕트"], stop: ["스토퍼"], ctrl: ["제어 박스", "제어박스", "박스"] };
  const DR = { base: [12, "정면, 평면", 600], bed: [6, "평면, 측면", 500], table: [10, "정면, 평면", 200], supA: [7, "정면, 측면", 112], supB: [7, "정면, 측면", 112] };
  const WHY = { base: "TU-01-001 부품도의 치수", bed: "TU-01-002 부품도의 치수", table: "TU-01-004 부품도의 치수", supA: "TU-01-008 부품도의 치수", supB: "TU-01-008 부품도의 치수", rail: "구매품.step의 모양", block: "구매품.step의 모양", screw: "부품표의 규격과 조립도", motor: "조립도의 외곽, 뒤쪽은 비슷한 제품에서 추론", coup: "모터와 볼스크류 사이라서 추론", br: "조립도 정면의 윤곽, 두께는 추론", sens: "조립도의 위치, 모양은 추론", duct: "평면도의 외곽, 높이는 추론", stop: "레일 끝에 필요해서 추론", ctrl: "조립도의 외곽, 안쪽은 추론" };
  const parts = UNIT.D.map(d => ({ id: d.id, name: d.name, no: /^TU/.test(d.no) ? d.no : "", qty: d.qty, src: SRC[d.id] || "guess", color: d.col, geo: v => d.geo(v || 1), dims: DR[d.id]?.[0] || 0, view: DR[d.id]?.[1] || "", len: DR[d.id]?.[2] || 0, why: WHY[d.id], words: WORDS[d.id] }));
  const more = (id, name, qty, src, color, why, words, f) => parts.push({ id, name, no: "", qty, src, color, geo: () => merge(f()), dims: src === "draw" ? 5 : 0, view: src === "draw" ? "정면, 측면" : "", len: 0, why, words });
  const lv = [0, 1, 2], xs = [-1, 0, 1];
  more("rkP", "렉 기둥", 6, "draw", 0x3f5f9a, "렉 도면의 치수", ["기둥"], () => xs.flatMap(x => [-1, 1].map(y => box(34, 34, 900, x * 433, y * 173, 0))));
  more("rkS", "선반", 3, "draw", 0xd9dcde, "렉 도면의 치수", ["선반"], () => lv.map(i => box(900, 380, 22, 0, 0, 70 + i * 280)));
  more("rkB", "가로 보", 6, "guess", 0xd98a2b, "선반을 받치는 부품이라 추론", ["가로 보", "보"], () => lv.flatMap(i => [-1, 1].map(y => box(860, 20, 46, 0, y * 180, 24 + i * 280))));
  more("rkC", "적재 상자", 7, "guess", 0xc79a63, "사진에 보이는 상자", ["상자"], () => [[-300, 0], [-60, 0], [250, 0], [-280, 1], [160, 1], [-120, 2], [280, 2]].map(([x, i]) => box(170, 240, 150, x, 0, 92 + i * 280)));
  more("cvF", "컨베이어 틀", 1, "draw", 0x9ba2a8, "컨베이어 도면의 치수", ["틀"], () => [box(1500, 26, 70, 0, 117, 330), box(1500, 26, 70, 0, -117, 330), ...[-660, 0, 660].flatMap(x => [-1, 1].map(y => box(34, 26, 330, x, y * 117, 0)))]);
  more("cvR", "롤러", 24, "draw", 0xe1e4e6, "컨베이어 도면의 치수", ["롤러"], () => Array.from({ length: 24 }, (_, i) => cyl(20, 206, "y", -705 + i * 61.3, 0, 376, 16)));
  more("cvM", "구동 모터", 1, "guess", 0x2e3236, "롤러를 돌리는 데 필요해서 추론", ["모터"], () => [box(150, 90, 90, 420, 0, 220), cyl(30, 60, "y", 420, 74, 265, 24)]);
  more("pnB", "제어반 몸체", 1, "draw", 0xe4e6e8, "제어반 도면의 치수", ["몸체"], () => [box(400, 220, 800, 0, 0, 60), box(380, 200, 60, 0, 0, 0)]);
  more("pnD", "문", 1, "draw", 0xf0f1f2, "제어반 도면의 치수", ["문"], () => [box(376, 8, 760, 0, -114, 80), box(14, 14, 90, 150, -124, 420)]);
  more("pnL", "표시등", 3, "guess", 0x3f9562, "사진에 보이는 표시등", ["표시등"], () => [-60, 0, 60].map(x => cyl(11, 14, "y", x, -122, 760, 20)));
  const all = UNIT.D.map(d => d.id), f = (n, kb, d, pv, note = "") => ({ n, kb, d, pv, note });
  const files = {
    a1: f("TU-01_조립도.dwg", 1840, "12-24", ["sheet", all], "전체 모양과 부품표"), a2: f("TU-01-001_베이스판.dxf", 212, "12-24", ["sheet", ["base"]]), a3: f("TU-01-002_레일받침.dxf", 96, "12-24", ["sheet", ["bed"]]), a4: f("TU-01-004_이송판.dxf", 148, "12-24", ["sheet", ["table"]]), a5: f("TU-01-008_지지대.dxf", 121, "12-26", ["sheet", ["supA"]]), a6: f("구매품.step", 3120, "12-26", ["solid", ["rail", "block"]], "레일과 블록"), a7: { ...f("이송유닛_사진.jpg", 2460, "12-26", ["photo", all, 1], "앞쪽에서 찍음"), mk: { b: [.17, .34, .55, .49], s: [{ k: "drv", a: [.215, .53], o: "모터", t: "" }, { k: "rot", a: [.27, .565], z: [.54, .7], t: "볼스크류" }, { k: "lin", a: [.33, .44], z: [.55, .55], t: "이송 판이 왕복" }, { k: "fix", a: [.6, .79], t: "주조물" }] } }, a8: f("현장사진_여러설비.jpg", 3120, "12-28", ["photo", all, 1]),
    b1: f("TU-02_조립도.pdf", 940, "12-22", ["sheet", ["base", "supA", "supB", "screw", "motor", "coup"]]), b2: f("구동유닛_설명.pptx", 1310, "12-22", ["slide", ["base", "supA", "supB", "screw", "motor", "coup"]], "모터가 볼스크류를 돌림"),
    c1: f("가이드_스케치.png", 780, "12-20", ["photo", ["base", "bed", "rail", "block", "table"]], "폭 600 mm"), c2: f("TU-03-001_받침판.dxf", 88, "12-21", ["sheet", ["base"]]),
    d1: f("적재렉_도면.dxf", 165, "12-18", ["sheet", ["rkP", "rkS"]]), d2: f("적재렉_사진.jpg", 1900, "12-18", ["photo", ["rkP", "rkS", "rkB", "rkC"]]),
    e1: f("컨베이어_도면.dwg", 420, "12-17", ["sheet", ["cvF", "cvR"]]), g1: f("제어반_외형도.pdf", 310, "12-16", ["sheet", ["pnB", "pnD"]]), g2: f("제어반_사진.jpg", 1720, "12-16", ["photo", ["pnB", "pnD", "pnL"]]),
    h1: f("검사유닛_사진.jpg", 2210, "12-27", ["photo", ["base", "br", "ctrl", "supB"], 1]), h2: f("검사유닛_요약.pptx", 860, "12-27", ["slide", ["base", "br", "ctrl", "supB"]]), k1: f("시험실_배치도.dwg", 990, "12-23", ["plan", []], "기둥과 설비 자리"), k2: f("포장구역_배치도.pdf", 520, "12-27", ["plan", []])
  };
  const v = (n, d, t) => ({ n, d, t });
  const units = [
    { id: "u1", name: "이송 유닛", dir: "1라인", ids: all, files: ["a1", "a2", "a3", "a4", "a5", "a6", "a7"], step: 4, d: "12-28 16:20", bad: { base: { t: 1.25 }, table: { v: 2 }, supB: { d: [6, 0, 0] } }, vers: [v(3, "12-28 16:20", "커플링을 볼스크류 높이에 맞춤"), v(2, "12-27 11:05", "부품도 2장을 더 넣고 다시 만듦"), v(1, "12-24 17:42", "처음 만듦")] },
    { id: "u2", name: "구동 유닛", dir: "1라인", ids: ["base", "supA", "supB", "screw", "motor", "coup"], files: ["b1", "b2"], step: 5, d: "12-27 14:31", bad: { supA: { t: 1.2 } }, vers: [v(2, "12-27 14:31", "모터를 파란색으로 바꿈"), v(1, "12-22 10:12", "처음 만듦")], st: { motor: { col: 0x2f66c4 } } },
    { id: "u3", name: "가이드 유닛", dir: "1라인", ids: ["base", "bed", "rail", "block", "table", "stop"], files: ["c1", "c2"], step: 3, d: "12-26 09:48", vers: [v(1, "12-26 09:48", "처음 만듦")] },
    { id: "u4", name: "적재 렉", dir: "공용", ids: ["rkP", "rkS", "rkB", "rkC"], files: ["d1", "d2"], step: 6, d: "12-26 08:55", vers: [v(2, "12-26 08:55", "선반을 3단으로 바꿈"), v(1, "12-18 15:20", "처음 만듦")] },
    { id: "u5", name: "롤러 컨베이어", dir: "공용", ids: ["cvF", "cvR", "cvM"], files: ["e1"], step: 6, d: "12-23 13:10", vers: [v(1, "12-23 13:10", "처음 만듦")] },
    { id: "u6", name: "제어반", dir: "공용", ids: ["pnB", "pnD", "pnL"], files: ["g1", "g2"], step: 6, d: "12-19 16:02", vers: [v(1, "12-19 16:02", "처음 만듦")] },
    { id: "u7", name: "검사 유닛", dir: "2라인", ids: [], files: ["h1", "h2"], step: 2, d: "12-27 18:20", vers: [], plan: ["base", "br", "ctrl", "supB", "sens", "duct"] },
    { id: "u8", name: "권취 유닛", dir: "2라인", ids: [], files: [], step: 1, d: "12-27 18:02", vers: [] }
  ];
  /* 레이아웃: mm, 가운데가 0. slots: x, y 가운데, w 폭, d 깊이, r 90도 돌린 횟수, unit 놓은 설비, z 배치 배율, desc 설명 */
  const slots = [["s1", "적재 렉", -1650, 640, 960, 420], ["s2", "롤러 컨베이어", -260, 720, 1560, 300], ["s3", "이송 유닛", -420, 40, 760, 380], ["s4", "구동 유닛", 560, 40, 760, 380], ["s5", "검사 유닛", 1500, 640, 760, 480], ["s6", "제어반", 1680, -620, 460, 300], ["s7", "자리 7", -260, -640, 900, 440]].map(([id, name, x, y, w, d]) => ({ id, name, x, y, w, d, r: 0, unit: null, z: 1, desc: "" }));
  const plan = { W: 4600, D: 2400, slots }, fill = { s1: "u4", s2: "u5", s3: "u1", s4: "u2", s6: "u6" };
  const layouts = [{ id: "l1", name: "시험실 1층", dir: "1라인", W: 4600, D: 2400, file: "k1", step: 3, d: "12-28 09:30", slots: slots.map(s => ({ ...s, unit: fill[s.id] || null, desc: s.id === "s5" ? "카메라가 위에서 내려다보는 설비" : "" })), vers: [v(2, "12-28 09:30", "제어반을 놓음"), v(1, "12-23 11:00", "배치도에서 자리 7개를 찾음")] },
    { id: "l2", name: "포장 구역", dir: "2라인", W: 4600, D: 2400, file: "k2", step: 2, d: "12-27 15:10", slots: [["t1", "롤러 컨베이어", -1100, 500], ["t2", "롤러 컨베이어 2", 700, 500], ["t3", "적재 렉", -1400, -500], ["t4", "제어반", 200, -600]].map(([id, name, x, y], i) => ({ id, name, x, y, w: [1560, 1560, 960, 460][i], d: [300, 300, 420, 300][i], r: 0, unit: null, z: 1, desc: "" })), vers: [v(1, "12-27 15:10", "배치도에서 자리 4개를 찾음")] },
    { id: "l3", name: "출하장", dir: "공용", W: 4600, D: 2400, file: null, step: 1, d: "12-26 17:22", slots: [], vers: [] }];
  const lib = [["table", "u1", "12-27"], ["base", "u1", "12-27"], ["supA", "u2", "12-26"], ["rail", "u1", "12-26"], ["block", "u1", "12-26"], ["motor", "u2", "12-22"], ["pnD", "u6", "12-19"], ["pnB", "u6", "12-19"]].map(([id, u, d]) => ({ id, u, d, name: parts.find(p => p.id === id).name }));
  return { parts, files, units, layouts, plan, lib, all };
})();

// 예시도 일반 배치와 동일한 좌표 및 동작 입력을 사용한다.
MODEL.units.find(u=>u.id==="u3").demoMotion={
  axes:[{kind:"lin",dir:[1,0,0],members:["block","table"],parent:-1}],
  points:[{values:[0]},{seconds:2,values:[120]},{seconds:2,values:[0]}],mode:"smooth"
};
MODEL.assemblyExample={name:"예시 · 이송 스테이션",items:[
  {unit:"u5",pose:[0,0,0,0,0,0,1]},
  {unit:"u3",pose:[0,285,430,0,0,0,0.6]},
  {unit:"u6",pose:[-100,285,0,0,0,0,0.5]},
  {unit:"u6",pose:[100,285,0,0,0,0,0.5]},
  {unit:"u3",pose:[0,0,0,0,0,90,0.29],mount:{parent:1,part:"table",scale:0.6,
    point:[5,0,77],normal:[0,0,1],basePoint:[0,0,0],baseNormal:[0,0,-1]}}
]};
