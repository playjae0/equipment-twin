"""생성 요청의 선택 자료. 형상, 원본 자료와 생성 코드는 읽지 않는다."""
import json

from ..make import knowledge
from .files import UiError

LIMITS = {"knowledge": knowledge.LINES, "parts": 3}


def validate(options):
    if not isinstance(options, dict):
        raise UiError("참고 설정을 확인하세요")
    for key, limit in LIMITS.items():
        choice = options.get(key, "auto")
        if choice in ("auto", "off"):
            continue
        if not isinstance(choice, list) or not 1 <= len(choice) <= limit or not all(
                isinstance(x, str) and x for x in choice):
            raise UiError(f"직접 지정할 항목을 1~{limit}개 선택하세요")
    return {k: options.get(k, "auto") for k in LIMITS}


def search_terms(plan, about):
    # 검색어가 없는 이전 계획은 기존 이름 검색을 유지한다.
    terms = plan.get("lookup")
    if isinstance(terms, list) and all(isinstance(x, str) for x in terms):
        return " ".join(x.strip()[:80] for x in terms[:12]).strip()
    return about


def select(shelf, root, read, options, plan, about, job):
    legacy = options is None and not plan
    opts = validate(options or {})
    query = search_terms(plan, about)
    kc, pc = opts["knowledge"], opts["parts"]
    chosen = []
    if isinstance(kc, list):
        rows = {r["id"]: r for r in shelf.view(shelf.load())["rows"]}
        chosen = [rows[i] for i in dict.fromkeys(kc) if i in rows]
        if len(chosen) != len(set(kc)):
            raise UiError("지정한 지식이 삭제되었거나 확인 상태가 바뀌었습니다. 참고 설정을 확인하세요")
    elif kc == "auto" and (query or legacy):
        chosen = shelf.select(query, fill=legacy)
    job["know"] = [r["t"] for r in chosen]
    text = knowledge.text([r["t"] + (" (적용 조건: " + r["condition"] + ")" if r.get("condition") else "")
                           for r in chosen])
    job["references"] = []
    linked = {ref["id"] for r in chosen for ref in r.get("refs", []) if ref["id"].startswith("p-")}
    if pc == "off" or (pc == "auto" and not query):
        return text
    rows = {}
    for file in sorted((root / "parts").glob("p-*/part.json")):
        if isinstance(pc, list) and file.parent.name not in pc:
            continue
        row = read(file)
        rows[row["id"]] = row
    if isinstance(pc, list):
        ids = list(dict.fromkeys(pc))
        if not all(i in rows for i in ids):
            raise UiError("지정한 부품이 없습니다. 참고 설정을 확인하세요")
    else:
        labels = {i: " ".join([r["name"]] + [p["name"] for p in r["items"]]) for i, r in rows.items()}
        hits = knowledge.pick_lines(list(labels.values()), query, most=LIMITS["parts"])
        ids = [i for i in rows if i in linked]
        ids += [i for hit in hits for i, name in labels.items() if name == hit and i not in linked]
        ids = ids[:LIMITS["parts"]]
    for i in ids:
        r = rows[i]
        job["references"].append({"id": i, "name": r["name"], "size_mm": r["size"], "count": r["count"],
                                  "items": [[p["name"], p.get("mat"), len(p["nodes"])] for p in r["items"][:6]]})
    if ids:
        text += ("\n[보관 부품 참고 후보] 이름과 배치 기준 크기, 구성 일부다. 입력 자료가 우선이다. "
                 "맞는 정보만 참고하거나 모두 무시해도 된다. 원본 형상을 불러온 것으로 간주하지 않는다.\n"
                 + json.dumps(job["references"], ensure_ascii=False) + "\n")
    return text
