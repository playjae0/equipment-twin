"""명령(python -m eqtwin.make).

plan <그림·DXF> --out <새 폴더>                      부품 목록까지만
unit <그림·DXF> --plan <plan.json> --out <새 폴더>   그 목록으로 코드·3D·그림까지
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from ..config import load_config
from ..llm import LLMError, make_client
from . import check, facts, loop, plan


class Limited:
    """모델 호출 횟수의 상한. 넘으면 부르지 않고 멈춘다."""

    def __init__(self, client, most: int):
        self.client, self.name, self.left = client, getattr(client, "name", ""), most

    def complete(self, req):
        if self.left <= 0:
            raise LLMError("정한 호출 횟수를 다 씀")
        self.left -= 1
        return self.client.complete(req)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eqtwin.make")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="그림·DXF → 설비의 부품 목록(보이는 것 + 추론한 것)")
    p.add_argument("files", nargs="+", help="그림(PNG·JPG)이나 DXF")
    p.add_argument("--out", required=True, help="결과 폴더(새 폴더)")
    p.add_argument("--note", default="", help="사용자의 설명")
    p.add_argument("--width", type=float, help="실제 전체 폭(mm). 모르면 비움")
    p.add_argument("--pairs", default="on", choices=["on", "off"], help="지시문에 짝 표(명세 5.2)를 넣기")
    p.add_argument("--once", action="store_true", help="모델을 한 번만 부름(다시 묻기·이어 받기·재시도 없음)")
    u = sub.add_parser("unit", help="정한 부품 목록으로 설비 코드·3D·그림 만들기")
    u.add_argument("files", nargs="+", help="부품 목록을 만들 때와 같은 자료")
    u.add_argument("--plan", required=True, help="plan.json")
    u.add_argument("--out", required=True, help="결과 폴더(새 폴더)")
    u.add_argument("--note", default="", help="사용자의 설명")
    u.add_argument("--width", type=float, help="실제 전체 폭(mm). 모르면 비움")
    u.add_argument("--rounds", type=int, default=0, help="그림을 보고 고치는 횟수")
    u.add_argument("--max-calls", type=int, default=7, help="모델 호출 횟수의 상한(연결 재시도는 하지 않음)")
    args = ap.parse_args(argv)
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    cfg = load_config()
    if args.cmd == "unit" or args.once:                       # 연결 오류의 재시도까지 끈다
        for k in ("openai", "rawhttp"):
            cfg["llm"].setdefault(k, {})["net_retries"] = 0
            if args.cmd == "unit":      # 코드가 길어 답이 오래 걸린다
                cfg["llm"][k]["timeout_s"] = 900
    client = make_client(cfg)
    if client is None:
        print("[FAIL] LLM 설정이 없음 (config/inhouse.yaml의 llm)")
        return 1
    out = Path(args.out)
    if (out / "calls.jsonl").exists():
        print(f"[FAIL] 이미 결과가 있는 폴더: {out}")
        return 1
    src = facts.load([Path(f) for f in args.files], args.note, args.width)
    if args.cmd == "unit":
        chosen = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        r = loop.run(Limited(client, args.max_calls), src, out, rounds=args.rounds, plan=chosen)
        for x in r["runs"]:
            print(f"v{x['version']} 실행 {x['try']}회: {'성공' if x['ok'] else '실패 ' + str(x['error'])[:200]}")
        if not r["best"]:
            print("만들지 못함")
            return 1
        print(check.report(r["best"]["match"]))
        print("결과:", r["best"]["folder"])
        return 0
    r = loop.plan_only(client, src, out, pairs=args.pairs == "on", retry=0 if args.once else 1)
    if r["plan"]:
        text = f"{r['plan'].get('machine', '')}\n\n{plan.table(r['plan'])}"
        (out / "plan.md").write_text(text + "\n", encoding="utf-8")
        print(text)
    print("형식 확인:", "; ".join(r["problems"]) or "문제 없음")
    return 0 if r["plan"] else 1


if __name__ == "__main__":
    sys.exit(main())
