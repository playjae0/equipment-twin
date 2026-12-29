"""모델 호출. 답이 길어 잘리면 끊긴 곳부터 이어 받는다."""
from __future__ import annotations

from typing import List

CONTINUE = "\n\n[지금까지 네가 쓴 답]\n{}\n\n답이 여기서 끊겼다. 바로 다음 글자부터 이어서만 쓴다. 앞을 반복하지 말고 코드 블록을 새로 열지 않는다."


def ask(caller, stage: str, system: str, user: str, images: List[bytes], format_retry: int = 0, more: int = 4) -> str:
    out = caller.call(stage, system, user, images, format_retry)
    for _ in range(more):
        if caller.log.rows[-1].get("finish") != "length":
            break
        out += caller.call(stage + "_more", system, user + CONTINUE.format(out), images, format_retry)
    return out
