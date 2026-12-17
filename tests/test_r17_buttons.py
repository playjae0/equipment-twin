"""R17 단추 이름: 모든 단추는 '동사+대상'으로 하는 일을 말하고 마우스를 올리면 한 줄 설명(title)이 뜬다."""
from __future__ import annotations

import re

from eqtwin.config import ROOT

STATIC = ROOT / "eqtwin" / "ui" / "static"


def test_buttons_have_verb_names_and_titles():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    buttons = re.findall(r"<button([^>]*)>([^<]*)", html)
    assert len(buttons) >= 20
    for attrs, label in buttons:
        assert 'title="' in attrs, label
    labels = {lab.strip() for _a, lab in buttons}
    for old in ("열기·실행", "도면 고르기", "다시 실행(사람 답 반영)", "OK", "고치기", "건너뛰기", "상자 그리기", "범위 맞음",
                "고른 도면으로 저장·실행", "파일 올리기", "폴더 올리기"):
        assert old not in labels, old
    for new in ("3D 만들기 시작", "도면 검사하기", "답 반영해 다시 만들기", "제안대로 저장", "답 직접 쓰기", "나중에 하기",
                "범위 상자 그리기", "제안 범위 확정", "고른 도면으로 3D 만들기"):
        assert new in labels, new


def test_messages_use_new_button_names():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for old in ("[열기·실행]", "[도면 고르기]", "[다시 실행]", "[OK]", "[고치기]", "[건너뛰기]", "[상자 그리기]", "[범위 맞음]",
                "[고른 도면으로 저장·실행]"):
        assert old not in js, old
    assert "sheet" in js and "title:" in js   # 도면 탭 단추도 title을 단다
