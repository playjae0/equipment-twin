"""윤곽 기반 형상(prism·lathe·hull)의 3각법 뷰 그리기.

정답 형상의 실제 투영을 그린다.
- 외곽선: 실루엣 바깥 윤곽(닫힌 폴리라인, d1은 선 분할). 원이면 CIRCLE
- 구멍: 그 뷰 시선 방향 관통 구멍은 CIRCLE + 중심선, 다른 뷰에서는 숨은선 쌍 + 중심선
- 안쪽 모서리: prism 단면 꼭짓점이 만드는 돌출 방향 선(보이면 외형선, 가려지면 숨은선),
  lathe 계단 어깨 선과 축 방향에서 본 계단 원
좌표: (dx, dy) = 그 뷰에서 유닛 경계 사각형의 최소 모서리.
"""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

import numpy as np
from shapely.geometry import LineString

from eqtwin.geom import parts as P

VIEWER = {"front": (1, -1.0), "top": (2, 1.0), "side_right": (0, 1.0)}    # 보는 사람 쪽 (축, 부호)
EXT = 8.0                                                                 # 중심선 연장


def as_circle(ring) -> Optional[Tuple[float, float, float]]:
    c = np.asarray(ring, float)
    if len(c) > 2 and np.allclose(c[0], c[-1]):
        c = c[:-1]
    if len(c) < 24:
        return None
    ctr = c.mean(axis=0)
    r = np.hypot(*(c - ctr).T)
    if r.max() - r.min() > max(3e-3, 1e-4 * r.mean()):      # 명세 좌표는 소수 3자리로 반올림돼 있다
        return None
    return round(float(ctr[0]), 3), round(float(ctr[1]), 3), round(float(r.mean()), 3)


class PartDrawer:
    def __init__(self, w, layout, view: str, inst, dx: float, dy: float):
        self.w, self.lay, self.view, self.inst = w, layout, view, inst
        self.shape = inst.unit.shape.model_dump()
        self.lo, self.hi = P.shape_bounds(self.shape)
        self.ui, self.vi, self.wi = P.VIEWS[view]
        self.dx, self.dy = dx, dy
        self.ids: List[str] = []

    # 좌표 ---------------------------------------------------------------------
    def pt(self, u: float, v: float) -> Tuple[float, float]:
        return (self.dx + u - self.lo[self.ui], self.dy + v - self.lo[self.vi])

    def _add(self, e) -> None:
        self.ids.append(e.dxf.handle)

    def line(self, a, b, role: str) -> None:
        self._add(self.lay.add_line(self.pt(*a), self.pt(*b), dxfattribs=self.w.L(role)))

    def ring(self, coords, role: str = "visible") -> None:
        c = as_circle(coords)
        if c is not None:
            self._add(self.lay.add_circle(self.pt(c[0], c[1]), c[2], dxfattribs=self.w.L(role)))
            return
        pts = [self.pt(u, v) for u, v in coords]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if not self.w.st.rect_as_lines:
            self._add(self.lay.add_lwpolyline(pts, close=True, dxfattribs=self.w.L(role)))
            return
        for k in range(len(pts)):
            self._add(self.lay.add_line(pts[k], pts[(k + 1) % len(pts)], dxfattribs=self.w.L(role)))

    def cross(self, cu: float, cv: float, r: float) -> None:
        self.line((cu - r - EXT, cv), (cu + r + EXT, cv), "center")
        self.line((cu, cv - r - EXT), (cu, cv + r + EXT), "center")

    def circle(self, cu, cv, r, role) -> None:
        self._add(self.lay.add_circle(self.pt(cu, cv), r, dxfattribs=self.w.L(role)))

    # 그리기 -------------------------------------------------------------------
    def draw(self) -> List[str]:
        sil = P.view_silhouettes(self.shape)[self.view]
        self.ring(list(sil.exterior.coords))
        for h in sil.interiors:
            self.ring(list(h.coords))
            c = as_circle(list(h.coords))
            if c:
                self.cross(*c)
        k = self.shape["kind"]
        if k == "prism":
            self._prism()
        elif k == "lathe":
            self._lathe()
        elif k == "hull":
            self._hull()
        return self.ids

    def _visible(self, poly, a_idx: int, b_idx: int, q, eps=1e-3) -> bool:
        """단면 평면(a, b)의 점 q에서 보는 사람 쪽으로 재료가 없으면 보임."""
        ax, sg = VIEWER[self.view]
        d = [0.0, 0.0]
        if ax == a_idx:
            d[0] = sg
        elif ax == b_idx:
            d[1] = sg
        else:
            return True
        big = 1e6
        ray = LineString([(q[0] + d[0] * eps, q[1] + d[1] * eps), (q[0] + d[0] * big, q[1] + d[1] * big)])
        return poly.intersection(ray).length < 1e-6

    def _prism(self) -> None:
        p = self.shape["params"]
        a, b, t = P.PLANE[p["axis"]]
        if self.wi == t:
            return
        poly = P.prism_poly(p)
        L = float(p["length"])
        cross_ax = a if self.wi == b else b                   # 이 뷰에 보이는 단면 좌표
        ci = 0 if cross_ax == a else 1
        lo, hi = self.lo[cross_ax], self.hi[cross_ax]

        def seg(c, role):
            if self.ui == t:
                self.line((0.0, c), (L, c), role)
            else:
                self.line((c, 0.0), (c, L), role)

        done = {}
        for q in list(poly.exterior.coords)[:-1]:
            c = round(q[ci], 6)
            if c <= lo + 1e-6 or c >= hi - 1e-6:
                continue
            vis = self._visible(poly, a, b, q)
            done[c] = done.get(c, False) or vis
        for h in poly.interiors:
            hc = as_circle(list(h.coords))
            if hc:
                cc = (hc[0], hc[1])[ci]
                for c in (cc - hc[2], cc + hc[2]):
                    seg(c, "hidden")
                if self.ui == t:
                    self.line((-EXT, cc), (L + EXT, cc), "center")
                else:
                    self.line((cc, -EXT), (cc, L + EXT), "center")
                continue
            for q in list(h.coords)[:-1]:
                c = round(q[ci], 6)
                done[c] = done.get(c, False) or self._visible(poly, a, b, q)
        for c, vis in sorted(done.items()):
            seg(c, "visible" if vis else "hidden")

    def _lathe(self) -> None:
        p = self.shape["params"]
        a, b, t = P.PLANE[p["axis"]]
        prof = P.lathe_profile(p)
        R = P.lathe_radius(p)
        ax_view, sg = VIEWER[self.view]
        if self.wi == t:
            toward = sg                                       # 보는 사람 쪽 t 방향 부호
            circ = {}
            ends = [(prof[0, 1], -1.0), (prof[-1, 1], 1.0)]
            sh = [(prof[k, 1], prof[k + 1, 1]) for k in range(len(prof) - 1) if abs(prof[k, 0] - prof[k + 1, 0]) < 1e-9]
            for r, nrm in ends:
                circ[round(r, 6)] = circ.get(round(r, 6), False) or nrm == toward
            for rl, rr in sh:
                nrm = 1.0 if rl > rr else -1.0
                for r in (rl, rr):
                    circ[round(r, 6)] = circ.get(round(r, 6), False) or nrm == toward
            for r, vis in sorted(circ.items()):
                if abs(r - R) < 1e-6:
                    continue
                self.circle(R, R, r, "visible" if vis else "hidden")
            self.cross(R, R, R)
            return
        for k in range(len(prof) - 1):
            if abs(prof[k, 0] - prof[k + 1, 0]) < 1e-9:
                tk, rs = prof[k, 0], min(prof[k, 1], prof[k + 1, 1])
                if self.ui == t:
                    self.line((tk, R - rs), (tk, R + rs), "visible")
                else:
                    self.line((R - rs, tk), (R + rs, tk), "visible")
        t0, t1 = prof[0, 0], prof[-1, 0]
        if self.ui == t:
            self.line((t0 - EXT, R), (t1 + EXT, R), "center")
        else:
            self.line((R, t0 - EXT), (R, t1 + EXT), "center")

    def _hull(self) -> None:
        """다른 뷰의 관통 구멍 → 이 뷰의 숨은선 쌍(재료가 있는 구간만) + 중심선."""
        p = self.shape["params"]
        for hv, d in (p.get("views") or {}).items():
            if hv == self.view:
                continue
            hu, hvv, hw = P.VIEWS[hv]
            for h in d.get("holes") or []:
                c = as_circle(h)
                if not c:
                    continue
                cu, cv, r = c
                shared = hu if hu in (self.ui, self.vi) else (hvv if hvv in (self.ui, self.vi) else None)
                if shared is None or hw not in (self.ui, self.vi):
                    continue
                cc = cu if shared == hu else cv
                for lo_w, hi_w in self._material(hv, cu, cv, hw):
                    for x in (cc - r, cc + r):
                        a = {shared: x, hw: lo_w}
                        b = {shared: x, hw: hi_w}
                        self.line((a[self.ui], a[self.vi]), (b[self.ui], b[self.vi]), "hidden")
                    a = {shared: cc, hw: lo_w - EXT}
                    b = {shared: cc, hw: hi_w + EXT}
                    self.line((a[self.ui], a[self.vi]), (b[self.ui], b[self.vi]), "center")

    def _material(self, hv, cu, cv, hw):
        """구멍 중심선(뷰 hv의 (cu, cv), 시선 hw)을 따라 재료가 있는 구간: 다른 두 뷰 윤곽 구간의 교집합."""
        views = P.hull_views(self.shape["params"])
        hu, hvv, _ = P.VIEWS[hv]
        sets = []
        for ov, (ou, ovv, _) in P.VIEWS.items():
            if ov == hv:
                continue
            fixed_ax, val = (hu, cu) if hu in (ou, ovv) else (hvv, cv)
            si = 0 if ou == fixed_ax else 1
            sets.append(P._cross_intervals(views[ov], si, val, self.lo[hw], self.hi[hw]))
        out = []
        for a0, a1 in sets[0]:
            for b0, b1 in sets[1]:
                lo, hi = max(a0, b0), min(a1, b1)
                if hi - lo > 1e-6:
                    out.append((round(lo, 6), round(hi, 6)))
        return out
