"""지식 저장소. 옛 기억.md와 외부 자료는 읽기만 하고 변경은 별도 JSON에 저장한다."""
import hashlib
import json
import re
import secrets
from pathlib import Path

from ..knowledge_schema import CATEGORIES, KINDS, compact, fields, inferred
from ..make import knowledge
from .files import UiError

STATES = ("확인됨", "검토 대기", "보관만")


def folder(value):
    if not isinstance(value, str):
        raise UiError("폴더 이름을 확인해 주세요")
    parts = [s.strip() for s in value.split("/")] if value.strip() else []
    if any(not s or s in (".", "..") or "\\" in s or len(s) > 40 for s in parts) or len(value) > 160:
        raise UiError("폴더 이름은 단계별로 40자까지, 구분은 / 로 해 주세요")
    return "/".join(parts)


def category(text):
    if re.search("구동|회전|토크|회전축|볼스크류|기어|하중|베어링|마찰|감속|직선운동", text):
        return "기계 원리"
    if re.search("구성|설치|배치|컨베이어|로봇|검사기|프레임|그리퍼|롤러", text):
        return "설비 구성"
    return "미분류"


class Shelf:
    def __init__(self, root: Path, write):
        self.root, self.write = root, write
        self.path = root / "knowledge" / "catalog.json"

    def load(self):
        data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        entries = data.setdefault("entries", {})
        for row in knowledge.rows(self.path.parent):
            key = "old-" + hashlib.sha256((row["src"] + "\n" + row["t"]).encode()).hexdigest()[:24]
            if key not in entries and key not in data.get("hidden", []):
                entries[key] = dict(row, id=key, state="확인됨", category="미분류", folder="", refs=[], legacy=True)
        for r in entries.values():
            if "subjects" not in r:
                r.update(inferred(r["t"]), condition=None)
        return data

    def save(self, data):
        # 외부 파일과 편집하지 않은 기억.md 줄은 매번 원본에서 읽는다.
        stored = {k: v for k, v in data["entries"].items() if not v.get("legacy")}
        self.write(self.path, dict(data, entries=stored, schema=1))

    @staticmethod
    def view(data, full=False):
        rows = list(data["entries"].values())
        if not full:
            return {"rows": [r for r in rows if r["state"] == "확인됨"]}
        return {"rows": rows, "categories": CATEGORIES, "kinds": KINDS, "states": STATES, "folders": data.get("folders", {})}

    def linked(self, item_id):
        return any(ref["id"] == item_id for r in self.load()["entries"].values() for ref in r["refs"])

    def select(self, about, fill):
        rows = self.view(self.load())["rows"]
        # 명시한 대상 이름을 우선하고, 나머지는 기존 문장 검색으로 보충한다.
        query = compact(about)
        by_text = {r["t"]: r for r in rows}
        targets = [r["t"] for r in rows if any(compact(name) in query for name in r["subjects"])]
        selected = list(dict.fromkeys(targets + knowledge.pick_lines(list(by_text), about)))
        # 최초 생성의 기존 동작은 기존 방식으로 등록한 메모에만 유지한다.
        if fill:
            for r in reversed(rows):
                if (r.get("legacy") or r.get("fallback")) and r["t"] not in selected:
                    selected.append(r["t"])
        return [by_text[t] for t in selected[:knowledge.LINES]]

    def pick(self, about, fill):
        return [r["t"] for r in self.select(about, fill)]

    def check_refs(self, refs, previous):
        if not isinstance(refs, list):
            raise UiError("참고 목록을 확인해 주세요")
        result = []
        for ref in refs:
            if not isinstance(ref, dict):
                raise UiError("잘못된 참고 항목입니다")
            if ref in previous:
                result.append(ref)
                continue
            i = ref.get("id")
            if isinstance(i, str) and re.fullmatch("p-[0-9a-f]{16}", i):
                saved = self.root / "parts" / i / "part.json"
                if not saved.exists():
                    raise UiError("보관한 부품을 다시 선택해 주세요")
                item = {"id": i, "name": json.loads(saved.read_text("utf8"))["name"]}
                if item not in result:
                    result.append(item)
                continue
            if not isinstance(i, str) or not re.fullmatch("[uf]-[0-9a-f]{8}", i):
                raise UiError("참고 항목을 확인해 주세요")
            is_unit = i.startswith("u-")
            d = self.root / ("units" if is_unit else "files") / i
            path = d / ("unit.json" if is_unit else "file.json")
            if not path.exists():
                raise UiError("참고 항목을 다시 선택해 주세요")
            info = json.loads(path.read_text("utf-8"))
            item = {"id": i, "name": info["name" if is_unit else "n"]}
            if is_unit:
                item["rev"] = info["rev"]
                if ref.get("part"):
                    parts = json.loads((d / "parts.json").read_text("utf-8"))["parts"] if (d / "parts.json").exists() else []
                    part = next((p for p in parts if p["id"] == ref["part"]), None)
                    if not part:
                        raise UiError("이 판에 해당 부품이 없습니다")
                    item.update(part=part["id"], name=item["name"] + " · " + part["name"])
            if item not in result:
                result.append(item)
        return result

    def change(self, body, *, chat=False, suggestion=False):
        data = self.load()
        entries = data["entries"]
        op = body.get("op", "save")
        if op in ("mkdir", "rmdir"):
            kind = body.get("kind")
            if kind not in ("knowledge", "units", "files", "parts"):
                raise UiError("폴더 종류를 확인해 주세요")
            dirs = data.setdefault("folders", {}).setdefault(kind, [])
            path = folder(body.get("folder"))
            if not path:
                raise UiError("폴더 이름을 입력해 주세요")
            if op == "mkdir" and path not in dirs:
                dirs.append(path)
            elif op == "rmdir":
                if any(x.startswith(path + "/") for x in dirs):
                    raise UiError("하위 폴더가 있습니다")
                if kind == "knowledge" and any(r["folder"] == path or r["folder"].startswith(path + "/") for r in entries.values()):
                    raise UiError("지식을 먼저 다른 폴더로 옮겨 주세요")
                if path in dirs:
                    dirs.remove(path)
            self.save(data)
            return self.view(data, True)
        if op == "confirm":
            row = entries.get(str(body.get("id")))
            if not row or row["state"] != "검토 대기" or row["t"] != body.get("text"):
                raise UiError("후보가 변경되었습니다. 지식 저장소에서 확인해 주세요.")
            row["state"] = "확인됨"
            self.save(data)
            return self.view(data, not chat)
        if op not in ("save", "delete"):
            raise UiError("지원하지 않는 작업입니다")
        raw = body.get("text", "")
        if not isinstance(raw, str):
            raise UiError("지식 내용을 확인해 주세요")
        text = re.sub(r"^[-*#\s]+", "", " ".join(raw.split()))
        key = body.get("id", "")
        if not isinstance(key, str) or (key and key not in entries):
            raise UiError("새로고침 후 다시 선택해 주세요")
        same = next((r for r in entries.values() if r["t"] == text and r["id"] != key), None)
        if suggestion and (same or not 4 <= len(text) <= knowledge.LINE):
            return
        if chat and same:
            if not body.get("drop") and same["state"] == "확인됨":
                return self.view(data)
            key = same["id"]
        elif same:
            raise UiError("같은 내용이 이미 있습니다")
        old = entries.get(key, {})
        if old and not old["mine"]:
            raise UiError("외부 파일에서 가져온 지식은 원본에서 수정해 주세요")
        if op == "delete" or body.get("drop"):
            if old:
                del entries[key]
                if old.get("legacy"):
                    data.setdefault("hidden", []).append(key)
        else:
            if not 4 <= len(text) <= knowledge.LINE:
                raise UiError(f"지식은 4자에서 {knowledge.LINE}자까지 한 줄로 써 주세요")
            cat = body.get("category") or old.get("category") or category(text)
            state = "검토 대기" if suggestion else body.get("state", "확인됨")
            if cat not in CATEGORIES or state not in STATES:
                raise UiError("분류 또는 상태를 확인해 주세요")
            key = key or "k-" + secrets.token_hex(8)
            if old.get("legacy"):
                data.setdefault("hidden", []).append(key)
            defaults = old if old.get("t") == text else inferred(text)
            try:
                attrs = fields({k: body.get(k, defaults.get(k)) for k in ("kind", "subjects", "condition")})
            except ValueError as e:
                raise UiError(str(e)) from e
            original = body.get("original") if suggestion else old.get("original")
            entries[key] = dict(**attrs, original=original or raw, id=key, t=text, mine=True, category=cat, state=state,
                                folder=folder(body.get("folder", old.get("folder", ""))),
                                src=old.get("src", "모델 제안" if suggestion else "직접 입력"),
                                refs=self.check_refs(body.get("refs", old.get("refs", [])), old.get("refs", [])),
                                fallback=bool(chat and not suggestion and not old and not body.get("refs")))
        self.save(data)
        return entries[key] if suggestion else self.view(data, not chat)
