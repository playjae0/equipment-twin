"""설비 지식: 관련된 줄만 고르고, 비어 있으면 아무것도 더하지 않는다."""
import pytest

from eqtwin.make import knowledge


def test_only_related_lines_are_given(tmp_path):
    assert knowledge.pick(tmp_path / "none", "롤러") == [] and knowledge.text([]) == ""
    for t in ("이송 롤러의 간격은 물건 길이의 3분의 1보다 작게 한다", "로봇 손목에는 케이블 여유를 둔다", "안전 커버의 문에는 열림 스위치가 있다"):
        knowledge.add(tmp_path, t)
    knowledge.add(tmp_path, "- 로봇 손목에는 케이블 여유를 둔다")                       # 같은 것은 한 번만
    (tmp_path / "약어.csv").write_text("이름,뜻\nCV,이송 컨베이어\n", encoding="utf-8-sig")
    assert len(knowledge.rows(tmp_path)) == 5
    assert knowledge.pick(tmp_path, "롤러를 더 촘촘하게") == ["이송 롤러의 간격은 물건 길이의 3분의 1보다 작게 한다"]
    assert knowledge.pick(tmp_path, "CV 옆의 설비") == ["CV,이송 컨베이어"]
    assert knowledge.pick(tmp_path, "전체 크기를 알려줘") == []
    assert len(knowledge.pick(tmp_path, "이송 롤러 로봇 손목 안전 커버", most=2)) == 2
    got = knowledge.pick(tmp_path, "앞왼쪽 롤러", most=3, fill=True)                       # 사진만 있을 때: 맞는 줄이 먼저, 나머지는 최근 것
    assert got[0].startswith("이송 롤러") and len(got) == 3
    assert knowledge.text(["가나다라"]).endswith("- 가나다라")
    knowledge.drop(tmp_path, "로봇 손목에는 케이블 여유를 둔다")
    assert knowledge.pick(tmp_path, "로봇 손목") == []
    for bad in ("", "짧", "가" * 201):
        with pytest.raises(ValueError):
            knowledge.add(tmp_path, bad)
