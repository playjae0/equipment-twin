"""S0 개체 읽기: DXF 모형 공간을 손실 없이 펼친 개체 목록으로.

- 블록 삽입(INSERT)은 끝까지 풀어 번호 E{n}.{k}로 남긴다. 블록 안 레이어 "0"·BYBLOCK은 삽입의 값을 물려받는다.
- 폴리선은 선분·호로, 스플라인·찌그러진 타원은 꺾은선(approx 표시)으로.
- 선 역할(role): 선 종류 이름 → 레이어 이름 순으로 판정하고 근거(why)를 남긴다.
- 치수: 종류, 실측값(dimlfac 반영), 덮어쓴 문자와 그 숫자, 접두(Ø·R·M·n×·C·괄호), 정의점.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

# 이름 키워드(영·한·중). 이점·일점쇄선이 DASH를 품으므로 phantom·center를 hidden보다 먼저 본다.
ROLE_BY_LINETYPE = (("phantom", ("PHANTOM", "DIVIDE", "이점", "双点")),
                    ("center", ("CENTER", "DASHDOT", "CHAIN", "CEN", "중심", "일점", "中心", "点画", "點劃")),
                    ("hidden", ("HIDDEN", "DASHED", "DASH", "HID", "숨은", "파선", "虚线", "隐藏")))
# 절단선(단면 위치 표시)은 형상이 아니므로 따로 둔다. 레이어가 "Section"만이면 단면 해칭 레이어일 수 있어 "선"까지 본다.
ROLE_BY_LAYER = (("cutplane", ("SECTION LINE", "SECTION_LINE", "SECTIONLINE", "CUTTING", "CUT PLANE", "CUTPLANE",
                               "절단선", "단면선", "剖切", "剖视线")),
                 ("hidden", ("HIDDEN", "HID", "숨은", "은선", "파선", "虚线", "隐藏")),
                 ("center", ("CENTER", "CEN", "중심", "CL", "中心")),
                 ("phantom", ("PHANTOM", "가상")),
                 ("dim", ("DIM", "치수")),
                 ("text", ("TEXT", "문자", "NOTE")),
                 ("hatch", ("HATCH", "해칭")),
                 ("border", ("BORDER", "FRAME", "도곽", "FORM")),
                 ("title", ("TITLE", "표제")))
GEOM_TYPES = ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE")
DIMTYPES = {0: "linear", 1: "aligned", 2: "angular", 3: "diameter", 4: "radius", 5: "angular", 6: "ordinate"}
_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _kw(name: str, words) -> Optional[str]:
    up = name.upper()
    for w in words:
        if w.upper() in up:
            # 짧은 영문 줄임(CL, HID, CEN)은 단어 경계에서만
            if len(w) <= 3 and w.isascii():
                if re.search(rf"(^|[^A-Z]){re.escape(w.upper())}([^A-Z]|$)", up):
                    return w
                continue
            return w
    return None


def pattern_role(elements) -> Optional[str]:
    """선 종류 모양(DXF 49: 양수 선, 음수 틈, 0 점) → hidden·center·phantom. 실선이면 None.
    선 길이가 한 가지(+틈) = 파선(hidden), 긴 선 + 짧은 선·점 1개 = 일점쇄선(center), 2개 = 이점쇄선(phantom)."""
    el = [float(x) for x in (elements or [])]
    dashes = [x for x in el if x > 0]
    gaps = [x for x in el if x < 0]
    dots = [x for x in el if x == 0]
    if not gaps:
        return None
    if dashes and not dots and max(dashes) <= 1.5 * min(dashes):
        return "hidden"
    if not dashes:
        return "hidden" if dots else None
    long = max(dashes)
    short = [x for x in dashes if x < 0.6 * long] + dots
    if len(short) >= 2:
        return "phantom"
    if len(short) == 1:
        return "center"
    return "hidden"


def role_of(linetype: str, layer: str, pattern: Optional[str] = None) -> Tuple[str, str]:
    """(역할, 근거). 근거 예: 'linetype:HIDDEN', 'pattern:SLD-虚线', 'layer:숨은선', 'default'.
    순서: 선 종류 이름 → 선 종류 모양(pattern) → 레이어 이름 → 기본 외형선."""
    lt = (linetype or "").upper()
    if lt not in ("", "CONTINUOUS", "BYLAYER", "BYBLOCK"):
        for role, words in ROLE_BY_LINETYPE:
            if _kw(lt, words):
                return role, f"linetype:{linetype}"
        if pattern:
            return pattern, f"pattern:{linetype}"
    for role, words in ROLE_BY_LAYER:
        if _kw(layer or "", words):
            return role, f"layer:{layer}"
    return "outline", "default"


class Reader:
    def __init__(self, doc):
        self.doc = doc
        self.out: List[dict] = []
        self.skipped: Counter = Counter()
        self.ltscale = float(doc.header.get("$LTSCALE", 1.0))
        self.lt_pattern: Dict[str, Optional[str]] = {}
        try:
            for lt in doc.linetypes:
                tags = getattr(lt.pattern_tags, "tags", None) or []
                self.lt_pattern[lt.dxf.name.upper()] = pattern_role([v for c, v in tags if c == 49])
        except Exception:   # noqa: BLE001 - 선 종류 표는 보조 정보
            pass

    # ---- 속성 ----------------------------------------------------------------------------------
    def _layer_lt(self, layer: str) -> str:
        if self.doc.layers.has_entry(layer):
            return self.doc.layers.get(layer).dxf.get("linetype", "CONTINUOUS")
        return "CONTINUOUS"

    def _attrs(self, e, parent: Optional[dict]) -> Tuple[str, str]:
        layer = e.dxf.get("layer", "0")
        if parent is not None and layer == "0":
            layer = parent["layer"]
        lt = e.dxf.get("linetype", "BYLAYER")
        if lt.upper() == "BYBLOCK":
            lt = parent["linetype"] if parent is not None else "CONTINUOUS"
        if lt.upper() == "BYLAYER":
            lt = self._layer_lt(layer)
        return layer, lt

    def _add(self, eid: str, kind: str, layer: str, lt: str, **kw) -> dict:
        role, why = role_of(lt, layer, self.lt_pattern.get((lt or "").upper()))
        if kind in ("text", "dim", "leader"):
            role, why = {"text": ("text", "type:TEXT"), "dim": ("dim", "type:DIMENSION"),
                         "leader": ("dim", "type:LEADER")}[kind]
        elif kind == "hatch":
            role, why = "hatch", "type:HATCH"
        rec = {"id": eid, "type": kind, "layer": layer, "linetype": lt, "role": role, "why": why}
        rec.update(kw)
        self.out.append(rec)
        return rec

    # ---- 펼치기 --------------------------------------------------------------------------------
    def read(self) -> dict:
        n = 0
        for e in self.doc.modelspace():
            n += 1
            self._entity(e, f"E{n}", None, 0)
        paper = 0
        try:
            for lay in self.doc.layouts:
                if lay.name != "Model":
                    paper += sum(1 for e in lay if e.dxftype() != "VIEWPORT")
        except Exception:   # noqa: BLE001 - 배치 공간 집계는 보조 정보
            paper = -1
        return {"entities": self.out, "skipped": dict(self.skipped), "ltscale": self.ltscale,
                "units": int(self.doc.header.get("$INSUNITS", 0)), "model_n": n, "paper_n": paper}

    def _entity(self, e, eid: str, parent: Optional[dict], depth: int):
        t = e.dxftype()
        layer, lt = self._attrs(e, parent)
        try:
            if t == "LINE":
                s, q = e.dxf.start, e.dxf.end
                if math.hypot(q.x - s.x, q.y - s.y) > 1e-9:
                    self._add(eid, "line", layer, lt, p=[s.x, s.y, q.x, q.y])
            elif t == "ARC":
                c, r = e.dxf.center, e.dxf.radius
                a0, a1 = e.dxf.start_angle, e.dxf.end_angle
                cx, cy = c.x, c.y
                if e.dxf.get("extrusion", (0, 0, 1))[2] < 0:
                    cx, a0, a1 = -cx, 180.0 - a1, 180.0 - a0
                self._add(eid, "arc", layer, lt, c=[cx, cy], r=r, a0=a0 % 360.0, a1=a1 % 360.0)
            elif t == "CIRCLE":
                c = e.dxf.center
                cx = -c.x if e.dxf.get("extrusion", (0, 0, 1))[2] < 0 else c.x
                self._add(eid, "circle", layer, lt, c=[cx, c.y], r=e.dxf.radius)
            elif t in ("LWPOLYLINE", "POLYLINE"):
                for k, v in enumerate(e.virtual_entities(), 1):
                    self._entity(v, f"{eid}.{k}", {"layer": layer, "linetype": lt} if parent is None else parent,
                                 depth + 1)
            elif t == "ELLIPSE":
                self._ellipse(e, eid, layer, lt)
            elif t == "SPLINE":
                pts = [(p.x, p.y) for p in e.flattening(0.01)]
                for k, (a, b) in enumerate(zip(pts, pts[1:]), 1):
                    self._add(f"{eid}.{k}", "line", layer, lt, p=[a[0], a[1], b[0], b[1]], approx=True)
            elif t in ("TEXT", "ATTRIB", "MTEXT"):
                self._text(e, eid, layer, lt)
            elif t == "DIMENSION":
                self._dim(e, eid, layer, lt)
            elif t == "LEADER":
                vs = [[float(v[0]), float(v[1])] for v in e.vertices]
                self._add(eid, "leader", layer, lt, pts=vs, ann=e.dxf.get("annotation_handle"))
            elif t == "MULTILEADER":
                self._mleader(e, eid, layer, lt)
            elif t == "HATCH":
                self._hatch(e, eid, layer, lt)
            elif t == "INSERT":
                me = {"layer": layer, "linetype": lt}
                for k, v in enumerate(e.virtual_entities(), 1):
                    self._entity(v, f"{eid}.{k}", me, depth + 1)
                for k, a in enumerate(e.attribs, 1):
                    self._text(a, f"{eid}.a{k}", *self._attrs(a, me))
                self._add(eid, "insert", layer, lt, block=e.dxf.name, at=[e.dxf.insert.x, e.dxf.insert.y])
            else:
                self.skipped[t] += 1
        except Exception:   # noqa: BLE001 - 깨진 개체 하나로 전체를 멈추지 않는다
            self.skipped[f"{t}:error"] += 1

    def _ellipse(self, e, eid, layer, lt):
        ratio = e.dxf.ratio
        if abs(ratio - 1.0) < 1e-6:
            c = e.dxf.center
            r = math.hypot(e.dxf.major_axis.x, e.dxf.major_axis.y)
            rot = math.degrees(math.atan2(e.dxf.major_axis.y, e.dxf.major_axis.x))
            sp, ep = e.dxf.start_param, e.dxf.end_param
            if abs((ep - sp) % (2 * math.pi)) < 1e-9:
                self._add(eid, "circle", layer, lt, c=[c.x, c.y], r=r)
            else:
                self._add(eid, "arc", layer, lt, c=[c.x, c.y], r=r, a0=(rot + math.degrees(sp)) % 360.0,
                          a1=(rot + math.degrees(ep)) % 360.0)
            return
        pts = [(p.x, p.y) for p in e.flattening(0.01)]
        for k, (a, b) in enumerate(zip(pts, pts[1:]), 1):
            self._add(f"{eid}.{k}", "line", layer, lt, p=[a[0], a[1], b[0], b[1]], approx=True)

    def _text(self, e, eid, layer, lt):
        t = e.dxftype()
        if t == "MTEXT":
            s = e.plain_text()
            p = e.dxf.insert
            h = e.dxf.get("char_height", 2.5)
        else:
            s = e.dxf.text
            p = e.dxf.get("align_point") if e.dxf.get("halign", 0) or e.dxf.get("valign", 0) else e.dxf.insert
            p = p if p is not None else e.dxf.insert
            h = e.dxf.get("height", 2.5)
        s = (s or "").replace("%%c", "Ø").replace("%%C", "Ø").replace("%%d", "°").replace("%%p", "±")
        self._add(eid, "text", layer, lt, text=s, at=[p.x, p.y], h=h, rot=e.dxf.get("rotation", 0.0),
                  handle=e.dxf.get("handle"))

    def _dim(self, e, eid, layer, lt):
        dt = DIMTYPES.get(e.dimtype & 7, "other")
        meas = e.get_measurement()
        if not isinstance(meas, (int, float)):
            meas = abs(meas)
        style = e.get_dim_style()
        ov = e.override()
        lfac = ov.get("dimlfac", style.dxf.get("dimlfac", 1.0))
        post = ov.get("dimpost", style.dxf.get("dimpost", "")) or ""
        if dt in ("linear", "aligned", "diameter", "radius", "ordinate"):
            meas = meas * lfac
        else:
            meas = math.degrees(meas) if meas < 2 * math.pi + 1e-9 else meas
        raw = e.dxf.get("text", "") or ""
        txt = _clean_mtext(raw)
        if txt.strip() in ("", "<>"):
            shown, override = (post.replace("<>", f"{meas:g}") if "<>" in post else f"{meas:g}"), None
        else:
            shown, override = txt.replace("<>", f"{meas:g}"), txt
        pref = prefix_of(shown, dt)
        nums = [float(x.replace(",", ".")) for x in _NUM.findall(_strip_prefix(shown))]
        val = nums[0] if (override is not None and nums) else meas
        dp = {}
        for k in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "defpoint5", "text_midpoint"):
            v = e.dxf.get(k)
            if v is not None:
                dp[k] = [v.x, v.y]
        center = None
        if dt == "diameter" and "defpoint" in dp and "defpoint4" in dp:
            center = [(dp["defpoint"][0] + dp["defpoint4"][0]) / 2, (dp["defpoint"][1] + dp["defpoint4"][1]) / 2]
        elif dt == "radius" and "defpoint" in dp:
            center = dp["defpoint"]
        rec = {"dimtype": dt, "measured": meas, "value": val, "override": override, "shown": shown, "prefix": pref,
               "defpoints": dp, "angle": e.dxf.get("angle", 0.0)}
        if center is not None:
            rec["center"] = center
        self._add(eid, "dim", layer, lt, **rec)

    def _mleader(self, e, eid, layer, lt):
        txt = ""
        pts = []
        try:
            ctx = e.context
            if ctx.mtext is not None:
                txt = _clean_mtext(ctx.mtext.default_content)
            for ld in ctx.leaders:
                for ln in ld.lines:
                    pts.append([[float(v[0]), float(v[1])] for v in ln.vertices])
        except Exception:   # noqa: BLE001
            pass
        self._add(eid, "leader", layer, lt, pts=pts[0] if pts else [], text=txt)

    def _hatch(self, e, eid, layer, lt):
        from ezdxf import path as P
        loops = []
        for pth in P.from_hatch(e):
            loops.append([[v.x, v.y] for v in pth.flattening(0.05)])
        self._add(eid, "hatch", layer, lt, loops=loops, pattern=e.dxf.get("pattern_name", ""))


def _clean_mtext(s: str) -> str:
    try:
        from ezdxf.tools.text import plain_mtext
        s = plain_mtext(s)
    except Exception:   # noqa: BLE001
        pass
    return s.replace("%%c", "Ø").replace("%%C", "Ø").replace("%%d", "°").replace("%%p", "±")


_PREFIX = (("dia", re.compile(r"^\s*(\d+\s*[x×X-]\s*)?(Ø|⌀|φ|\u2205)")),
           ("thread", re.compile(r"^\s*(\d+\s*[x×X-]\s*)?M\d")),
           ("radius", re.compile(r"^\s*(\d+\s*[x×X-]\s*)?R\s?\d")),
           ("chamfer", re.compile(r"^\s*(\d+\s*[x×X-]\s*)?C\s?\d")),
           ("ref", re.compile(r"^\s*\(")))


def prefix_of(shown: str, dimtype: str) -> Dict[str, object]:
    """치수 문자 접두. kind: dia·radius·thread·chamfer·ref·plain, count: n× 개수(없으면 1)."""
    s = shown or ""
    kind = "plain"
    for k, rx in _PREFIX:
        if rx.search(s):
            kind = k
            break
    if kind == "plain" and dimtype == "diameter":
        kind = "dia"
    if kind == "plain" and dimtype == "radius":
        kind = "radius"
    m = re.match(r"^\s*(\d+)\s*[x×X-]\s*\S", s)
    cnt = int(m.group(1)) if m and kind != "plain" else 1
    return {"kind": kind, "count": cnt}


def _strip_prefix(s: str) -> str:
    s = re.sub(r"^\s*\d+\s*[x×X-]\s*", "", s or "")
    return re.sub(r"^\s*[(]?\s*(Ø|⌀|φ|\u2205|R|M|C)?", "", s)


def read_doc(doc) -> dict:
    return Reader(doc).read()


def geometry(ents: List[dict], roles=("outline", "hidden", "center", "phantom")) -> List[dict]:
    """기하 개체만(geom 모듈 입력 형식, ids 포함)."""
    out = []
    for e in ents:
        if e["type"] in ("line", "arc", "circle") and e["role"] in roles:
            s = {k: e[k] for k in ("type", "p", "c", "r", "a0", "a1") if k in e}
            s["ids"] = [e["id"]]
            s["role"] = e["role"]
            out.append(s)
    return out
