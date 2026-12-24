"""LLM 모델링 코드가 받는 `dwg` 도우미(계획서 09 4.3). 값은 도면 읽기 결과(번호 L·D·C)에서 온다.

자료(dict) 형식:
    {"size": [Dx, Dy, Dz],                       # 부품 외곽 상자(mm). 뷰 외곽에서 계산
     "views": {"front": {"w": .., "h": ..}, ...},  # 뷰 외곽 크기(mm)
     "profiles": {"L1": {"view": "front", "segs": [{"type": "line", "p": [u0, v0, u1, v1]},
                                                   {"type": "arc", "c": [u, v], "r": r, "a0": deg, "a1": deg,
                                                    "ccw": true}, ...]}},
     "dims": {"D1": {"value": 100.0}},
     "circles": {"C1": {"view": "top", "c": [u, v], "r": 5.0}}}
뷰 좌표(u, v)는 그 뷰 외곽 상자의 왼쪽 아래가 (0, 0)이고 mm 단위다(뷰 축척 반영 뒤).

헬퍼 5개(계획서 09 11.3, LLM 코드가 쓰는 주 API): extrude_profile·cut_profile·revolve_profile·hole_at·safe_fillet.
깊이를 주지 않으면 그 뷰 방향의 외곽 깊이 전체(관통)다. safe_fillet은 실패하면 형상을 그대로 두고 warnings에 남긴다.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import cadquery as cq

from .views import VIEWS, local_to_world, ydir


class DwgError(ValueError):
    pass


class View:
    def __init__(self, dwg: "Dwg", name: str):
        if name not in VIEWS or name == "iso":
            raise DwgError(f"뷰 이름 {name!r}: front·top·right·left·bottom·back 중 하나")
        self.dwg, self.name = dwg, name

    def plane(self, depth: float = 0.0) -> cq.Plane:
        """가까운 면에서 안쪽으로 depth만큼 들어간 평면. 법선은 눈 쪽(바깥), 그래서 안쪽 돌출은 음수 거리."""
        size = self.dwg.size
        o = local_to_world(self.name, 0.0, 0.0, size, depth)
        toward, xdir = VIEWS[self.name]
        return cq.Plane(origin=o, xDir=xdir, normal=toward)

    def workplane(self, depth: float = 0.0) -> cq.Workplane:
        return cq.Workplane(self.plane(depth))

    def to3d(self, u: float, v: float, depth: float = 0.0) -> Tuple[float, float, float]:
        return local_to_world(self.name, u, v, self.dwg.size, depth)

    def solid(self, profile, depth: float, start: float = 0.0) -> cq.Workplane:
        """윤곽(L 번호 또는 Wire)을 가까운 면에서 start만큼 들어간 곳부터 안쪽으로 depth만큼 돌출한 솔리드."""
        w = self.dwg.profile(profile) if isinstance(profile, str) else profile
        wp = cq.Workplane(self.plane(start))
        f = cq.Face.makeFromWires(_to_plane(w, wp.plane))
        return cq.Workplane(self.plane(start)).add(cq.Solid.extrudeLinear(f, cq.Vector(*_neg(VIEWS[self.name][0], depth))))

    def cut(self, body, profile, depth: float, start: float = 0.0) -> cq.Workplane:
        """body에서 윤곽을 안쪽으로 depth만큼 파낸다(관통이면 depth를 외곽 깊이 이상으로)."""
        return _wp(body).cut(self.solid(profile, depth, start))

    def holes(self, body, circles: Sequence[str], depth: float, start: float = 0.0) -> cq.Workplane:
        """원 번호들 위치에 그 지름으로 안쪽 depth만큼 구멍."""
        out = _wp(body)
        for cid in circles:
            c = self.dwg.circle(cid, self.name)
            cyl = cq.Solid.makeCylinder(c["r"], depth, cq.Vector(*self.to3d(c["c"][0], c["c"][1], start)),
                                        cq.Vector(*_neg(VIEWS[self.name][0], 1.0)))
            out = out.cut(cyl)
        return out

    def revolve(self, profile, axis_u: Tuple[float, float], axis_v: Tuple[float, float], angle: float = 360.0,
                depth: float = 0.0) -> cq.Workplane:
        """뷰 평면(깊이 depth)에 놓인 윤곽을 뷰 안 직선(axis_u → axis_v, 뷰 좌표)을 축으로 회전."""
        w = self.dwg.profile(profile) if isinstance(profile, str) else profile
        pl = self.plane(depth)
        f = cq.Face.makeFromWires(_to_plane(w, pl))
        a = cq.Vector(*self.to3d(axis_u[0], axis_u[1], depth))
        b = cq.Vector(*self.to3d(axis_v[0], axis_v[1], depth))
        return cq.Workplane(pl).add(cq.Solid.revolve(f, angle, a, b))


def _neg(v, d):
    return (-v[0] * d, -v[1] * d, -v[2] * d)


def _wp(body) -> cq.Workplane:
    return body if isinstance(body, cq.Workplane) else cq.Workplane().add(body)


def _to_plane(w: "cq.Wire", pl: cq.Plane) -> "cq.Wire":
    """뷰 2D(XY 평면)로 만든 Wire를 뷰 평면으로 옮긴다."""
    return w.transformShape(pl.rG)


class Dwg:
    def __init__(self, data: dict):
        self.data = data or {}
        self.size = tuple(float(x) if x is not None else 0.0 for x in self.data.get("size", (0.0, 0.0, 0.0)))
        self.used_numbers: List[str] = []
        self.warnings: List[dict] = []

    # ---- 뷰 --------------------------------------------------------------------------------
    def view(self, name: str) -> View:
        return View(self, name)

    def views(self) -> List[str]:
        return list((self.data.get("views") or {}).keys())

    # ---- 값 --------------------------------------------------------------------------------
    def dim(self, did: str) -> float:
        d = (self.data.get("dims") or {}).get(did)
        if d is None:
            raise DwgError(f"치수 번호 {did} 없음")
        self.used_numbers.append(did)
        return float(d["value"])

    def circle(self, cid: str, view: str = "") -> dict:
        c = (self.data.get("circles") or {}).get(cid)
        if c is None:
            raise DwgError(f"원 번호 {cid} 없음")
        if view and c.get("view") != view:
            raise DwgError(f"원 {cid}는 {c.get('view')} 뷰에 있음({view} 아님)")
        self.used_numbers.append(cid)
        return c

    def dia(self, cid: str) -> float:
        return 2.0 * float(self.circle(cid)["r"])

    def rad(self, cid: str) -> float:
        return float(self.circle(cid)["r"])

    def center(self, cid: str) -> Tuple[float, float]:
        c = self.circle(cid)
        return (float(c["c"][0]), float(c["c"][1]))

    def centers(self, *cids: str) -> List[Tuple[float, float]]:
        return [self.center(c) for c in cids]

    # ---- 윤곽 --------------------------------------------------------------------------------
    def profile(self, lid: str) -> "cq.Wire":
        """닫힌 외형 L → 뷰 2D(XY)의 Wire(선분·호 그대로). View.solid/revolve가 뷰 평면으로 옮긴다."""
        p = (self.data.get("profiles") or {}).get(lid)
        if p is None:
            raise DwgError(f"윤곽 번호 {lid} 없음")
        self.used_numbers.append(lid)
        return wire_from_segments(p["segs"])

    # ---- 헬퍼 5개 ----------------------------------------------------------------------------
    def depth(self, view: str) -> float:
        """뷰 방향(눈 → 안쪽)의 외곽 깊이."""
        dx, dy, dz = self.size
        return {"front": dy, "back": dy, "top": dz, "bottom": dz, "right": dx, "left": dx}[View(self, view).name]

    def _through(self, body, view: str, start: float) -> Tuple[float, float]:
        """관통(depth 없음)일 때 (start, 길이). 도면 깊이를 모르거나(0) 몸체가 더 두꺼워도 끝까지 뚫도록
        몸체 대각선만큼 바깥에서 시작해 반대쪽 바깥까지. 시작 위치를 준 경우는 그대로."""
        d = self.depth(view)
        if start or body is None:
            return start, d - start
        try:
            bb = _wp(body).val().BoundingBox()
            m = max(bb.DiagonalLength, 1.0)
        except Exception:   # noqa: BLE001 - 빈 몸체 등
            return start, d - start
        w = {"code": "through_depth_from_body", "view": view}
        if d <= 0 and w not in self.warnings:
            self.warnings.append(w)
        return -m, max(d, 0.0) + 2 * m

    def extrude_profile(self, view: str, profile, depth: Optional[float] = None, start: float = 0.0) -> cq.Workplane:
        """뷰의 윤곽(L 번호)을 가까운 면에서 start만큼 들어간 곳부터 안쪽으로 depth만큼(없으면 끝까지) 돌출."""
        d = self.depth(view) - start if depth is None else depth
        return self.view(view).solid(profile, d, start)

    def cut_profile(self, body, view: str, profile, depth: Optional[float] = None, start: float = 0.0) -> cq.Workplane:
        """body에서 뷰의 윤곽을 안쪽으로 파냄. depth 없으면 관통."""
        if depth is None:
            start, d = self._through(body, view, start)
        else:
            d = depth
        return self.view(view).cut(body, profile, d, start)

    def revolve_profile(self, view: str, profile, axis_a: Tuple[float, float], axis_b: Tuple[float, float],
                        angle: float = 360.0, depth: float = 0.0) -> cq.Workplane:
        """뷰 평면(깊이 depth)의 윤곽을 뷰 좌표 직선 axis_a → axis_b 둘레로 회전."""
        return self.view(view).revolve(profile, axis_a, axis_b, angle, depth)

    def hole_at(self, body, view: str, at, d: Optional[float] = None, depth: Optional[float] = None,
                start: float = 0.0) -> cq.Workplane:
        """구멍. at: 원 번호(C) 또는 뷰 좌표 (u, v). d: 지름(없으면 원의 지름). depth 없으면 관통."""
        if isinstance(at, str):
            c = self.circle(at, view)
            u, v = c["c"]
            dia = 2.0 * float(c["r"]) if d is None else float(d)
        else:
            u, v = at
            if d is None:
                raise DwgError("hole_at: 좌표로 줄 때는 지름 d가 필요")
            dia = float(d)
        if depth is None:
            start, dep = self._through(body, view, start)
        else:
            dep = depth
        vw = self.view(view)
        cyl = cq.Solid.makeCylinder(dia / 2.0, dep, cq.Vector(*vw.to3d(u, v, start)),
                                    cq.Vector(*_neg(VIEWS[view][0], 1.0)))
        return _wp(body).cut(cyl)

    def safe_fillet(self, body, edges: str, r: float, chamfer: bool = False) -> cq.Workplane:
        """edges(cadquery 선택 문자열, 예: "|Z")에 필렛(chamfer=True면 모따기). 실패하면 그대로 두고 경고."""
        wp = _wp(body)
        try:
            out = wp.edges(edges).chamfer(r) if chamfer else wp.edges(edges).fillet(r)
            if not out.val().isValid():
                raise ValueError("결과 형상이 유효하지 않음")
            return out
        except Exception as e:   # noqa: BLE001 - OCC 오류 종류가 여러 가지
            self.warnings.append({"code": "fillet_failed", "edges": edges, "r": r, "chamfer": chamfer,
                                  "error": f"{type(e).__name__}: {str(e)[:80]}"})
            return wp

    def profile_view(self, lid: str) -> str:
        p = (self.data.get("profiles") or {}).get(lid)
        if p is None:
            raise DwgError(f"윤곽 번호 {lid} 없음")
        return p["view"]


def wire_from_segments(segs: List[dict]) -> "cq.Wire":
    """선·호 조각 → 닫힌 Wire. 도면 끝점이 아주 조금(크기의 0.1% 이하) 어긋나면 앞 조각 끝점에 맞춘다
    (OCC는 1e-7 넘게 떨어진 끝점을 잇지 않는다)."""
    if len(segs) == 1 and segs[0]["type"] == "circle":
        (cx, cy), r = segs[0]["c"], segs[0]["r"]
        return cq.Wire.assembleEdges([cq.Edge.makeCircle(r, cq.Vector(cx, cy, 0))])
    pts = []   # (시작, 중간 또는 None, 끝)
    for s in segs:
        t = s["type"]
        if t == "line":
            u0, v0, u1, v1 = s["p"]
            pts.append([(u0, v0), None, (u1, v1)])
        elif t == "arc":
            (cx, cy), r = s["c"], s["r"]
            a0, a1 = s["a0"], s["a1"]
            if s.get("ccw", True):
                am = a0 + ((a1 - a0) % 360.0 or 360.0) / 2
            else:
                am = a0 - ((a0 - a1) % 360.0 or 360.0) / 2

            def pt(a, cx=cx, cy=cy, r=r):
                return (cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            pts.append([pt(a0), pt(am), pt(a1)])
        elif t == "circle":
            raise DwgError("윤곽 조각 종류 circle(다른 조각과 함께)")
        else:
            raise DwgError(f"윤곽 조각 종류 {t}")
    xs = [q[0] for p3 in pts for q in (p3[0], p3[2])]
    ys = [q[1] for p3 in pts for q in (p3[0], p3[2])]
    snap = 1e-3 * max(1.0, math.hypot(max(xs) - min(xs), max(ys) - min(ys)))
    n = len(pts)
    for k in range(n):
        j = (k + 1) % n
        a, b = pts[k][2], pts[j][0]
        if 0 < math.dist(a, b) <= snap:
            # 호 끝점은 원 위에 정확히 있으므로 선 끝점을 호에 맞춘다. 호를 움직이면 세 점 호의 중심이 틀어져
            # 접한 평면을 아주 조금 넘는 면이 생기고, 그 면이 다른 솔리드와의 불리언(교차·합치기)을 비게 만든다(K2).
            if pts[k][1] is None and pts[j][1] is not None:
                pts[k][2] = b
            else:
                pts[j][0] = a
    edges = []
    for p0, pm, p1 in pts:
        v0, v1 = cq.Vector(p0[0], p0[1], 0), cq.Vector(p1[0], p1[1], 0)
        if pm is None:
            edges.append(cq.Edge.makeLine(v0, v1))
        else:
            edges.append(cq.Edge.makeThreePointArc(v0, cq.Vector(pm[0], pm[1], 0), v1))
    try:
        return cq.Wire.assembleEdges(edges)
    except Exception as e:   # noqa: BLE001 - OCC 오류 종류가 여러 가지
        raise DwgError(f"윤곽이 닫힌 선으로 이어지지 않음: {e}") from e
