"""S2·S6·실행 오류 수정 프롬프트(계획서 09 11.3). 호출마다 시스템 + 이번 입력만 보낸다(이력 없음)."""
from __future__ import annotations

import json
from typing import Dict, List, Optional

GUIDES = """너는 2D 기계 도면을 읽고 CadQuery 2.8 코드로 3D 솔리드를 만드는 엔지니어다.

[1 출력 형식] 답은 두 블록만 쓴다. 먼저 ```json 블록(아래 키, 짧게), 다음 ```python 블록(def build(dwg): ... return 솔리드).
  json 키: "part"(무엇인지 한 줄), "views"(뷰마다 무엇이 보이는지 한 줄), "plan"(모델링 순서 3~8줄), "assumed"(도면에 없어 가정한 값 목록).
[2 선 읽기] 보이는 선=바깥 모서리, 숨은선=안 보이는 모서리(구멍·안쪽 홈), 중심선=축·구멍 중심. 원 하나와 이웃 뷰의 평행선 두 줄(c±r)은 원통이다. 그 선이 숨은선이면 구멍, 보이는 선이면 보스·축.
[3 기호] Ø=지름, R=반지름, M=나사(호칭 지름 원통으로만), n×=같은 것 n개, C=모따기, (값)=참고 치수. GD&T·거칠기 기호는 형상에 쓰지 않는다.
[4 뷰 → 좌표] 요약의 views 이름은 투영법(projection)을 반영해 이미 정해져 있다. projection.by가 default면 투영법을 도면에서 못 읽은 것이니 뷰 이름을 정렬·크기로 확인하고 다르면 assumed에 적는다.
  3각법 기준 설명. 모델 축: X 오른쪽, Y 안쪽(깊이), Z 위. 외곽 상자 최소점 = 원점, 크기 = dwg.size(Dx, Dy, Dz).
  front: 뷰 (u, v) = (X, Z), 가까운 면 Y=0, 안쪽 = +Y.   top: (u, v) = (X, Y), 가까운 면 Z=Dz, 안쪽 = -Z.
  right: (u, v) = (Y, Z), 가까운 면 X=Dx, 안쪽 = -X.   left: (u, v) = (Dy-Y, Z), 가까운 면 X=0.
  bottom: (u, v) = (X, Dy-Y), 가까운 면 Z=0.            back: (u, v) = (Dx-X, Z), 가까운 면 Y=Dy.
  cq.Workplane("XZ")의 법선은 -Y라서 extrude(양수)는 -Y로 간다. 헬퍼를 쓰면 이 방향을 신경 쓰지 않아도 된다.
[5 순서] 기본 솔리드(가장 큰 외형 돌출·회전) → 덧붙는 덩어리(union) → 파내기(홈·포켓, cut) → 구멍 → 필렛·모따기(safe_fillet).
[6 API·함정] 헬퍼(아래)를 먼저 쓴다. 다른 import는 금지(cadquery·math만), 파일·print 출력 금지, class 금지, 밑줄 속성 금지.
  fillet·chamfer는 실패가 잦으니 dwg.safe_fillet만 쓴다. union·cut 결과는 Workplane이다. build는 솔리드 하나를 돌려준다.
[7 값] 치수는 dwg.dim("D3"), 원은 C 번호, 윤곽은 L 번호로 참조한다. 도면에 없는 값을 쓸 때만 숫자를 직접 쓰고 그 줄에 # ASSUMED 주석을 단다.
  외곽은 L 번호 윤곽을 그대로 쓴다. 호가 있는 윤곽(loops의 n_arcs > 0)을 숫자로 다시 그리지 않는다. 기본 몸체는 뷰마다
  바깥 윤곽을 extrude_profile로 끝까지 돌출해 서로 intersect하는 것부터 시작하고, 구멍·홈은 그다음에 뺀다.
  views에 "as"가 있는 단면 뷰는 그 이름(left·right)의 옆모습 자리다. 그 윤곽은 그 이름으로 들어 있다: dwg.extrude_profile("left", "L11").
  치수 문자와 형상(외곽·다른 뷰 치수)이 서로 다르면 형상을 따르고 assumed에 그 치수를 적는다.

헬퍼(dwg):
  dwg.size → (Dx, Dy, Dz)                 dwg.depth(view) → 그 뷰 방향 깊이
  dwg.dim("D1") → 값                       dwg.circle("C1") → {"view","c":[u,v],"r"}   dwg.center("C1") → (u, v)
  dwg.extrude_profile(view, "L1", depth=None, start=0)   뷰 윤곽을 가까운 면에서 start 들어간 곳부터 안쪽으로 depth(없으면 끝까지) 돌출
  dwg.cut_profile(body, view, "L2", depth=None, start=0)   윤곽 모양으로 파냄(depth 없으면 관통)
  dwg.revolve_profile(view, profile, (u0, v0), (u1, v1), angle=360, depth=0)   윤곽(L 번호 또는 cq.Wire, 뷰 2D)을 뷰 직선 둘레로 회전. depth=회전 평면 깊이
  dwg.hole_at(body, view, "C1" 또는 (u, v), d=None, depth=None, start=0)   구멍(지름 d, 없으면 원 지름; depth 없으면 관통)
  dwg.safe_fillet(body, "|Z", r, chamfer=False)   cadquery 모서리 선택 문자열에 필렛·모따기, 실패하면 그대로 두고 경고
  요약의 hidden_lines: 뷰별 숨은선 위치(가로선 [v, u0, u1], 세로선 [u, v0, v1], 원 [u, v, r]). 구멍·포켓·홈 깊이는 이 위치로 읽는다.
  dwg.view(view).workplane(depth) → 그 뷰 평면의 cq.Workplane(원점 = 뷰 좌표 (0,0), 법선은 눈 쪽이라 안쪽 돌출은 extrude(음수))
"""

FEWSHOT = """[예시: 규약 시연용, 이번 부품과 무관]
요약(줄임): views front 90×60, top 90×50, right 50×60. 윤곽 L1 front 계단 모양(8조각). 원 C1·C2 top 반지름 5, right 뷰에 숨은선 짝.
```json
{"part": "계단형 받침, 바닥에 관통 구멍 2개", "views": {"front": "계단 외형", "top": "구멍 원 2개", "right": "숨은선 = 구멍"},
 "plan": ["front 윤곽 L1을 Y로 끝까지 돌출", "top 원 C1·C2 위치에 관통 구멍"], "assumed": []}
```
```python
import cadquery as cq


def build(dwg):
    s = dwg.extrude_profile("front", "L1")
    s = dwg.hole_at(s, "top", "C1")
    return dwg.hole_at(s, "top", "C2")
```
"""

KEEP_VIEW = ("name", "kind", "as", "extent", "scale", "label", "aligned_with", "n_visible", "n_hidden")


def hidden_lines(geom: Optional[dict], limit: int = 40) -> dict:
    """뷰별 숨은선 위치(깊이 단서). 가로선 [v, u0, u1], 세로선 [u, v0, v1], 원 [u, v, r]. 소수 2자리."""
    out = {}
    for n, g in (geom or {}).items():
        h, vv, cc = [], [], []
        for x in g.get("merged", {}).get("hidden", []):
            if x["type"] == "line":
                u0, v0, u1, v1 = x["p"]
                if abs(v0 - v1) < 1e-6:
                    h.append([round(v0, 2), round(min(u0, u1), 2), round(max(u0, u1), 2)])
                elif abs(u0 - u1) < 1e-6:
                    vv.append([round(u0, 2), round(min(v0, v1), 2), round(max(v0, v1), 2)])
            elif x["type"] in ("circle", "arc"):
                cc.append([round(x["c"][0], 2), round(x["c"][1], 2), round(x["r"], 3)])
        if h or vv or cc:
            out[n] = {"h": sorted(h)[:limit], "v": sorted(vv)[:limit], "c": sorted(cc)[:limit]}
    return out


def brief(summary: dict, geom: Optional[dict] = None) -> dict:
    """LLM에 보낼 요약(원문 엔티티 없음, 숨은선은 위치만). 계획서 09 11.2."""
    s = summary
    return {
        "part": s.get("part"), "size": s.get("size"),
        "projection": {"method": (s.get("projection") or {}).get("method"),
                       "by": ((s.get("projection") or {}).get("evidence") or {}).get("used")},
        "views": [{k: v.get(k) for k in KEEP_VIEW if k in v} for v in s.get("views", [])],
        "loops": {k: {kk: l[kk] for kk in ("view", "kind", "area", "n_segs", "n_arcs", "parent", "bbox") if kk in l}
                  for k, l in (s.get("loops") or {}).items()},
        "circles": s.get("circles", {}),
        "axes": s.get("axes", {}),
        "dimensions": [{k: d[k] for k in ("id", "view", "kind", "value", "shown", "prefix", "count") if k in d} |
                       {"target": {kk: vv for kk, vv in (d.get("link") or {}).items() if kk in ("type", "circle", "span", "axis")}}
                       for d in s.get("dimensions", [])],
        "callouts": s.get("callouts", []),
        "candidates": s.get("candidates", []),
        "sections": s.get("sections", []),
        "warnings": [w.get("code") for w in s.get("consistency", [])],
        "notes": (s.get("sheet_info") or {}).get("notes", []),
        "hidden_lines": hidden_lines(geom),
    }


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def s2_user(summary: dict, fewshot: bool = True, geom: Optional[dict] = None, init: Optional[dict] = None) -> str:
    """init: 장면 → CAD 모드(계획서 11 6절)에서만 장면 노드의 외곽을 초기 조건으로 덧붙인다. 없으면 지금과 같은 글."""
    text = ((FEWSHOT + "\n") if fewshot else "") + \
        "[이번 부품 요약 JSON]\n" + _j(brief(summary, geom)) + \
        "\n\n위 요약만으로 이 부품의 build(dwg) 코드를 써라. 출력 형식 1을 지켜라."
    if init:
        text += ("\n\n[초기 조건: 장면 노드(참고용)]\n" + _j(init) +
                 "\n장면에서 잡은 대략의 외곽이다. 도면 치수와 다르면 도면 치수를 따르고, 도면에 없는 값(추정한_값)만 이 값을 쓴다.")
    return text


def exec_fix_user(summary: dict, code: str, error: dict, geom: Optional[dict] = None) -> str:
    return ("[이번 부품 요약 JSON]\n" + _j(brief(summary, geom)) +
            "\n\n[직전 코드]\n```python\n" + code + "\n```\n\n[실행 오류]\n" +
            f"{error.get('kind')} {error.get('type', '')} {('줄 ' + str(error['line'])) if error.get('line') else ''}: "
            f"{error.get('message', '')}\n\n오류만 고친 전체 코드를 출력 형식 1로 다시 써라.")


def shape_fix_user(summary: dict, code: str, verify: dict, repeated: List[str], geom: Optional[dict] = None) -> str:
    dims = [r for r in verify.get("dims", []) if r.get("ok") is False]
    geo = [n for n in verify.get("notes", []) if not n.startswith("치수 ")]
    lines = ["[이번 부품 요약 JSON]", _j(brief(summary, geom)), "", "[직전 코드]", "```python", code, "```", "",
             f"[투영 대조 결과] 점수 {verify.get('score')}, 치수 맞음 {verify.get('dims_ok')}/{verify.get('dims_checked')}"]
    if dims:
        lines.append("치수·위치 오류:")
        lines += [f"- 치수 {r['id']}({r['view']} 뷰): 도면 {r['value']} / 모델 {r['model']}" for r in dims[:8]]
    if geo:
        lines.append("구성 오류(선이 없거나 남음):")
        lines += [f"- {n}" for n in geo[:10]]
    if repeated:
        lines.append("같은 문제가 두 번 남았다: " + "; ".join(repeated[:3]) + ". 같은 방식 대신 다른 구성 방식(다른 뷰의 윤곽, 회전, 다른 순서)을 써라.")
    lines.append("\n고친 전체 코드를 출력 형식 1로 다시 써라.")
    return "\n".join(lines)
