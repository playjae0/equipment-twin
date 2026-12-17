"""규칙 resolver가 함께 쓰는 2D 도면 기하 도구 (rules-1.0).

- 엔티티 역할: 레이어 역할(S05) → 엔티티별 역할
- 뷰 묶음: 외형선·중심선 엔티티를 경계 상자 간격으로 묶는다 (S02 입력)
- 뷰 안 형상 추출: 닫힌 사각 폴리라인, 원, 선분 4~8개로 된 사각형(변이 나뉜 경우 포함)
- 형상 대응: 3각법 뷰 사이에서 같은 유닛의 형상을 짝짓는다 (S03, S07)

좌표는 도면 좌표(mm, 축척 미적용). 같은 모양의 형상이 여러 개면 엔티티 그리기 순서(handle 순)로 짝짓는다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ...ir.drawing_ir import DrawingIR, Entity

BBox = Tuple[float, float, float, float]
TOL = 0.01          # 좌표 일치 허용(mm). mock은 소수 6자리 정규화
PAIR_TOL = 0.5      # 뷰 사이 구간 일치 허용(mm)
VIEW_GAP = 200.0    # 뷰 묶음 간격 기준(mm). 이보다 가까운 엔티티는 같은 뷰
GEOM_ROLES = ("visible", "hidden")
CENTER_ROLES = ("center",)

# 3각법: 뷰 → (가로 축, 세로 축, 시선 축). 축 이름은 설비 좌표계.
VIEW_AXES = {"front": ("X", "Z", "Y"), "top": ("X", "Y", "Z"), "side_right": ("Y", "Z", "X")}


def order_key(eid: str) -> Tuple[int, ...]:
    """엔티티 id(handle 또는 'INSERT/handle')를 그리기 순서 비교용 정수 튜플로."""
    out = []
    for p in eid.split("/"):
        try:
            out.append(int(p, 16))
        except ValueError:
            out.append(10 ** 12 + (hash(p) & 0xFFFF))
    return tuple(out)


def entity_roles(ir: DrawingIR, layer_roles: Dict[str, str]) -> Dict[str, str]:
    """엔티티 id → 역할. 레이어 역할이 없으면 선종류로 보충(CENTER 계열 → center)."""
    out = {}
    for e in ir.entities:
        r = layer_roles.get(e.layer)
        if r is None:
            lt = (e.linetype or "").upper()
            r = "center" if lt.startswith("CENTER") or "DASHDOT" in lt else "visible"
        out[e.id] = r
    return out


def union_bbox(bbs: Iterable[BBox]) -> Optional[BBox]:
    bbs = [b for b in bbs if b is not None]
    if not bbs:
        return None
    return (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))


def bbox_iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    if ua <= 0:
        # 폭 0 상자(선): 같은 상자면 1
        return 1.0 if all(abs(x - y) <= TOL for x, y in zip(a, b)) else 0.0
    return inter / ua


def inside(b: Sequence[float], outer: Sequence[float], tol: float = 1.0) -> bool:
    return b[0] >= outer[0] - tol and b[1] >= outer[1] - tol and b[2] <= outer[2] + tol and b[3] <= outer[3] + tol


# 뷰 묶음 ------------------------------------------------------------------------
@dataclass
class Cluster:
    ids: List[str]
    bbox: BBox          # 외형선 엔티티만의 경계(중심선 돌출 제외)
    full_bbox: BBox     # 중심선 포함


def cluster_entities(ir: DrawingIR, roles: Dict[str, str], gap: float = VIEW_GAP,
                     exclude: Sequence[BBox] = ()) -> List[Cluster]:
    """외형선·중심선 엔티티를 경계 상자 간격 < gap 기준으로 묶는다(단일 연결). 표 영역(exclude)은 뺀다."""
    ents = [e for e in ir.entities if e.bbox and roles.get(e.id) in GEOM_ROLES + CENTER_ROLES
            and not any(inside(e.bbox, x) for x in exclude)]
    n = len(ents)
    if n == 0:
        return []
    import numpy as np
    b = np.array([e.bbox for e in ents], dtype=float)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    gx = np.maximum(0.0, np.maximum(b[:, None, 0], b[None, :, 0]) - np.minimum(b[:, None, 2], b[None, :, 2]))
    gy = np.maximum(0.0, np.maximum(b[:, None, 1], b[None, :, 1]) - np.minimum(b[:, None, 3], b[None, :, 3]))
    close = (gx < gap) & (gy < gap)
    ii, jj = np.nonzero(np.triu(close, 1))
    for i, j in zip(ii.tolist(), jj.tolist()):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj
    groups: Dict[int, List[Entity]] = {}
    for i, e in enumerate(ents):
        groups.setdefault(find(i), []).append(e)
    out = []
    for g in groups.values():
        vis = [e.bbox for e in g if roles.get(e.id) in GEOM_ROLES]
        full = union_bbox(e.bbox for e in g)
        out.append(Cluster(ids=sorted((e.id for e in g), key=order_key), bbox=union_bbox(vis) or full,
                           full_bbox=full))
    out.sort(key=lambda c: (c.bbox[1], c.bbox[0]))
    return out


def classify_layout(clusters: List[BBox], tol: float = 2.0) -> List[str]:
    """뷰 경계 상자 목록 → 뷰 종류(3각법). 정면도 기준 위 = 평면도, 오른쪽 = 우측면도."""
    n = len(clusters)
    kinds = ["unknown"] * n

    def same(a, b):
        return abs(a - b) <= tol + 0.002 * max(abs(a), abs(b), 1.0)

    best = None
    for f in range(n):
        F = clusters[f]
        top = [t for t in range(n) if t != f and clusters[t][1] > F[3] - tol
               and same(clusters[t][0], F[0]) and same(clusters[t][2], F[2])]
        side = [s for s in range(n) if s != f and clusters[s][0] > F[2] - tol
                and same(clusters[s][1], F[1]) and same(clusters[s][3], F[3])]
        score = (1 if top else 0) + (1 if side else 0)
        if score and (best is None or score > best[0]):
            best = (score, f, top[:1], side[:1])
    if best is None:
        if n == 1:
            kinds[0] = "front"
        return kinds
    _, f, top, side = best
    kinds[f] = "front"
    for t in top:
        kinds[t] = "top"
    for s in side:
        kinds[s] = "side_right"
    return kinds


# 뷰 안 형상 --------------------------------------------------------------------
@dataclass
class Shape2D:
    gid: str
    view: str
    kind: str                     # rect | circle | profile(R15: 블록 하나의 단차·구멍 윤곽)
    bbox: BBox
    entities: List[str]
    order: Tuple[int, ...]
    center_lines: List[str] = field(default_factory=list)

    @property
    def all_entities(self) -> List[str]:
        return list(self.entities) + list(self.center_lines)

    @property
    def size(self) -> Tuple[float, float]:
        return (self.bbox[2] - self.bbox[0], self.bbox[3] - self.bbox[1])


def _k(x: float) -> float:
    return round(x / TOL) * TOL


def _seg_of(e: Entity):
    s, t = e.geom["start"], e.geom["end"]
    x0, y0, x1, y1 = _k(s[0]), _k(s[1]), _k(t[0]), _k(t[1])
    if abs(y0 - y1) <= TOL and abs(x0 - x1) > TOL:
        return ("h", y0, min(x0, x1), max(x0, x1))
    if abs(x0 - x1) <= TOL and abs(y0 - y1) > TOL:
        return ("v", x0, min(y0, y1), max(y0, y1))
    return None


def _rect_poly(e: Entity) -> Optional[BBox]:
    pts = e.geom.get("points") or []
    if not e.geom.get("closed") or len(pts) != 4:
        return None
    xs = sorted({_k(p[0]) for p in pts})
    ys = sorted({_k(p[1]) for p in pts})
    if len(xs) != 2 or len(ys) != 2:
        return None
    return (xs[0], ys[0], xs[1], ys[1])


def _find_rects(segs: Dict[str, tuple]) -> Tuple[List[Tuple[BBox, List[str]]], List[str]]:
    """축 정렬 선분 → 사각형(경계, 엔티티 id). 한 변이 여러 선분으로 나뉜 경우를 잇되,
    잇는 점에 수직 방향 선분 끝점이 있으면 다른 형상의 모서리로 보고 잇지 않는다."""
    H: Dict[float, List[Tuple[float, float, str]]] = {}
    V: Dict[float, List[Tuple[float, float, str]]] = {}
    for eid, (d, c, a, b) in segs.items():
        (H if d == "h" else V).setdefault(c, []).append((a, b, eid))
    v_ends, h_ends = set(), set()
    for x, lst in V.items():
        for a, b, _ in lst:
            v_ends.add((x, a)); v_ends.add((x, b))
    for y, lst in H.items():
        for a, b, _ in lst:
            h_ends.add((a, y)); h_ends.add((b, y))

    def paths(lines, c, start, blocked, is_h, max_n=4):
        """좌표 c 위에서 start부터 이어지는 경로들: {끝 좌표: [ids 목록, ...]}"""
        out: Dict[float, List[List[str]]] = {}
        lst = lines.get(c, [])

        def dfs(pos, ids, n):
            for a, b, eid in lst:
                if abs(a - pos) <= TOL and eid not in ids:
                    nid = ids + [eid]
                    out.setdefault(b, []).append(nid)
                    joint = (b, c) if is_h else (c, b)
                    if n + 1 < max_n and joint not in blocked:
                        dfs(b, nid, n + 1)
        dfs(start, [], 0)
        return out

    cands: Dict[BBox, List[List[List[str]]]] = {}
    for y0, lst in H.items():
        for x0 in sorted({a for a, _, _ in lst}):
            hp = paths(H, y0, x0, v_ends, True)
            if not hp:
                continue
            vp = paths(V, x0, y0, h_ends, False)
            for x1, hopts in hp.items():
                for y1, vopts in vp.items():
                    rp = paths(V, x1, y0, h_ends, False).get(y1)
                    if not rp:
                        continue
                    tp = paths(H, y1, x0, v_ends, True).get(x1)
                    if not tp:
                        continue
                    key = (x0, y0, x1, y1)
                    if key not in cands:
                        cands[key] = [hopts, tp, vopts, rp]
    used: set = set()
    rects: List[Tuple[BBox, List[str]]] = []
    pending = dict(cands)
    while pending:
        scored = []
        for key, sides in pending.items():
            r = _best_combos(sides, used)
            if r is None:
                continue
            best, second = r
            regret = (second[0] - best[0]) if second else 10 ** 9
            scored.append((-regret, (key[2] - key[0]) * (key[3] - key[1]), key, best[1]))
        if not scored:
            break
        scored.sort()
        _, _, key, ids = scored[0]
        used.update(ids)
        rects.append((key, sorted(ids, key=order_key)))
    left = [eid for eid in segs if eid not in used]
    return rects, left


def _best_combos(sides, used, lookahead=True):
    """변 4개의 경로 선택지 중 그리기 순서가 가장 모인 조합과 그다음 조합. (spread, ids) 쌍 또는 None.
    기준 변(아래) 경로마다 나머지 변은 순서가 가장 가까운 경로(그리고 두 번째로 가까운 경로)를 고른다."""
    avail = [[p for p in side if not used.intersection(p)] for side in sides]
    if not all(avail):
        return None

    def mid(p):
        return sum(_ord_num(order_key(i)) for i in p) / len(p)

    combos = []
    for p0 in avail[0]:
        a = mid(p0)
        picks = [sorted(side, key=lambda p: (abs(mid(p) - a), mid(p))) for side in avail[1:]]
        import itertools
        variants = [list(v) for v in itertools.product(*[pk[:2] for pk in picks])]
        for v in variants:
            ids = p0 + [i for p in v for i in p]
            if len(set(ids)) != len(ids):
                continue
            o = [_ord_num(order_key(i)) for i in ids]
            combos.append((max(o) - min(o), min(o), ids))
    if not combos:
        return None
    combos.sort(key=lambda c: (c[0], c[1]))
    if lookahead:
        # 같은 spread 조합이 여럿이면 남은 선분으로 같은 사각형을 하나 더 만들 때 spread가 작은 쪽
        ties = [c for c in combos if c[0] == combos[0][0]]
        if len(ties) > 1:
            def total(c):
                r = _best_combos(sides, used | set(c[2]), lookahead=False)
                return c[0] + (r[0][0] if r else 0)
            first = min(ties, key=lambda c: (total(c), c[1]))
            combos.remove(first)
            combos.insert(0, first)
    best = (combos[0][0], combos[0][2])
    second = next(((c[0], c[2]) for c in combos[1:] if set(c[2]) != set(combos[0][2])), None)
    return best, second


def _ord_num(o: Tuple[int, ...]) -> int:
    """그리기 순서 수: 모델 공간 handle, 블록 안 엔티티면 블록 삽입 handle."""
    return o[0]


def extract_shapes(ir: DrawingIR, roles: Dict[str, str], view: str, view_bbox: BBox,
                   margin: float = 1.0) -> Tuple[List[Shape2D], List[str]]:
    """뷰 경계 안 외형선에서 형상(사각형·원)을 뽑고 중심선을 붙인다. (형상 목록, 남은 엔티티 id)"""
    region = (view_bbox[0] - margin, view_bbox[1] - margin, view_bbox[2] + margin, view_bbox[3] + margin)
    geo = [e for e in ir.entities if e.bbox and roles.get(e.id) in GEOM_ROLES and inside(e.bbox, region)]
    cen_region = (region[0] - 50, region[1] - 50, region[2] + 50, region[3] + 50)
    cen = [e for e in ir.entities if e.bbox and roles.get(e.id) in CENTER_ROLES and inside(e.bbox, cen_region)]
    shapes: List[Tuple[str, BBox, List[str]]] = []
    segs: Dict[str, tuple] = {}
    leftover: List[str] = []
    for e in geo:
        if e.kind == "CIRCLE":
            c, r = e.geom["center"], e.geom["radius"]
            shapes.append(("circle", (_k(c[0] - r), _k(c[1] - r), _k(c[0] + r), _k(c[1] + r)), [e.id]))
        elif e.kind in ("LWPOLYLINE", "POLYLINE") and _rect_poly(e):
            shapes.append(("rect", _rect_poly(e), [e.id]))
        elif e.kind == "LINE" and _seg_of(e):
            segs[e.id] = _seg_of(e)
        else:
            leftover.append(e.id)
    rects, left = _find_rects(segs)
    shapes += [("rect", b, ids) for b, ids in rects]
    leftover += left
    shapes, leftover = _block_profiles(geo, roles, shapes, leftover)
    shapes.sort(key=lambda s: order_key(s[2][0]))
    out = [Shape2D(gid=f"{view}:{i:03d}", view=view, kind=k, bbox=b, entities=ids,
                   order=min(order_key(i) for i in ids)) for i, (k, b, ids) in enumerate(shapes)]
    _attach_center_lines(out, cen, leftover)
    return out, leftover


def _block_profiles(geo: List[Entity], roles: Dict[str, str], shapes, leftover):
    """블록 삽입 하나의 외형선이 사각형·원 하나로 끝나지 않으면(단차·구멍·L자 등) 그 삽입 전체를 형상 하나
    (kind = profile, 경계 = 보이는 선 경계)로 묶는다(R15). 블록이 사각형·원 하나뿐이면 이전과 같다."""
    blocks: Dict[str, List[Entity]] = {}
    for e in geo:
        if "/" in e.id:
            blocks.setdefault(e.id.rsplit("/", 1)[0], []).append(e)
    for key, ents in blocks.items():
        ids = {e.id for e in ents}
        inside_sh = [s for s in shapes if set(s[2]) <= ids]
        covered = {i for s in inside_sh for i in s[2]}
        if len(inside_sh) == 1 and covered == ids:
            continue
        vis = [e for e in ents if roles.get(e.id) == "visible"]
        closed = any(e.kind in ("LWPOLYLINE", "POLYLINE") and (e.geom or {}).get("closed") for e in vis)
        if not vis or (not inside_sh and len(vis) < 2 and not closed):
            continue
        bb = union_bbox(e.bbox for e in vis)
        shapes = [s for s in shapes if not set(s[2]) <= ids]
        leftover = [i for i in leftover if i not in ids]
        shapes.append(("profile", tuple(_k(x) for x in bb), sorted(ids, key=order_key)))
    return shapes, leftover


def _attach_center_lines(shapes: List[Shape2D], cen: List[Entity], leftover: List[str]) -> None:
    for e in sorted(cen, key=lambda e: order_key(e.id)):
        if e.kind != "LINE":
            leftover.append(e.id)
            continue
        s, t = e.geom["start"], e.geom["end"]
        mx, my = (s[0] + t[0]) / 2, (s[1] + t[1]) / 2
        horiz = abs(s[1] - t[1]) <= TOL
        a0, a1 = (min(s[0], t[0]), max(s[0], t[0])) if horiz else (min(s[1], t[1]), max(s[1], t[1]))
        cands = []
        for sh in shapes:
            cx, cy = (sh.bbox[0] + sh.bbox[2]) / 2, (sh.bbox[1] + sh.bbox[3]) / 2
            if abs(mx - cx) > 0.5 or abs(my - cy) > 0.5:
                continue
            lo, hi = (sh.bbox[0], sh.bbox[2]) if horiz else (sh.bbox[1], sh.bbox[3])
            e0, e1 = lo - a0, a1 - hi       # 형상 밖으로 나온 길이(양쪽 같아야 함)
            if abs(e0 - e1) <= 0.5 and -TOL <= e0 <= 50.0:
                cands.append((0 if sh.kind == "circle" else 1, len(sh.center_lines), e0, sh))
        if not cands:
            leftover.append(e.id)
            continue
        # 원의 중심선 우선, 같은 자리에 같은 형상이 여럿이면 중심선이 적게 붙은 것, 그다음 그리기 순서가 가까운 것
        o = _ord_num(order_key(e.id))
        def follows(sh):
            # 중심선은 보통 형상 바로 뒤에 그려진다: 형상의 마지막 엔티티 다음이면서 가장 가까운 것
            last = max(_ord_num(order_key(i)) for i in sh.entities)
            return (0, o - last) if last <= o else (1, last - o)
        best = min(cands, key=lambda c: (c[0], c[1], c[2], follows(c[3])))[3]
        best.center_lines.append(e.id)


# 뷰 사이 대응 ------------------------------------------------------------------
def _iv(sh: Shape2D, axis: str, origin: Dict[str, Tuple[float, float]]) -> Optional[Tuple[float, float]]:
    """형상의 설비 축 구간(도면 단위, 뷰 원점 기준)."""
    u, v, _ = VIEW_AXES[sh.view]
    ou, ov = origin.get(sh.view, (0.0, 0.0))
    if axis == u:
        return (sh.bbox[0] - ou, sh.bbox[2] - ou)
    if axis == v:
        return (sh.bbox[1] - ov, sh.bbox[3] - ov)
    return None


def view_origins(shapes: Dict[str, List[Shape2D]]) -> Dict[str, Tuple[float, float]]:
    """뷰마다 형상 최소 좌표를 원점으로 둔다(뷰 사이 상대 위치만 맞으면 대응에는 충분)."""
    out = {}
    for v, lst in shapes.items():
        if lst:
            out[v] = (min(s.bbox[0] for s in lst), min(s.bbox[1] for s in lst))
    return out


def _same_iv(a, b, tol=PAIR_TOL) -> bool:
    return a is not None and b is not None and abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def match_views(shapes: Dict[str, List[Shape2D]], origin: Optional[Dict[str, Tuple[float, float]]] = None,
                tol: float = PAIR_TOL) -> List[Dict[str, Shape2D]]:
    """뷰별 형상 → 유닛 후보(뷰 → 형상). 정면도 기준으로 평면도(X 구간)·우측면도(Z 구간)를 짝짓고,
    평면도·우측면도가 둘 다 있으면 Y 구간도 맞춘다. 후보가 여럿이면 그리기 순서가 이른 것부터."""
    origin = origin or view_origins(shapes)
    views = [v for v in ("front", "top", "side_right") if v in shapes]
    if "front" not in shapes:
        return [{s.view: s} for v in views for s in shapes[v]]
    used = {v: set() for v in views}
    units: List[Dict[str, Shape2D]] = []
    for f in sorted(shapes["front"], key=lambda s: s.order):
        fx, fz = _iv(f, "X", origin), _iv(f, "Z", origin)
        tops = [t for t in shapes.get("top", []) if t.gid not in used["top"] and _same_iv(_iv(t, "X", origin), fx, tol)]
        sides = [s for s in shapes.get("side_right", []) if s.gid not in used["side_right"]
                 and _same_iv(_iv(s, "Z", origin), fz, tol)]
        u = {"front": f}
        if tops and sides:
            pick = None
            for t in sorted(tops, key=lambda s: s.order):
                ty = _iv(t, "Y", origin)
                ss = [s for s in sorted(sides, key=lambda s: s.order) if _same_iv(_iv(s, "Y", origin), ty, tol)]
                if ss:
                    pick = (t, ss[0])
                    break
            if pick:
                u["top"], u["side_right"] = pick
        else:
            if tops:
                u["top"] = sorted(tops, key=lambda s: s.order)[0]
            if sides:
                u["side_right"] = sorted(sides, key=lambda s: s.order)[0]
        for v, s in u.items():
            used[v].add(s.gid)
        units.append(u)
    for v in views:
        for s in shapes[v]:
            if s.gid not in used[v]:
                units.append({v: s})
    return units


def world_box(u: Dict[str, Sequence[float]], origin: Dict[str, Tuple[float, float]],
              scales: Dict[str, float]) -> Tuple[List[float], List[float], Dict[str, int]]:
    """뷰별 형상 경계(view → bbox) → 설비 좌표 경계 (lo, hi, 축별 근거 뷰 수)."""
    lo, hi = [math.nan] * 3, [math.nan] * 3
    n = {"X": 0, "Y": 0, "Z": 0}
    idx = {"X": 0, "Y": 1, "Z": 2}
    for view, bb in u.items():
        if view not in VIEW_AXES or view not in origin:
            continue
        ua, va, _ = VIEW_AXES[view]
        k = scales.get(view, 1.0)
        ou, ov = origin[view]
        for ax, a0, a1 in ((ua, bb[0] - ou, bb[2] - ou), (va, bb[1] - ov, bb[3] - ov)):
            i = idx[ax]
            if n[ax] == 0:
                lo[i], hi[i] = a0 * k, a1 * k
            n[ax] += 1
    return lo, hi, n
