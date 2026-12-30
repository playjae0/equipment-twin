"""사진에서 비율과 개수를 잰다. 모델은 모서리와 점의 자리(픽셀)만 찍고, 크기는 프로그램이 원근을 풀어 구한다.

모든 사진에 같은 기준 상자(설비에서 가장 큰 직육면체 몸체)를 놓고, 상자의 비율과 사진마다의 카메라를 함께 맞춘다.
여러 사진에 보이거나 상자의 면에 놓인 점은 3D 자리도 구한다. 잘 맞지 않거나 자료가 모자라면 쓰지 않는다.
"""
from __future__ import annotations

import io
import itertools
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

GOOD = 1.0          # 찍은 자리와 계산한 자리의 차이가 그림 긴 변의 이 %보다 작아야 쓴다(가운데 값)
SURE = 6.0          # 비율과 자리의 불확실함이 기준 상자 가장 긴 변의 이 %보다 크면 쓰지 않는다
MOST = 40           # 점의 수
FACES = {"x0": (0, 0), "x1": (0, 1), "y0": (1, 0), "y1": (1, 1), "z0": (2, 0), "z1": (2, 1)}


def sizes(images: List[bytes]) -> List[Tuple[int, int]]:
    from PIL import Image
    return [Image.open(io.BytesIO(b)).size for b in images]


def _px(v, size) -> Optional[Tuple[float, float]]:
    ok = isinstance(v, (list, tuple)) and len(v) == 2 and all(type(n) in (int, float) and math.isfinite(n) for n in v)
    return (float(v[0]), float(v[1])) if ok and all(-.3 * s <= n <= 1.3 * s for n, s in zip(v, size)) else None


def clean(got, size: List[Tuple[int, int]]) -> Tuple[Dict[int, dict], List[dict], List[dict]]:
    """모델의 답에서 쓸 수 있는 것만: 그림마다의 꼭짓점, 이름 붙은 점, 줄지어 놓인 부품."""
    box: Dict[int, dict] = {}
    pts, rows = [], []
    if not isinstance(got, dict):
        return box, pts, rows
    listed = lambda k: [m for m in got.get(k) or [] if isinstance(m, dict)] if isinstance(got.get(k), list) else []     # noqa: E731
    img = lambda m: m["img"] - 1 if type(m.get("img")) is int and 1 <= m["img"] <= len(size) else None     # noqa: E731
    for m in listed("box"):
        i = img(m)
        if i is not None and isinstance(m.get("pts"), dict):
            box[i] = {n: p for n, v in m["pts"].items() if n in _CORNERS and (p := _px(v, size[i]))}
    for m in listed("points")[:MOST]:
        at = {}
        for q in [q for q in m.get("at") or [] if isinstance(q, dict)] if isinstance(m.get("at"), list) else []:
            i = img(q)
            if i is not None and (p := _px(q.get("px"), size[i])):
                at[i] = p
        on = [f for f in m.get("on") or [] if isinstance(f, str) and f in FACES] if isinstance(m.get("on"), list) else []
        if at and m.get("name"):
            pts.append({"name": str(m["name"])[:60], "at": at, "on": on})
    for m in listed("rows"):
        i = img(m)
        line = [_px(v, size[i]) for v in m["px"]] if i is not None and isinstance(m.get("px"), list) else []
        if m.get("name") and len(line) >= 2 and all(line):
            rows.append({"name": str(m["name"])[:60], "img": i, "n": len(line), "px": line})
    return box, pts, rows


_CORNERS = {"".join(c): np.array([int(v) for v in c], float) for c in itertools.product("01", repeat=3)}


def _starts():
    from scipy.spatial.transform import Rotation
    for az in np.arange(0, 2 * math.pi, math.pi / 4):
        for el in (.2, .7):
            back = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
            x = np.cross(-back, [0, 0, 1])
            x /= np.linalg.norm(x)
            yield Rotation.from_matrix(np.array([x, np.cross(-back, x), -back])).as_rotvec()


def _see(X, cams, f):
    """3D 점마다 제 카메라로 본 그림의 자리. 그림 가운데가 0, 긴 변이 1."""
    from scipy.spatial.transform import Rotation
    q = np.einsum("nij,nj->ni", Rotation.from_rotvec(cams[:, :3]).as_matrix(), X) + np.c_[cams[:, 3:5], np.exp(cams[:, 5])]
    return f * q[:, :2] / np.maximum(q[:, 2:], .05)


SHAPES = ((.6, .3), (.6, .7), (1, .8), (.12, .45), (.3, .12))     # 기준 상자의 시작 비율 Y/X, Z/X
FOCAL = 1.4                                                      # 흔한 사진의 초점 거리(긴 변이 1). 약하게만 붙든다


def _fit(seen: Dict[int, tuple], use: List[dict], start) -> Tuple[object, "np.ndarray", "np.ndarray"]:
    """비율, 초점 거리, 카메라, 점의 자리를 함께 맞춘다. (결과, 찍은 자리마다의 차이 %, 점의 번호)"""
    from scipy.optimize import least_squares
    order = list(seen)
    n = 3 + 6 * len(order)
    U = np.concatenate([seen[i][0] for i in order])
    marks = [(m, order.index(i), px) for m, a in enumerate(use) for i, px in a["px"].items() if i in seen]
    who = np.array([m for m, _, _ in marks], int)
    cam = np.concatenate([np.full(len(seen[i][0]), k) for k, i in enumerate(order)] + [np.array([k for _, k, _ in marks], int)]).astype(int)
    want = np.concatenate([seen[i][1] for i in order] + [np.array([p for _, _, p in marks]).reshape(-1, 2)])
    hold = [(m, *FACES[f]) for m, a in enumerate(use) for f in a["on"]]
    hm, hx, hw = (np.array([h[j] for h in hold], int) for j in range(3))

    def miss(v):
        d, P = np.array([1, math.exp(v[0]), math.exp(v[1])]), v[n:].reshape(-1, 3)
        return _see((np.concatenate([U, P[who]]) - .5) * d, v[3:n].reshape(-1, 6)[cam], math.exp(v[2])) - want

    def flat(v):
        return np.concatenate([miss(v).ravel(), .5 * (v[n:].reshape(-1, 3)[hm, hx] - hw), [.01 * (v[2] - math.log(FOCAL))]])
    s = least_squares(flat, np.r_[start, np.full(3 * len(use), .5)], loss="soft_l1", f_scale=.004, max_nfev=200)
    return s, np.linalg.norm(miss(s.x), axis=1) * 100, np.concatenate([np.full(len(U), -1), who]).astype(int)


def _box(seen: Dict[int, tuple]):
    """꼭짓점만으로 비율과 카메라를 찾는다. 엉뚱한 답에 빠지지 않게 여러 모양에서 시작한다."""
    from scipy.optimize import least_squares
    best = None
    for shape in SHAPES:
        d, cams = np.array([1, *shape]), []
        for U, p in seen.values():
            see = lambda c, U=U, p=p: (_see((U - .5) * d, np.tile(c, (len(U), 1)), FOCAL) - p).ravel()     # noqa: E731
            cams.append(min((least_squares(see, np.r_[r, 0, 0, math.log(3)], max_nfev=15) for r in _starts()), key=lambda s: s.cost).x)
        s, off, _ = _fit(seen, [], np.concatenate([np.log(shape), [math.log(FOCAL)], *cams]))
        if best is None or s.cost < best[0].cost:
            best = s, off
    return best


def solve(box: Dict[int, dict], pts: List[dict], size: List[Tuple[int, int]]) -> Optional[dict]:
    """기준 상자의 X를 1000으로 둔 비율과 점의 자리. 잘 맞지 않으면 None."""
    norm = lambda i, p: (np.asarray(p, float) - np.array(size[i]) / 2) / max(size[i])     # noqa: E731
    seen = {i: (np.array([_CORNERS[n] for n in m]), norm(i, list(m.values()))) for i, m in box.items() if len(m) >= 4}
    if not seen:
        return None
    s, off = _box(seen)
    if np.median(off) > GOOD / 2 and len(seen) > 2:         # 한 장의 이름이나 자리가 틀렸을 수 있다. 빼 보고 뚜렷이 나으면 뺀다
        less = {i: _box({k: v for k, v in seen.items() if k != i}) for i in seen}
        i = min(less, key=lambda k: np.median(less[k][1]))
        if np.median(less[i][1]) < np.median(off) / 3:
            s, off = less[i]
            seen.pop(i)
    if np.median(off) > GOOD:
        return None
    use = [a | {"px": {i: norm(i, px) for i, px in a["at"].items() if i in seen}} for a in pts]
    use = [a for a in use if a["px"] and len(a["px"]) * 2 + len(a["on"]) >= 3]
    s, off, who = _fit(seen, use, s.x)
    for _ in range(3):                                      # 맞지 않는 점은 빼고 다시 맞춘다
        bad = {int(m) for m in who[(who >= 0) & (off > 2 * GOOD)]}
        if not bad:
            break
        use = [a for m, a in enumerate(use) if m not in bad]
        s, off, who = _fit(seen, use, s.x[:3 + 6 * len(seen)])
    mid = float(np.median(off))
    if mid > GOOD:
        return None
    # 얼마나 믿을 수 있는지: 찍은 자리가 0.3% 흔들릴 때의 불확실함
    cov = np.linalg.pinv(s.jac.T @ s.jac + 1e-12 * np.eye(len(s.x))) * max(.003, mid / 100) ** 2
    sd = np.sqrt(np.maximum(np.diag(cov), 0))
    d, k = np.array([1, math.exp(s.x[0]), math.exp(s.x[1])]), 3 + 6 * len(seen)
    if max(d[1] * sd[0], d[2] * sd[1]) / d.max() * 100 > SURE:
        return None
    P, wide = s.x[k:].reshape(-1, 3) * d, sd[k:].reshape(-1, 3) * d
    return {"size": [round(float(v) * 1000) for v in d], "sure": [round(float(d[1] * sd[0] * 1000)), round(float(d[2] * sd[1] * 1000))],
            "miss": round(mid, 2), "focal": round(math.exp(s.x[2]), 2), "views": len(seen),
            "points": [{"name": a["name"], "at": [round(float(v) * 1000) for v in P[m]]}
                       for m, a in enumerate(use) if wide[m].max() / d.max() * 100 < SURE]}


def scale(got) -> Optional[dict]:
    """기준 몸체 X의 실제 길이. {"mm", "from": 자료·추정, "why"}"""
    v = got.get("x_mm") if isinstance(got, dict) else None
    if type(v) not in (int, float) or not 10 <= v <= 1e6:
        return None
    return {"mm": float(v), "from": "자료" if got.get("x_from") == "자료" else "추정", "why": str(got.get("x_why") or "")[:300]}


def text(what: str, got: Optional[dict], rows: List[dict], real: Optional[dict] = None) -> str:
    """부품 목록과 코드의 지시문에 넣는 글. 잰 것이 없으면 빈 글. real이 있으면 비율을 mm로 바꿔 쓴다."""
    out = []
    if got and real:
        k = real["mm"] / 1000
        mm = lambda v: [round(n * k) for n in v]     # noqa: E731
        got = got | {"size": mm(got["size"]), "sure": mm(got["sure"]), "points": [p | {"at": mm(p["at"])} for p in got["points"]]}
        out.append(f"아래 숫자는 모두 mm다. 잣대: 기준 몸체의 X를 {round(real['mm'])} mm로 보았다({real['from']}). {real['why']}")
    elif got:
        out.append("아래 숫자는 비율이고 mm가 아니다. 기준 몸체 X의 실제 길이를 정한 뒤 모든 숫자에 (실제 길이 ÷ 1000)을 곱해 쓴다.")
    if got:
        x, y, z = got["size"]
        out.append(f"기준 몸체: {what}. 크기 X:Y:Z = {x}:{y}:{z} (원근을 풀어 계산함, 오차는 Y ±{got['sure'][0]}, Z ±{got['sure'][1]})")
        corner = lambda p: all(min(abs(v), abs(v - s)) <= .012 * max(got["size"]) for v, s in zip(p["at"], got["size"]))     # noqa: E731
        more = [p for p in got["points"] if not corner(p)]       # 기준 몸체의 꼭짓점은 위 비율과 같은 말이라 뺀다
        if more:
            out.append("점의 자리 [X, Y, Z]. 기준 몸체의 왼쪽 앞 아래 모서리가 0이다: "
                       + "; ".join(f"{p['name']} {p['at']}" for p in more))
    if rows:
        out.append("하나씩 찍어 센 수: " + "; ".join(f"{r['name']} {r['n']}개({r['img'] + 1}번 그림)" for r in rows))
    return "\n[그림에서 잰 것] 눈어림보다 먼저 쓴다.\n" + "\n".join(f"- {t}" for t in out) if out else ""


def _mm(v) -> bool:
    return type(v) in (int, float) and 10 <= v <= 1e6


def rescale(plan, mm: Optional[float]) -> Optional[dict]:
    """전체 가로 길이를 mm로 맞춘 목록. 모델은 부르지 않는다. mm가 없으면 추천값(모델의 추정)으로 되돌린다.
    크기를 재지 않은 목록이거나 mm가 이상하면 None."""
    size = plan.get("size") if isinstance(plan, dict) else None
    if not plan or not plan.get("measured_by") or not isinstance(size, list) or len(size) != 3 or not _mm(size[0]) or (mm and not _mm(mm)):
        return None
    by = plan["measured_by"]
    guess = plan.get("guess") or {"mm": size[0], "scale": plan.get("scale"), "size": size, "real": by.get("real"),
                                  "parts": {p["id"]: p.get("size") for p in plan["parts"]}}
    want = float(mm or guess["mm"])
    k = want / guess["mm"]                              # 늘 처음 추정에서 계산해 반올림이 쌓이지 않게 한다
    grow = lambda s: [round(v * k, 1) if type(v) in (int, float) else v for v in s] if isinstance(s, list) else s     # noqa: E731
    out = plan | {"size": [round(want, 1), *grow(guess["size"])[1:]], "guess": guess,
                  "scale": f"사용자가 전체 가로(X)를 {want:g} mm로 정했다. 모든 크기를 여기에 맞췄다." if mm else guess["scale"],
                  "parts": [p | {"size": grow(guess["parts"][p["id"]])} if guess["parts"].get(p["id"]) else p for p in plan["parts"]]}
    first = guess["real"]                               # 모델이 처음 추정한 잣대
    if first:
        real = {"mm": first["mm"] * k, "from": "사용자가 정한 전체 가로에 맞춤", "why": ""} if mm else first
        out["measured_by"] = by | {"real": real}
        out["measured"] = text(by.get("what") or "", by.get("found"), by.get("rows") or [], real).strip()
    return out


def run(ask, src) -> Tuple[str, dict]:
    """모델에 한 번 물어 (지시문에 넣을 글, 기록)을 돌려준다. ask(system, user, images) → 답."""
    from ..llm.answers import extract_json
    from . import prompt
    size = sizes(src.images)
    got, err = extract_json(ask(*prompt.measure_prompt(src.text, size), src.images))
    box, pts, rows = clean(got, size)
    try:
        found = solve(box, pts, size)
    except (ValueError, np.linalg.LinAlgError):     # 풀리지 않는 자리. 재지 않은 것으로 둔다
        found = None
    what = str(got.get("what") or "이름 없음")[:200] if isinstance(got, dict) else ""
    real = scale(got)
    return text(what, found, rows, real), {"what": what, "real": real, "found": found, "rows": rows, "box": {i + 1: m for i, m in box.items()}, "error": err}
