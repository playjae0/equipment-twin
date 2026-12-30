from eqtwin.llm.answers import extract_code

GOOD_M02 = 'import cadquery as cq\n\n\ndef build(dwg):\n    return dwg.extrude_profile("front", "L1")\n'


def _ans(code):
    return '```json\n{"part": "t", "views": {}, "plan": [], "assumed": []}\n```\n```python\n' + code + "```\n"


def test_extract_code_after_json_block():
    code, why = extract_code(_ans(GOOD_M02))
    assert why is None and "def build" in code and "```" not in code
