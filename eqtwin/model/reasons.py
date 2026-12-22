"""범위 밖 사유 코드(계획서 09 1.5, T5). 도면 읽기 결과와 조립 배치 결과에서 빠짐없이 뽑는다.

OUT_FREEFORM       자유곡면 근사(스플라인·찌그러진 타원을 꺾은선으로 읽은 형상선)
OUT_MISSING_INFO   도면에 없는 정보(깊이 모름, 치수 없음, 뷰 1개, 치수 대상 없음, 조립 부품의 부품도 없음)
OUT_ASSEMBLY_EXACT 조립도에서 부품 형상을 엄밀히 복원하지 못하고 외곽 상자로 둠
OUT_PURCHASED      구매품(모델 파일 필요)
OUT_THREAD_WELD    나사·용접·표면 기호(문자로만 보존)
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

CODES = ("OUT_FREEFORM", "OUT_MISSING_INFO", "OUT_ASSEMBLY_EXACT", "OUT_PURCHASED", "OUT_THREAD_WELD")
MISSING_WARN = {"depth_unknown", "no_dims", "dims_as_text", "dim_target_missing"}
THREAD_WELD = re.compile(r"(\bM\d+(?:\.\d+)?(?:\s*[xX×]\s*\d+(?:\.\d+)?)?\b|-\s*\d?[HhGg]\b|\bTAP\b|\bUNC\b|\bUNF\b|"
                         r"\bNPT\b|\bPT\s*\d|탭|나사|WELD|용접|\bRa\s*\d|\bRz\s*\d|[▽∇]|표면\s*거칠기)", re.I)
PURCHASED_WORDS = ("BUY", "PURCHASE", "PURCHASED", "구매", "구매품", "STD", "STANDARD", "표준품")
PURCHASED_NAMES = ("MOTOR", "BEARING", "CYLINDER", "SENSOR", "REDUCER", "GEAR BOX", "GEARBOX", "COUPLING",
                   "모터", "베어링", "실린더", "센서", "감속기", "커플링")


def _texts_of(part: dict, sheet: Optional[dict] = None) -> List[str]:
    sm = part.get("summary", {})
    out = [t for t in sm.get("callouts", []) if isinstance(t, str)]
    if sheet:
        out += [n if isinstance(n, str) else str(n.get("text", "")) for n in sheet.get("notes", []) or []]
        title = set(str(t) for t in (sheet.get("title_text") or []))
        out += [str(t.get("text", "")) for t in sheet.get("texts", []) or [] if str(t.get("text", "")) not in title]
    for v in (part.get("views") or {}).values():
        out += [e.get("text", "") for e in v.get("ents", []) if e.get("type") == "text"]
    return [t for t in out if t]


def part_reasons(part: dict, sheet: Optional[dict] = None) -> List[dict]:
    """부품 하나(읽기 결과 parts[k])의 사유 코드 목록 [{code, why}]."""
    out: List[dict] = []
    approx = sum(1 for v in (part.get("views") or {}).values() for e in v.get("ents", [])
                 if e.get("approx") and e.get("role") in ("outline", "hidden"))
    if approx:
        out.append({"code": "OUT_FREEFORM", "why": f"approx_lines:{approx}"})
    sm = part.get("summary", {})
    miss = sorted({w.get("code") for w in sm.get("consistency", []) if w.get("code") in MISSING_WARN})
    nviews = sum(1 for v in sm.get("views", []) if v.get("kind", "view") == "view")
    if nviews <= 1:
        miss.append("single_view")
    if miss:
        out.append({"code": "OUT_MISSING_INFO", "why": ",".join(miss)})
    hits = sorted({m.group(0).strip().upper()[:12] for t in _texts_of(part, sheet) for m in THREAD_WELD.finditer(t)})
    if hits:
        out.append({"code": "OUT_THREAD_WELD", "why": f"marks:{len(hits)}"})
    return out


def is_purchased(row: Dict[str, str]) -> bool:
    typ = " ".join(str(row.get(k, "")) for k in ("type", "remark", "material")).upper()
    if any(w in typ for w in PURCHASED_WORDS):
        return True
    name = str(row.get("name", "")).upper()
    return any(w in name for w in PURCHASED_NAMES) and "MAKE" not in typ


def merge(*lists: Iterable[dict]) -> List[dict]:
    seen, out = set(), []
    for lst in lists:
        for r in lst:
            if r["code"] not in seen:
                seen.add(r["code"])
                out.append(r)
    return sorted(out, key=lambda r: CODES.index(r["code"]))
