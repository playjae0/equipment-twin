"""지식 한 건의 검색 필드. ID, 출처, 연결, 승인 상태는 모델에서 받지 않는다."""
import re

CATEGORIES = ("기계 원리", "설비 구성", "도메인 지식", "미분류")
KINDS = ("부품", "유닛", "설비", "공정", "미분류")
# 직접 입력할 때 문장에 있는 이름만 추린다. 목록에 없는 이름은 사용자가 더할 수 있다.
NAMES = {
    "부품": ("볼스크류", "볼너트", "LM 가이드", "가이드 레일", "서보모터", "모터", "커플링",
           "감속기", "베어링", "실린더", "기어", "롤러", "풀리", "벨트", "카메라", "센서"),
    "유닛": ("직교로봇", "SCARA", "스카라", "그리퍼", "이송 유닛", "검사 유닛", "컨베이어", "구동축"),
    "설비": ("검사기", "포장기", "조립기", "검사 설비"),
}


def compact(value):
    return "".join(value.casefold().split())


def clean(value):
    s = " ".join(value.split()) if isinstance(value, str) else ""
    return "" if s.casefold() in {"모름", "없음", "미상", "미확인", "알 수 없음", "unknown", "null", "?"} else s


def inferred(text):
    target = compact(text)
    hits = [(kind, n) for kind, names in NAMES.items() for n in names if compact(n) in target]
    hits = [(k, n) for k, n in hits if not any(n != m and compact(n) in compact(m) for _, m in hits)]
    kinds = {k for k, _ in hits}
    return {"subjects": [n for _, n in hits[:6]], "kind": hits[0][0] if len(kinds) == 1 else "미분류"}


def fields(obj, *, model=False):
    # 모르는 값은 빈 목록·미분류·null로 통일한다. 잘못된 제안은 설비 편집을 막지 않는다.
    subjects = obj.get("subjects")
    if subjects is None:
        subjects = []
    if not isinstance(subjects, list):
        if not model:
            raise ValueError("대상 이름은 목록으로 입력해 주세요")
        subjects = []
    names = {}
    for item in subjects:
        name = clean(item)
        if len(name) > 40 or len(names) >= 6 or not isinstance(item, str):
            if not model:
                raise ValueError("대상은 6개까지, 이름은 각 40자까지 입력해 주세요")
            continue
        if name:
            names.setdefault(compact(name), name)
    kind = clean(obj.get("kind")) or "미분류"
    if kind not in KINDS:
        if not model:
            raise ValueError("대상 종류를 확인해 주세요")
        kind = "미분류"
    cond = clean(obj.get("condition"))
    if len(cond) > 100:
        if not model:
            raise ValueError("적용 조건은 100자까지 입력해 주세요")
        cond = ""
    return {"subjects": list(names.values()), "kind": kind, "condition": cond or None}


def model_note(value):
    if isinstance(value, str):  # 이전 모델 응답
        return clean(value)[:200] if len(clean(value)) >= 4 else ""
    if not isinstance(value, dict):
        return ""
    text = clean(value.get("text"))
    if not 4 <= len(text) <= 200:
        return ""
    cat = value.get("category")
    return dict(text=text, category=cat if cat in CATEGORIES else "미분류", **fields(value, model=True))
