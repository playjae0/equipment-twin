"""사내: 한글 주석·문자열이 있는 코드도 제한 실행기에서 돌아야 한다(Windows 기본 인코딩)."""
from eqtwin.cad.sandbox import run_code


def test_runner_accepts_non_ascii_code(tmp_path):
    src = ("import cadquery as cq\n\n"
           "def build(dwg):\n"
           "    # 구멍과 모따기 가공\n"
           "    note = '상자'\n"
           "    return cq.Workplane('XY').box(10, 10, len(note) * 5)\n")
    r = run_code(src, {}, tmp_path / "r")
    assert r.ok, r.error
    assert r.stats["bbox"][5] - r.stats["bbox"][2] == 10.0
