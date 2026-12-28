"""부품 목록의 ID·수량과 코드가 만든 부품을 맞춘다(명세 5.2). 빠진 부품을 찾는다.

코드의 부품은 목록에서 가장 길게 맞는 ID에 붙인다: roller, roller_04 → roller(놓인 개수를 셈), motor_fan → motor(나눈 부품).
"""
from __future__ import annotations

import re
from typing import Dict, List


def compare(plan: dict, built: List[dict]) -> dict:
    """built: parts.json의 parts(id, nodes). 반환 rows의 state: ok | missing | qty | unmeasured."""
    stems = [re.sub(r"_\d+$", "", p["id"]) for p in plan["parts"]]
    names = {p["id"]: p["id"] for p in plan["parts"]}
    for p, s in zip(plan["parts"], stems):      # 목록이 roller_1이면 roller_2, roller_3도 그 부품으로 본다
        if stems.count(s) == 1:
            names.setdefault(s, p["id"])
    order = sorted(names, key=len, reverse=True)
    whole: Dict[str, int] = {}          # 이름이 같거나 번호만 붙은 부품이 놓인 개수
    split: Dict[str, List[str]] = {}    # 다른 말이 더 붙은 부품(재질이나 추론한 곳을 나눈 것)
    extra = []
    for b in built:
        name = next((i for i in order if b["id"] == i or b["id"].startswith(i + "_")), None)
        owner = names.get(name)
        if owner is None:
            extra.append(b["id"])
        elif re.fullmatch(r"(_\d+)*", b["id"][len(name):]):
            whole[owner] = whole.get(owner, 0) + len(b["nodes"])
        else:
            split.setdefault(owner, []).append(b["id"])
    rows = []
    for p in plan["parts"]:
        i, want = p["id"], p.get("qty")
        n = whole.get(i)
        if n is None and i not in split:
            state = "missing"
        elif n is None or want is None:
            state = "unmeasured"        # 나눈 부품만 있거나 목록의 수량이 없어 개수를 못 맞춤
        else:
            state = "ok" if n == want else "qty"
        rows.append({"id": i, "name": p.get("name", ""), "why": p.get("why", ""), "want": want, "got": n,
                     "split": split.get(i, []), "state": state})
    return {"rows": rows, "extra": extra, "missing": [r["id"] for r in rows if r["state"] == "missing"],
            "counts": {s: sum(r["state"] == s for r in rows) for s in ("ok", "missing", "qty", "unmeasured")}}


def report(res: dict) -> str:
    c = res["counts"]
    out = [f"부품 목록 {len(res['rows'])}개 중 맞음 {c['ok']}, 빠짐 {c['missing']}, 수량 다름 {c['qty']}, 못 잼 {c['unmeasured']}"]
    for r in res["rows"]:
        if r["state"] == "missing":
            out.append(f"빠진 부품: {r['id']} ({r['name']}) - {r['why']}")
        elif r["state"] == "qty":
            out.append(f"수량 다름: {r['id']} ({r['name']}) 목록 {r['want']}, 3D {r['got']}")
    if res["extra"]:
        out.append("목록에 없는 부품: " + ", ".join(res["extra"]))
    return "\n".join(out)
