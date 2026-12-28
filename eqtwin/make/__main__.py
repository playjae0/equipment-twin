"""명령: python -m eqtwin.make plan <그림·DXF> --out <새 폴더>. 부품 목록까지만 만든다(코드는 아직 만들지 않음)."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from ..config import load_config
from ..llm import make_client
from . import facts, loop, plan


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
    args = ap.parse_args(argv)
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    cfg = load_config()
    if args.once:                       # 연결 오류의 재시도까지 끈다
        for k in ("openai", "rawhttp"):
            cfg["llm"].setdefault(k, {})["net_retries"] = 0
    client = make_client(cfg)
    if client is None:
        print("[FAIL] LLM 설정이 없음 (config/inhouse.yaml의 llm)")
        return 1
    out = Path(args.out)
    if (out / "calls.jsonl").exists():
        print(f"[FAIL] 이미 결과가 있는 폴더: {out}")
        return 1
    src = facts.load([Path(f) for f in args.files], args.note, args.width)
    r = loop.plan_only(client, src, out, pairs=args.pairs == "on", retry=0 if args.once else 1)
    if r["plan"]:
        text = f"{r['plan'].get('machine', '')}\n\n{plan.table(r['plan'])}"
        (out / "plan.md").write_text(text + "\n", encoding="utf-8")
        print(text)
    print("형식 확인:", "; ".join(r["problems"]) or "문제 없음")
    return 0 if r["plan"] else 1


if __name__ == "__main__":
    sys.exit(main())
