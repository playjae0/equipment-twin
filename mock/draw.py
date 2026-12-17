"""도면(시트) 1장을 DXF로 그리고, 그 도면에서 정해지는 자리 정답 레이블을 함께 기록한다.

엔티티 id 규칙 (R3 파서와 공유하는 계약)
- 모델 공간 엔티티: DXF handle
- 블록 삽입으로 전개되는 엔티티: "<INSERT handle>/<블록 정의 안 handle>" (중첩 시 "/"로 이어 붙임)

뷰 좌표 (3각법)
- front: 가로 = X, 세로 = Z (설비 앞(-Y)에서 봄)
- top: 가로 = X, 세로 = Y (front 위에 배치)
- side_right: 가로 = Y, 세로 = Z (front 오른쪽에 배치)
"""
from __future__ import annotations

import random
import uuid
from typing import Dict, List, Optional, Tuple

import ezdxf
from ezdxf.enums import TextEntityAlignment

from .common import Design, SheetDef
from .model import AXIS_INDEX, Inst, bounds, instances
from .noise import Style, hidden_layer

VIEW_AXES = {"front": (0, 2, 1), "top": (0, 1, 2), "side_right": (1, 2, 0)}   # 가로, 세로, 시선 축
AXIS_MAP = {"front": {"u": "X", "v": "Z"}, "top": {"u": "X", "v": "Y"}, "side_right": {"u": "Y", "v": "Z"}}
BOM_COLS = [("ITEM", 60), ("PART NO", 260), ("NAME", 280), ("SPEC", 200), ("QTY", 60),
            ("MATERIAL", 120), ("MAKER", 140)]
DIM_OVERRIDE = {"dimlfac": 1.0, "dimtxt": 25, "dimasz": 18, "dimexo": 5, "dimexe": 10, "dimgap": 5}
BBox = Tuple[float, float, float, float]


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


class SheetWriter:
    def __init__(self, design: Design, sheet: SheetDef, style: Style, rng: random.Random):
        self.d, self.sheet, self.st, self.rng = design, sheet, style, rng
        self.insts: List[Inst] = instances(design.spec, sheet.root_id)
        self.doc = ezdxf.new("R2018", setup=True)
        self.doc.header["$INSUNITS"] = 4
        self.doc.header["$MEASUREMENT"] = 1
        ns = uuid.uuid5(uuid.NAMESPACE_URL, f"eqtwin-mock/{design.kind}/{design.seed}/{style.difficulty}/{sheet.sheet_no}")
        self.doc.header["$FINGERPRINTGUID"] = "{%s}" % str(ns).upper()
        self.doc.header["$VERSIONGUID"] = "{%s}" % str(uuid.uuid5(ns, "version")).upper()
        self.msp = self.doc.modelspace()
        for role, name in style.layers.items():
            if name not in self.doc.layers:
                lt = "CENTER" if role == "center" else "CONTINUOUS"
                self.doc.layers.add(name, color={"center": 1, "dimension": 3, "other": 4}.get(role, 7), linetype=lt)
        self.used_layers: Dict[str, str] = {}
        self.extent = [1e18, 1e18, -1e18, -1e18]
        # 레이블
        self.unit_entities: Dict[str, Dict[str, List[str]]] = {}
        self.unit_bbox: Dict[str, Dict[str, BBox]] = {}
        self.view_bbox: Dict[str, BBox] = {}
        self.dim_links: Dict[str, List[dict]] = {}
        self.balloons: List[dict] = []
        self.refs: List[dict] = []
        self.blocks: Dict[str, str] = {}

    # 기본 도구 ---------------------------------------------------------------
    def L(self, role: str) -> Dict[str, str]:
        if role == "hidden" and role not in self.st.layers:
            name = hidden_layer(self.st)
            if name not in self.doc.layers:
                self.doc.layers.add(name, color=8, linetype="DASHED")
            self.used_layers[name] = role
            return {"layer": name}
        name = self.st.layers[role]
        self.used_layers[name] = role
        return {"layer": name}

    def grow(self, *pts):
        for x, y in pts:
            e = self.extent
            e[0], e[1], e[2], e[3] = min(e[0], x), min(e[1], y), max(e[2], x), max(e[3], y)

    def text(self, s: str, p, role="text", h=None, align=TextEntityAlignment.LEFT):
        t = self.msp.add_text(s, height=h or self.st.text_h, dxfattribs=self.L(role))
        t.set_placement(p, align=align)
        self.grow(p)
        return t.dxf.handle

    # 뷰 배치 -----------------------------------------------------------------
    def layout(self):
        lo, hi = bounds(self.insts)
        self.lo, self.hi = lo, hi
        Lx, Ly, Lz = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
        g = self.st.gap
        if self.sheet.sheet_type == "part":     # 단품은 실척 1:1이라 뷰 간격을 부품 크기에 맞춘다
            g = min(g, max(60.0, round(0.6 * max(Lx, Ly, Lz))))
        self.origin2d = {"front": (0.0, 0.0), "top": (0.0, Lz + g), "side_right": (Lx + g, 0.0)}

    def proj(self, view: str, p) -> Tuple[float, float]:
        ui, vi, _ = VIEW_AXES[view]
        ox, oy = self.origin2d[view]
        return (p[ui] - self.lo[ui] + ox, p[vi] - self.lo[vi] + oy)

    def rect_of(self, view: str, inst: Inst) -> BBox:
        u0, v0 = self.proj(view, inst.lo)
        u1, v1 = self.proj(view, inst.hi)
        return (u0, v0, u1, v1)

    # 유닛 형상 ---------------------------------------------------------------
    def _rect_entities(self, layout, x0, y0, x1, y1, attrs) -> List[str]:
        if not self.st.rect_as_lines:
            e = layout.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs=attrs)
            return [e.dxf.handle]
        out = []
        edges = [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]
        split = self.rng.randrange(4) if self.rng.random() < self.st.split_prob else -1
        for k, (a, b) in enumerate(edges):
            if k == split:
                t = self.rng.choice([0.3, 0.4, 0.5, 0.6])
                m = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                out.append(layout.add_line(a, m, dxfattribs=attrs).dxf.handle)
                out.append(layout.add_line(m, b, dxfattribs=attrs).dxf.handle)
            else:
                out.append(layout.add_line(a, b, dxfattribs=attrs).dxf.handle)
        return out

    def _unit_geom(self, layout, view: str, inst: Inst, dx: float, dy: float) -> List[str]:
        """dx, dy 는 투영 사각형의 최소 모서리(블록이면 0,0 기준)."""
        u0, v0, u1, v1 = self.rect_of(view, inst)
        du, dv = u1 - u0, v1 - v0
        vis, cen = self.L("visible"), self.L("center")
        s = inst.unit.shape
        if s.kind in ("prism", "lathe", "hull"):
            from .draw_parts import PartDrawer
            return PartDrawer(self, layout, view, inst, dx, dy).draw()
        ids: List[str] = []
        ui, vi, wi = VIEW_AXES[view]
        if s.kind == "cylinder" and AXIS_INDEX[s.params["axis"]] == wi:
            r = s.params["radius"]
            ids.append(layout.add_circle((dx + r, dy + r), r, dxfattribs=vis).dxf.handle)
            ids.append(layout.add_line((dx - 10, dy + r), (dx + 2 * r + 10, dy + r), dxfattribs=cen).dxf.handle)
            ids.append(layout.add_line((dx + r, dy - 10), (dx + r, dy + 2 * r + 10), dxfattribs=cen).dxf.handle)
            return ids
        ids += self._rect_entities(layout, dx, dy, dx + du, dy + dv, vis)
        if s.kind == "cylinder":
            if AXIS_INDEX[s.params["axis"]] == ui:
                ids.append(layout.add_line((dx - 10, dy + dv / 2), (dx + du + 10, dy + dv / 2), dxfattribs=cen).dxf.handle)
            else:
                ids.append(layout.add_line((dx + du / 2, dy - 10), (dx + du / 2, dy + dv + 10), dxfattribs=cen).dxf.handle)
        return ids

    def draw_units(self):
        for view in self.sheet.views:
            for inst in self.insts:
                u0, v0, u1, v1 = self.rect_of(view, inst)
                if self.st.use_blocks:
                    bname = f"{inst.unit.id}_{view.upper()}"
                    if bname not in self.blocks:
                        blk = self.doc.blocks.new(name=bname)
                        inner = self._unit_geom(blk, view, inst, 0.0, 0.0)
                        self.blocks[bname] = ",".join(inner)
                    ref = self.msp.add_blockref(bname, (u0, v0), dxfattribs=self.L("visible"))
                    ids = [f"{ref.dxf.handle}/{h}" for h in self.blocks[bname].split(",")]
                else:
                    ids = self._unit_geom(self.msp, view, inst, u0, v0)
                self.unit_entities.setdefault(inst.key, {})[view] = ids
                self.unit_bbox.setdefault(inst.key, {})[view] = (u0, v0, u1, v1)
                self.grow((u0, v0), (u1, v1))
            rects = [self.unit_bbox[i.key][view] for i in self.insts]
            self.view_bbox[view] = (min(r[0] for r in rects), min(r[1] for r in rects),
                                    max(r[2] for r in rects), max(r[3] for r in rects))
        self.view_label_ids = {}
        for view in self.sheet.views:
            lab = self.st.view_labels.get(view)
            if lab:
                b = self.view_bbox[view]
                y = b[1] - (120 if self.sheet.sheet_type == "part" else 500 if view == "front" else 120)
                self.view_label_ids[view] = self.text(lab, ((b[0] + b[2]) / 2, y), h=self.st.text_h * 1.4,
                                                      align=TextEntityAlignment.MIDDLE_CENTER)

    # 치수 -------------------------------------------------------------------
    def _dim(self, view: str, p1, p2, base, angle: float) -> str:
        d = self.msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, dimstyle="EZDXF",
                                    override=DIM_OVERRIDE, dxfattribs=self.L("dimension"))
        d.render()
        self.grow(p1, p2, base)
        return d.dimension.dxf.handle

    def _diam(self, center, r) -> str:
        d = self.msp.add_diameter_dim(center=center, radius=r, angle=45, dimstyle="EZDXF",
                                      override=DIM_OVERRIDE, dxfattribs=self.L("dimension"))
        d.render()
        return d.dimension.dxf.handle

    def draw_dims(self):
        if self.sheet.sheet_type != "ga":
            return
        seen = set()
        root = self.insts[0]
        for inst in self.insts:
            uid = inst.unit.id
            if uid in seen:
                continue
            seen.add(uid)
            links = self.dim_links.setdefault(uid, [])
            s = inst.unit.shape
            fr = self.rect_of("front", inst)
            if s.kind == "box":
                if inst is root:
                    vb = self.view_bbox["front"]
                    h = self._dim("front", (fr[0], fr[1]), (fr[2], fr[1]), (fr[0], vb[1] - 120), 0)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "size[0]"})
                    h = self._dim("front", (fr[0], fr[1]), (fr[0], fr[3]), (vb[0] - 120, fr[1]), 90)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "size[2]"})
                    if "side_right" in self.sheet.views:
                        sr = self.rect_of("side_right", inst)
                        sb = self.view_bbox["side_right"]
                        h = self._dim("side_right", (sr[0], sr[1]), (sr[2], sr[1]), (sr[0], sb[1] - 120), 0)
                        links.append({"dim_id": h, "unit_key": inst.key, "param": "size[1]"})
                else:
                    h = self._dim("front", (fr[0], fr[3]), (fr[2], fr[3]), (fr[0], fr[3] + 40), 0)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "size[0]"})
                    h = self._dim("front", (fr[2], fr[1]), (fr[2], fr[3]), (fr[2] + 40, fr[1]), 90)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "size[2]"})
            elif s.kind == "cylinder":
                ax = s.params["axis"]
                circ_view = {"Z": "top", "Y": "front", "X": "side_right"}[ax]
                if circ_view in self.sheet.views:
                    c = self.rect_of(circ_view, inst)
                    r = s.params["radius"]
                    h = self._diam(((c[0] + c[2]) / 2, (c[1] + c[3]) / 2), r)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "radius"})
                if ax == "Z":
                    h = self._dim("front", (fr[2], fr[1]), (fr[2], fr[3]), (fr[2] + 40, fr[1]), 90)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "height"})
                elif ax == "Y" and "top" in self.sheet.views:
                    t = self.rect_of("top", inst)
                    h = self._dim("top", (t[2], t[1]), (t[2], t[3]), (t[2] + 40, t[1]), 90)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "height"})
                elif ax == "X":
                    h = self._dim("front", (fr[0], fr[3]), (fr[2], fr[3]), (fr[0], fr[3] + 40), 0)
                    links.append({"dim_id": h, "unit_key": inst.key, "param": "height"})

    # 풍선·주기 ---------------------------------------------------------------
    def draw_balloons(self):
        vb = self.view_bbox["front"]
        firsts: List[Inst] = []
        seen = set()
        for inst in self.insts:
            if inst.unit.id not in seen:
                seen.add(inst.unit.id)
                firsts.append(inst)
        firsts.sort(key=lambda i: ((self.rect_of("front", i)[0] + self.rect_of("front", i)[2]) / 2,
                                   int(self.d.parts[i.unit.id].item)))
        last_x = -1e18
        attrs = self.L("other")
        for k, inst in enumerate(firsts):
            r = self.rect_of("front", inst)
            cx = (r[0] + r[2]) / 2
            bx = max(cx, last_x + 80)
            last_x = bx
            by = vb[1] - 260 - (k % 2) * 90
            item = self.d.parts[inst.unit.id].item
            circ = self.msp.add_circle((bx, by), 30, dxfattribs=attrs).dxf.handle
            t = self.msp.add_text(item, height=self.st.text_h, dxfattribs=attrs)
            t.set_placement((bx, by), align=TextEntityAlignment.MIDDLE_CENTER)
            tip = self._free_tip(inst, r, cx)
            ln = self.msp.add_line((bx, by + 30), tip, dxfattribs=attrs).dxf.handle
            self.grow((bx - 30, by - 30), (bx + 30, by + 30))
            self.balloons.append({"balloon": item, "unit_key": inst.key, "bom_item": item,
                                  "_ids": [circ, t.dxf.handle, ln]})

    def _free_tip(self, inst, r, cx):
        """풍선 끝점: 기본은 정면 외형 아래쪽 가운데. 그 점이 다른(더 작은) 유닛 정면 외형 안이면 그 유닛과
        헷갈리므로, 다른 유닛과 겹치지 않는 자리를 외형 안에서 찾는다(R15, 뒤에 가려진 덮개 등)."""
        tip = (cx, r[1] + min(20.0, (r[3] - r[1]) / 2))
        others = [self.rect_of("front", i) for i in self.insts if i.unit.id != inst.unit.id]

        def hit(p):
            return any(o[0] - 1 <= p[0] <= o[2] + 1 and o[1] - 1 <= p[1] <= o[3] + 1 for o in others)
        if self.d.kind in ("m1", "m2") or not hit(tip):     # M1·M2는 R2 golden 그대로
            return tip
        for fy in (0.95, 0.85, 0.7, 0.5, 0.3, 0.1):
            for fx in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9, 0.05, 0.95):
                p = (round(r[0] + fx * (r[2] - r[0]), 3), round(r[1] + fy * (r[3] - r[1]), 3))
                if not hit(p):
                    return p
        return tip

    def draw_notes(self):
        firsts = {}
        for inst in self.insts:
            firsts.setdefault(inst.unit.id, inst)
        if self.sheet.sheet_type == "ga":
            for uid, inst in firsts.items():
                j = inst.unit.joint
                if j.type == "fixed":
                    continue
                r = self.rect_of("front", inst)
                if j.type == "prismatic":
                    ax = "XYZ"[[abs(a) for a in j.axis].index(1.0)]
                    s = f"{ax} STROKE {_num(j.range[1] - j.range[0])}"
                else:
                    s = f"ROTATION {_num(j.range[0])}~{_num(j.range[1])} DEG"
                self.text(s, (r[2] + 20, r[3] - 40), h=self.st.text_h * 0.8)
        for uid, target in self.sheet.refs.items():
            inst = firsts[uid]
            r = self.rect_of("front", inst)
            h = self.text(f"SEE DWG {target}", (r[0], r[3] + 15), h=self.st.text_h * 0.8)
            self.refs.append({"source_sheet": self.sheet.sheet_no, "marker": h, "target_sheet": target,
                              "target_view": None})

    # 부품표·표제란·도곽 -------------------------------------------------------
    def _table(self, x0: float, y0: float, widths: List[float], rows: List[List[str]], rh: float = 40.0):
        b = self.L("border")
        xs = [x0]
        for w in widths:
            xs.append(xs[-1] + w)
        n = len(rows)
        for i in range(n + 1):
            self.msp.add_line((x0, y0 - i * rh), (xs[-1], y0 - i * rh), dxfattribs=b)
        for x in xs:
            self.msp.add_line((x, y0), (x, y0 - n * rh), dxfattribs=b)
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                if cell != "":
                    self.text(cell, (xs[j] + 8, y0 - i * rh - rh + 12), h=15.0)
        self.grow((x0, y0 - n * rh), (xs[-1], y0))
        return y0 - n * rh

    def draw_bom_title(self, bom: bool = True):
        right = max(b[2] for b in self.view_bbox.values())
        top = max(b[3] for b in self.view_bbox.values())
        x0 = right + 400
        uids = []
        for inst in self.insts:
            if inst.unit.id not in uids:
                uids.append(inst.unit.id)
        uids.sort(key=lambda u: int(self.d.parts[u].item))
        rows = [[c for c, _ in BOM_COLS]]
        self.bom_rows = []
        for u in uids:
            p = self.d.parts[u]
            qty = _num(p.qty)
            rows.append([p.item, p.part_no, p.name, p.spec, qty, p.material, p.maker])
            self.bom_rows.append({"item": p.item, "part_no": p.part_no, "name": p.name, "spec": p.spec or None,
                                  "qty": float(p.qty), "material": p.material or None, "maker": p.maker or None})
        if bom:
            bottom = self._table(x0, top, [w for _, w in BOM_COLS], rows)
        else:
            self.bom_rows = []
            bottom = top + 150
        self.title_fields = {
            "drawing_no": self.sheet.sheet_no, "title": self.sheet.title,
            "equipment_name": self.d.spec.equipment.name, "revision": self.d.revision,
            "scale": self.d.scale_text, "date": self.d.date,
        }
        tb = [["DWG NO", self.sheet.sheet_no], ["TITLE", self.sheet.title],
              ["EQUIPMENT", self.d.spec.equipment.name], ["REV", self.d.revision],
              ["SCALE", self.d.scale_text], ["DATE", self.d.date]]
        self._table(x0 + 420, bottom - 150, [200, 500], tb, rh=45.0)
        e = self.extent
        m = 200.0
        self.msp.add_lwpolyline([(e[0] - m, e[1] - m), (e[2] + m, e[1] - m), (e[2] + m, e[3] + m),
                                 (e[0] - m, e[3] + m)], close=True, dxfattribs=self.L("border"))

    # 실행 -------------------------------------------------------------------
    def build(self):
        self.layout()
        self.draw_units()
        if self.sheet.sheet_type == "part":     # 단품 도면(M4): 외곽 치수·표제란만, 풍선·부품표 없음
            self.draw_part_dims()
            self.draw_bom_title(bom=False)
            return self.doc
        self.draw_dims()
        self.draw_balloons()
        self.draw_notes()
        self.draw_bom_title()
        return self.doc

    def draw_part_dims(self):
        """단품 도면 외곽 치수(뷰마다 가로·세로 1개씩). 자리 정답(치수 연결)은 만들지 않는다."""
        for view in self.sheet.views:
            b = self.view_bbox[view]
            self._dim(view, (b[0], b[1]), (b[2], b[1]), (b[0], b[1] - 40), 0)
            self._dim(view, (b[0], b[1]), (b[0], b[3]), (b[0] - 40, b[1]), 90)

    def sheet_labels(self) -> Dict[str, dict]:
        """시트 범위 자리(S01~S07, S09, S10, S12) 정답."""
        sid = f"sheet:{self.sheet.sheet_no}"
        views = [{"view_id": v, "bbox": list(self.view_bbox[v]), "kind": v,
                  "label": self.st.view_labels.get(v)} for v in self.sheet.views]
        pairs = []
        vs = self.sheet.views
        for inst in self.insts:
            for va, vb in [("front", "top"), ("front", "side_right")]:
                if va in vs and vb in vs:
                    pairs.append({"view_a": va, "group_a": inst.key, "view_b": vb, "group_b": inst.key})
        units = [{"unit_key": i.key, "view_entities": self.unit_entities[i.key],
                  "view_bbox": {v: list(b) for v, b in self.unit_bbox[i.key].items()}} for i in self.insts]
        groups = {}
        for inst in self.insts:
            if "@" in inst.key:
                uid = inst.unit.id
                g = groups.setdefault(uid, {"template": uid, "instances": [], "pitch": None})
                g["instances"].append(inst.key)
        for uid, g in groups.items():
            u = self.d.spec.unit(uid)
            rep_owner = u
            while rep_owner.repeat is None:
                rep_owner = self.d.spec.unit(rep_owner.parent)
            g["pitch"] = list(rep_owner.repeat.pitch)
        return {
            "S01": {sid: {"sheet_type": self.sheet.sheet_type}},
            "S02": {sid: {"views": views}},
            "S03": {sid: {"pairs": pairs}},
            "S04": {sid: {"unit": "mm", "view_scales": {v: 1.0 for v in vs}}},
            "S05": {sid: {"layer_roles": dict(sorted(self.used_layers.items()))}},
            "S06": {sid: dict(self.title_fields)},
            "S07": {sid: {"units": units, "unassigned": []}},
            "S09": {sid: {"rows": self.bom_rows}},
            "S10": {sid: {"links": [{k: v for k, v in b.items() if not k.startswith("_")} for b in self.balloons]}},
            "S12": {sid: {"groups": list(groups.values())}},
        }

    def axis_labels(self) -> dict:
        """설비 원점의 도면 좌표와 뷰 축 대응(자리 17). 설비 전체 도면(GA)에서만 정의."""
        o = (0.0, 0.0, 0.0)
        return {"origin_view": {v: list(self.proj(v, o)) for v in self.sheet.views},
                "axis_map": {v: AXIS_MAP[v] for v in self.sheet.views}}
