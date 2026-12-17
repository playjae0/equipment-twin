"""조립 3D를 그림(PNG)으로: numpy z-버퍼 소프트웨어 렌더러(raster-1.0).

브라우저·GPU 없이 작업대 3D와 같은 모습(불투명 면, 조명, 유닛별 색, 모서리 선, 바닥 격자·그림자, 선택 강조)을
캡처·보고서에 쓰려고 만든다. 작업대 화면은 같은 규칙으로 WebGL(eqtwin/ui/static/viewer.js)이 그린다.

- 카메라: 작업대와 같은 궤도(yaw·pitch, Z가 위), 원근(fov 0.8 rad) 또는 직교(ortho, 시험용)
- 면: 삼각형마다 평면 법선, 반구 조명 + 주광 + 보조광. 2배 크기로 그린 뒤 줄여 계단 현상 감소
- 선: 이웃 면과 30도 이상 꺾이는 모서리·열린 모서리를 깊이 검사해 짙은 선으로
- 바닥: 설비 최저 높이에 격자, 유닛을 바닥에 수직 투영한 그림자
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

RASTER_VERSION = "raster-1.0"

# 유닛 색(작업대 viewer.js의 UNIT_PALETTE와 같은 값). 차분한 색 12개를 유닛 순서대로
UNIT_PALETTE = [
    (0.36, 0.55, 0.78), (0.86, 0.60, 0.30), (0.42, 0.68, 0.48), (0.74, 0.44, 0.44), (0.58, 0.50, 0.76),
    (0.40, 0.68, 0.72), (0.80, 0.72, 0.38), (0.62, 0.62, 0.66), (0.50, 0.62, 0.40), (0.76, 0.52, 0.64),
    (0.46, 0.58, 0.64), (0.70, 0.58, 0.46),
]
HL_COLOR = (0.96, 0.45, 0.12)
BG_TOP, BG_BOTTOM = np.array([0.93, 0.95, 0.98]), np.array([0.80, 0.84, 0.89])
GROUND = np.array([0.88, 0.89, 0.90])
GRID = np.array([0.74, 0.76, 0.79])
EDGE = np.array([0.16, 0.18, 0.22])
CREASE_DEG = 30.0
FOV = 0.8
KEY_LIGHT = np.array([0.4, -0.6, 0.8])
FILL_LIGHT = np.array([-0.5, 0.4, 0.3])


def unit_color(i: int) -> Tuple[float, float, float]:
    return UNIT_PALETTE[i % len(UNIT_PALETTE)]


@dataclass
class Item:
    """그릴 물체 하나: 세계 좌표 꼭짓점·면, 색, 강조 여부."""
    vertices: np.ndarray
    faces: np.ndarray
    color: Tuple[float, float, float]
    highlight: bool = False
    key: str = ""


@dataclass
class Camera:
    yaw: float = -0.9
    pitch: float = 0.45
    target: Optional[Sequence[float]] = None
    dist: Optional[float] = None
    ortho: bool = False

    VIEWS = {"iso": (-0.9, 0.45), "front": (-math.pi / 2, 0.0), "top": (-math.pi / 2, math.pi / 2 - 1e-4),
             "side_right": (0.0, 0.0)}

    @classmethod
    def named(cls, name: str, ortho: bool = False) -> "Camera":
        y, p = cls.VIEWS[name]
        return cls(yaw=y, pitch=p, ortho=ortho)


def _normalize(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n == 0, 1, n)


def feature_edges(v: np.ndarray, f: np.ndarray, crease_deg: float = CREASE_DEG) -> np.ndarray:
    """꺾이는 모서리(이웃 면 법선 각 ≥ crease)와 열린 모서리. (k, 2) 꼭짓점 번호."""
    fn = _normalize(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]))
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    fid = np.tile(np.arange(len(f)), 3)
    # 같은 위치 꼭짓점을 하나로(번호가 달라도 같은 점이면 이웃)
    _, inv = np.unique(np.round(v, 6), axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    es = np.sort(inv[e], axis=1)
    order = np.lexsort((es[:, 1], es[:, 0]))
    es, fid, e = es[order], fid[order], e[order]
    same = np.all(es[1:] == es[:-1], axis=1)
    keep = np.ones(len(es), bool)
    cos_t = math.cos(math.radians(crease_deg))
    # 짝이 있는 모서리: 두 면 법선 비교. 첫 번째에만 판정을 남기고 두 번째는 버린다
    idx = np.nonzero(same)[0]
    flat = np.einsum("ij,ij->i", fn[fid[idx]], fn[fid[idx + 1]]) >= cos_t
    keep[idx[flat]] = False
    keep[idx + 1] = False
    return e[keep]


class Raster:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        yy = np.linspace(0, 1, h)[:, None, None]
        self.rgb = (BG_TOP * (1 - yy) + BG_BOTTOM * yy) * np.ones((h, w, 3))
        self.z = np.full((h, w), np.inf)
        self.mask = np.zeros((h, w), bool)        # 물체가 그려진 칸(시험용)

    def tri(self, p: np.ndarray, colors: np.ndarray, is_obj: bool = True, z_bias: float = 0.0) -> None:
        """화면 삼각형 (n,3,3)(x,y,깊이)를 면 색 (n,3)으로."""
        w, h = self.w, self.h
        for t, c in zip(p, colors):
            x0, x1 = max(int(math.floor(t[:, 0].min())), 0), min(int(math.ceil(t[:, 0].max())), w - 1)
            y0, y1 = max(int(math.floor(t[:, 1].min())), 0), min(int(math.ceil(t[:, 1].max())), h - 1)
            if x0 > x1 or y0 > y1:
                continue
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
            den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(den) < 1e-12:
                continue
            xs = np.arange(x0, x1 + 1) + 0.5
            ys = np.arange(y0, y1 + 1)[:, None] + 0.5
            l1 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / den
            l2 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / den
            l3 = 1 - l1 - l2
            inside = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
            if not inside.any():
                continue
            z = l1 * az + l2 * bz + l3 * cz + z_bias
            zb = self.z[y0:y1 + 1, x0:x1 + 1]
            upd = inside & (z < zb)
            if not upd.any():
                continue
            zb[upd] = z[upd]
            self.rgb[y0:y1 + 1, x0:x1 + 1][upd] = c
            if is_obj:
                self.mask[y0:y1 + 1, x0:x1 + 1][upd] = True

    def lines(self, a: np.ndarray, b: np.ndarray, color, width: float = 1.0, eps: float = 0.0) -> None:
        """화면 선분(깊이 포함)을 깊이 검사해 그린다. eps = 깊이 여유(면 위 선이 묻히지 않게)."""
        if len(a) == 0:
            return
        L = np.maximum(np.abs(b[:, :2] - a[:, :2]).max(axis=1), 1.0)
        n = np.ceil(L * 1.5).astype(int) + 1
        tot = int(n.sum())
        seg = np.repeat(np.arange(len(a)), n)
        start = np.cumsum(n) - n
        t = (np.arange(tot) - np.repeat(start, n)) / np.maximum(np.repeat(n, n) - 1, 1)
        pts = a[seg] + (b[seg] - a[seg]) * t[:, None]
        r = int(max(round(width / 2), 0))
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                x = np.floor(pts[:, 0]).astype(int) + dx
                y = np.floor(pts[:, 1]).astype(int) + dy
                ok = (x >= 0) & (x < self.w) & (y >= 0) & (y < self.h)
                x, y, z = x[ok], y[ok], pts[ok, 2]
                zb = self.z[y, x]
                vis = ~np.isfinite(zb) | (z <= zb + eps * np.abs(zb))
                self.rgb[y[vis], x[vis]] = color


class Renderer:
    """Items → 그림. 카메라는 물체 전체 경계 상자로 맞춘다."""

    def __init__(self, items: List[Item], width: int = 1200, height: int = 900, camera: Optional[Camera] = None,
                 ssaa: int = 2, ground: bool = True, edges: bool = True):
        self.items = items
        self.W, self.H = width, height
        self.cam = camera or Camera()
        self.s = max(1, int(ssaa))
        self.ground = ground
        self.edges = edges
        allv = np.concatenate([it.vertices for it in items]) if items else np.zeros((1, 3))
        self.lo, self.hi = allv.min(0), allv.max(0)
        self.span = float(max((self.hi - self.lo).max(), 1.0))
        if self.cam.target is None and self.cam.dist is None and not self.cam.ortho:
            self._tight_fit()

    def _tight_fit(self, fill: float = 0.88) -> None:
        """경계 상자 모서리 8개가 화면의 fill 비율을 채우도록 거리·중심을 맞춘다(캡처용)."""
        corners = np.array([[x, y, z] for x in (self.lo[0], self.hi[0]) for y in (self.lo[1], self.hi[1])
                            for z in (self.lo[2], self.hi[2])])
        self.cam.target = list((self.lo + self.hi) / 2)
        self.cam.dist = self.fit_dist()
        for _ in range(4):
            p = self.project(corners, self.W, self.H)
            ex, ey = np.ptp(p[:, 0]), np.ptp(p[:, 1])
            k = max(ex / (fill * self.W), ey / (fill * self.H))
            _, R, _, _ = self._view()
            cx, cy = (p[:, 0].min() + p[:, 0].max()) / 2 - self.W / 2, (p[:, 1].min() + p[:, 1].max()) / 2 - self.H / 2
            f = 1 / math.tan(FOV / 2)
            world_per_px = self.cam.dist / (self.H / 2 * f)
            self.cam.target = list(np.array(self.cam.target) + R[0] * cx * world_per_px - R[1] * cy * world_per_px)
            self.cam.dist *= k

    # 카메라 ---------------------------------------------------------------------
    def fit_dist(self, margin: float = 1.08) -> float:
        """경계 구가 화면에 꼭 맞는 거리(작업대 viewer.js fitDist와 같은 식)."""
        radius = 0.5 * float(np.linalg.norm(self.hi - self.lo)) or 1.0
        half_v = FOV / 2
        half_h = math.atan(math.tan(half_v) * self.W / self.H)
        return radius * margin / math.sin(min(half_v, half_h))

    def _view(self):
        c = self.cam
        tgt = np.array(c.target if c.target is not None else (self.lo + self.hi) / 2, float)
        dist = c.dist if c.dist is not None else self.fit_dist()
        eye = tgt + dist * np.array([math.cos(c.pitch) * math.cos(c.yaw), math.cos(c.pitch) * math.sin(c.yaw),
                                     math.sin(c.pitch)])
        z = _normalize(eye - tgt)
        up = np.array([0, 0, 1.0]) if abs(z[2]) < 0.999 else np.array([0, 1.0, 0])
        x = _normalize(np.cross(up, z))
        y = np.cross(z, x)
        return eye, np.stack([x, y, z]), tgt, dist

    def project(self, pts: np.ndarray, W: int, H: int) -> np.ndarray:
        """세계 점 → 화면 (x 오른쪽, y 아래, 깊이 = 카메라 거리)."""
        eye, R, tgt, dist = self._view()
        cpt = (pts - eye) @ R.T                      # 카메라 좌표(시선 = -z)
        depth = -cpt[:, 2]
        if self.cam.ortho:
            half = self.span * 0.75
            k = min(W, H) / (2 * half)
            sx, sy = cpt[:, 0] * k, cpt[:, 1] * k
        else:
            f = 1 / math.tan(FOV / 2)
            d = np.maximum(depth, 1e-6)
            k = H / 2 * f
            sx, sy = cpt[:, 0] / d * k, cpt[:, 1] / d * k
            depth = -1.0 / d                         # 1/거리는 화면에서 선형 → 큰 삼각형도 깊이가 맞다
        return np.column_stack([W / 2 + sx, H / 2 - sy, depth])

    # 그리기 ---------------------------------------------------------------------
    def _shade(self, n: np.ndarray, base: np.ndarray) -> np.ndarray:
        kl, fl = _normalize(KEY_LIGHT), _normalize(FILL_LIGHT)
        hemi = 0.5 + 0.5 * n[:, 2]                  # 위를 보는 면은 밝게(하늘), 아래는 어둡게(바닥)
        lam = (0.30 + 0.16 * hemi + 0.48 * np.clip(n @ kl, 0, None) + 0.16 * np.clip(n @ fl, 0, None))
        return np.clip(base * lam[:, None], 0, 1)

    def render(self) -> np.ndarray:
        W, H = self.W * self.s, self.H * self.s
        r = Raster(W, H)
        eye = self._view()[0]
        zg = float(self.lo[2])
        if self.ground:
            self._draw_ground(r, W, H, zg)
        any_hl = any(it.highlight for it in self.items)
        for it in self.items:
            v, f = it.vertices, it.faces
            if len(f) == 0:
                continue
            tri = v[f]
            n = _normalize(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]))
            # 카메라를 등진 면도 그린다(열린 mesh 대비): 법선을 카메라 쪽으로 뒤집어 음영
            cen = tri.mean(axis=1)
            back = np.einsum("ij,ij->i", n, eye - cen) < 0
            n[back] *= -1
            base = np.array(HL_COLOR if it.highlight else it.color, float)
            if any_hl and not it.highlight:
                base = base * 0.45 + 0.55 * np.array([0.92, 0.93, 0.95])    # 선택 밖은 옅게
            cols = self._shade(n, np.tile(base, (len(f), 1)))
            p = self.project(v, W, H)[f]
            r.tri(p, cols)
        if self.edges:
            for it in self.items:
                e = feature_edges(it.vertices, it.faces)
                if len(e) == 0:
                    continue
                p = self.project(it.vertices, W, H)
                col = EDGE if (it.highlight or not any_hl) else EDGE * 0.4 + 0.6 * np.array([0.9, 0.9, 0.92])
                r.lines(p[e[:, 0]], p[e[:, 1]], col, width=self.s * 1.0, eps=2e-3)
        img = r.rgb
        if self.s > 1:
            img = img.reshape(self.H, self.s, self.W, self.s, 3).mean(axis=(1, 3))
            self.mask = r.mask.reshape(self.H, self.s, self.W, self.s).mean(axis=(1, 3)) >= 0.5
        else:
            self.mask = r.mask
        return (np.clip(img, 0, 1) * 255).round().astype(np.uint8)

    def _near_ok(self, pts: np.ndarray) -> np.ndarray:
        """카메라 앞쪽(가까운 면 너머)에 있는 점인지."""
        eye, R, _, _ = self._view()
        return -((pts - eye) @ R[2]) > self.span * 0.02

    def _draw_ground(self, r: Raster, W: int, H: int, zg: float) -> None:
        c = (self.lo + self.hi) / 2
        half = self.span * 0.9
        step = _nice_step(self.span / 8)
        x0, x1 = math.floor((c[0] - half) / step) * step, math.ceil((c[0] + half) / step) * step
        y0, y1 = math.floor((c[1] - half) / step) * step, math.ceil((c[1] + half) / step) * step
        dz = self.span * 1e-3                          # 바닥은 설비 최저면보다 아주 조금 아래(물체·그림자가 덮음)
        g = zg - 2 * dz
        # 바닥 판: 작은 칸으로 나눠 카메라 뒤로 가는 칸은 버린다
        n = 24
        gx, gy = np.linspace(x0, x1, n + 1), np.linspace(y0, y1, n + 1)
        P = np.array([[x, y, g] for y in gy for x in gx])
        ok = self._near_ok(P)
        pp = self.project(P, W, H)
        tris = []
        for j in range(n):
            for i in range(n):
                a, b, cc, d = j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i
                if ok[[a, b, cc, d]].all():
                    tris += [pp[[a, b, cc]], pp[[a, cc, d]]]
        if tris:
            r.tri(np.stack(tris), np.tile(GROUND, (len(tris), 1)), is_obj=False)
        # 그림자: 유닛 면을 바닥에 수직 투영
        sh = GROUND * 0.80
        for it in self.items:
            v = it.vertices.copy()
            v[:, 2] = zg - dz
            if not self._near_ok(v).all():
                continue
            r.tri(self.project(v, W, H)[it.faces], np.tile(sh, (len(it.faces), 1)), is_obj=False)
        # 격자선: 짧은 조각으로 나눠 카메라 앞 조각만
        a, b = [], []
        t = np.linspace(0, 1, 41)
        for x in np.arange(x0, x1 + step / 2, step):
            q = np.column_stack([np.full_like(t, x), y0 + (y1 - y0) * t, np.full_like(t, g)])
            a.append(q[:-1]); b.append(q[1:])
        for y in np.arange(y0, y1 + step / 2, step):
            q = np.column_stack([x0 + (x1 - x0) * t, np.full_like(t, y), np.full_like(t, g)])
            a.append(q[:-1]); b.append(q[1:])
        A, B = np.concatenate(a), np.concatenate(b)
        keep = self._near_ok(A) & self._near_ok(B)
        r.lines(self.project(A[keep], W, H), self.project(B[keep], W, H), GRID, width=max(1, self.s // 2), eps=1e-4)


def _nice_step(x: float) -> float:
    e = 10 ** math.floor(math.log10(max(x, 1e-9)))
    for m in (1, 2, 5, 10):
        if m * e >= x:
            return m * e
    return 10 * e


def assembly_items(asm, highlight: Iterable[str] = ()) -> List[Item]:
    """Assembly → Item 목록. 유닛 색은 명세 유닛 순서로(작업대와 같음)."""
    hl = set(highlight)
    order = {u.id: i for i, u in enumerate(asm.spec.units)}
    out = []
    for key in asm.order:
        m = asm.world_mesh(key)
        uid = asm.nodes[key].unit.id
        out.append(Item(np.asarray(m.vertices, float), np.asarray(m.faces, int), unit_color(order.get(uid, 0)),
                        key in hl or uid in hl, key))
    return out


def save_png(img: np.ndarray, out) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.image as mpimg
    from pathlib import Path
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    mpimg.imsave(out, img)


def render_assembly_png(asm, out, highlight: Iterable[str] = (), width: int = 1200, height: int = 900,
                        view: str = "iso") -> "Path":
    from pathlib import Path
    img = Renderer(assembly_items(asm, highlight), width, height, Camera.named(view)).render()
    save_png(img, out)
    return Path(out)


def glb_items(path, highlight: Iterable[str] = (), unit_order: Sequence[str] = ()) -> List[Item]:
    """glb 파일 → Item 목록(노드 이름 = 유닛 인스턴스 키, "@" 앞 = 유닛 id).
    색 번호는 unit_order(명세 유닛 순서)를 주면 그 순서, 없으면 형상 이름이 처음 나온 순서."""
    import trimesh
    scene = trimesh.load(str(path), force="scene")
    hl = set(highlight)
    order: Dict[str, int] = {u: i for i, u in enumerate(unit_order)}
    out = []
    for node in scene.graph.nodes_geometry:
        tf, gname = scene.graph[node]
        g = scene.geometry[gname]
        if not hasattr(g, "faces") or len(g.faces) == 0:
            continue
        v = trimesh.transform_points(np.asarray(g.vertices, float), tf)
        uid = str(node).split("@", 1)[0]          # 반복 인스턴스 노드 = "U08@1" (형상 이름은 trimesh가 바꿀 수 있다)
        idx = order.setdefault(uid, len(order))
        out.append(Item(v, np.asarray(g.faces, int), unit_color(idx), node in hl or uid in hl, node))
    return out


def render_glb_png(path, out, highlight: Iterable[str] = (), width: int = 1200, height: int = 900,
                   view: str = "iso", unit_order: Sequence[str] = ()) -> "Path":
    """내보낸 glb를 그대로 읽어 그린다(캡처·보고서의 '실제 glb 그림')."""
    from pathlib import Path
    img = Renderer(glb_items(path, highlight, unit_order), width, height, Camera.named(view)).render()
    save_png(img, out)
    return Path(out)
