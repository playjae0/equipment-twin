"""일괄 실행·반출 요약에서 쓰는 코드 목록. 반출 요약의 글자 값은 이 목록과 자리 id·별칭(E001)뿐이다."""
from __future__ import annotations

import builtins
import re

# 설비 단위 코드 (한 설비에 여러 개 붙을 수 있음)
EQUIPMENT_CODES = {
    "OK": "명세 생성, 자기 대조 전부 통과",
    "VERIFY_FAIL": "명세는 만들었으나 자기 대조 불통 도면 있음",
    "SPEC_INVALID": "명세 검사(validate) 오류",
    "HUMAN_PENDING": "사람 확인 큐가 남음",
    "NO_DRAWINGS": "폴더에 DXF·DWG 없음",
    "PATH_MISSING": "설비 폴더 경로 없음",
    "DRAWINGS_IN_SUBFOLDERS": "폴더 바로 아래에는 도면이 없고 하위 폴더에만 있음",
    "DXF_SKIPPED": "읽지 못한 DXF 있음(나머지로 진행)",
    "DWG_OK": "DWG → DXF 변환 성공",
    "DWG_TOOL_MISSING": "DWG 변환 도구 없음(설정 dwg.*)",
    "DWG_TIMEOUT": "DWG 변환 시간 초과",
    "DWG_FAILED": "DWG 변환 실패",
    "DWG_NO_OUTPUT": "DWG 변환 도구가 끝났으나 DXF가 없음",
    "PIPELINE_ERROR": "통로 오류(명세 없음)",
    "GLB_FAIL": "glb 쓰기 실패",
    "PREP_INVALID": "prep.json 형식 오류 또는 적힌 도면이 폴더에 없음(작업대 '도면 고르기'에서 다시 저장)",
    "PREP_EMPTY": "prep.json에 고른 도면이 없음",
    "NO_UNITS": "명세에 유닛 0개(3D 생략). 막힌 단계는 report.json summary.no_units",
    "EDIT_ERROR": "사람 명세 수정 적용 실패",
    "DIAG_PASS": "진단 루프 통과",
    "DIAG_HANDOFF": "진단 루프 사람 이관",
    "EXCEPTION": "처리 중 예외(설비 1대만 실패, 일괄 실행은 계속)",
}

# 자리 단위 코드
SITE_CODES = {
    "ACCEPTED": "채택",
    "PROVISIONAL": "임시값(채택 기준 미달, 사람 확인 대기)",
    "HUMAN_QUEUE": "사람 확인 큐",
    "LLM_OK": "LLM 응답 형식·계약 통과",
    "LLM_ABSTAIN": "LLM이 답하지 않음(모름)",
    "LLM_FORMAT_FAIL": "LLM 응답 JSON 약속 위반(재요청 후)",
    "LLM_CONTRACT_FAIL": "LLM 응답 출력 계약·검증 위반(재요청 후)",
    "LLM_CLIENT_ERROR": "LLM 호출 실패(연결·인증·시간 초과)",
    "CORRECT": "정답 레이블과 일치",
    "WRONG": "정답 레이블과 불일치",
    "MISSING": "정답 레이블이 있는데 값 없음",
}

LLM_OUTCOME = {"ok": "LLM_OK", "abstain": "LLM_ABSTAIN", "format_fail": "LLM_FORMAT_FAIL",
               "contract_fail": "LLM_CONTRACT_FAIL", "client_error": "LLM_CLIENT_ERROR"}

RESOLVERS = ("rule", "llm", "human", "fixture")
LLM_CLIENTS = ("none", "mock", "openai", "rawhttp", "replay")
DWG_CONVERTERS = ("none", "accoreconsole", "oda", "command")
OS_NAMES = ("Windows", "Linux", "Darwin", "Other")

_KNOWN_EXC = {"ValidationError", "DXFStructureError", "DXFError", "LLMError", "WorkbenchError", "YAMLError",
              "JSONDecodeError"}
EXCEPTION_NAMES = {n for n in dir(builtins) if n.endswith(("Error", "Exception")) or n in {"KeyboardInterrupt"}} \
    | _KNOWN_EXC | {"OtherException"}

SITE_ID = re.compile(r"^S(0[1-9]|1[0-9]|2[0-9]|30)$")
ALIAS = re.compile(r"^E\d{3,4}$")


def exception_code(e: BaseException) -> str:
    n = type(e).__name__
    return n if n in EXCEPTION_NAMES else "OtherException"
