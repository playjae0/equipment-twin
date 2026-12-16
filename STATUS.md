# STATUS

## 현재
| 항목 | 값 |
|---|---|
| 기준 문서 | docs/plan/01_실행계획서_v3.md, docs/plan/02_판정기준_v1.md |
| 현재 회차 | R3 DXF 파서·도면 IR (R2 종료) |
| 진행 방식 | R1~R9 연속 진행, 기준 충족 시 자동 병합, 게이트에서도 멈추지 않음 |
| 활성 판단 자리 | 25 / 상한 30 |

## 회차 기록
| 회차 | 가지 | PR | 판정 | 주요 수치 | 미결 |
|---|---|---|---|---|---|
| R0 계획 v1 | claude/plan-v1 | #1 | 병합 | - | - |
| R0 계획 v2 | claude/plan-v2 | #2 | 병합 | - | - |
| R1 골격·데이터 계약 | claude/r1-skeleton | #3 | 충족 | 시험 20건, 자리 25개, schema 28개, CI 6조합 | - |
| R2 mock 생성기 | claude/r2-mock | #4 | 충족 | 묶음 40개(M1·M2 × D0·D1 × seed 10), 검사 40/40, audit 0, 정답 레이블 3,740건 | S22~S25 레이블은 R7·사내 |

## R1 판정표

R1 중 수정: Windows CI에서 한글 출력이 cp1252 콘솔 인코딩 오류로 실패하여, CLI 출력이 표현 불가 글자를 대체하도록 수정하고 cp1252·cp949 콘솔 시험을 추가했다.

| 기준 항목 | 목표 | 측정값 | 측정 조건 | 근거 파일 | 판정 |
|---|---|---|---|---|---|
| schema 단위 시험 | 전부 통과 | 20/20 통과 | Python 3.11·3.13 로컬 | tests/test_r1_*.py | 충족 |
| 판단 자리 로드 | 25개 | 25개 적재, 출력 계약·검증·채점 참조 전부 해석 | `python run.py selftest` | eqtwin/sites/defs/ | 충족 |
| JSON schema 출력 | 계약 전부 | 28개 (EquipmentSpec, DrawingIR, SiteCall, S01Out~S25Out) | `python run.py schema` | docs/schema/ | 충족 |
| CI | 통과 | 6/6 통과 | ubuntu·windows × 3.10·3.11·3.12 | PR #3 CI | 충족 |
| 관련 문서 갱신 | README, STATUS, 인계 문서 | README 개편, 인계 문서 6종 v1, 계획서 v3, 브리프 양식 v3 | - | docs/handoff/ | 충족 |

## R2 판정표

R2 중 수정: 같은 프로세스 안에서 2회 생성 비교는 일치했으나, 다른 프로세스에서 재생성하면 DXF CLASSES 절 순서가 PYTHONHASHSEED에 따라 달라짐을 발견했다(ezdxf가 set 순서로 기록). CLASSES를 이름순으로 고정하고, 재생성 확인을 golden 해시(40개) 대조로 바꿔 CI 6조합에서 측정한다. 첫 CI에서 OS·파이썬 버전별로 seed 2~3개의 해시가 달랐다(치수 화살표 좌표의 마지막 자리, numpy·libm 차이). DXF 실수 값을 소수 6자리로 정규화하고 생성기 버전을 mock-1.1로 올렸다.

| 기준 항목 | 목표 | 측정값 | 측정 조건 | 근거 파일 | 판정 |
|---|---|---|---|---|---|
| 재생성 해시 일치 | 100% | 40/40 (생성 PYTHONHASHSEED=3, 검사 =7, 다른 프로세스) | `python run.py mock gen` → `mock check`, Python 3.11 Linux | mock/build.py `regen_matches_disk` | 충족 |
| 재생성 해시 일치 (OS·버전 간) | 100% | 40/40 golden 일치는 CI 6조합에서 측정 | ubuntu·windows × 3.10·3.11·3.12 | tests/data/r2_golden.json, tests/test_r2_mock.py | CI 결과로 확정 |
| ezdxf audit 오류 | 0 | 0 (40묶음, 도면 100장) | `doc.audit()` | mock/build.py `check_bundle` | 충족 |
| 정답 명세 검사기 통과 | 100% | 40/40 (구조 검사 오류 0, 레이블 3,740건 전부 출력 계약 통과, 레이블이 가리키는 엔티티 전부 존재) | `python run.py mock check` | mock/build.py | 충족 |
| 종류별 seed 10개 | M1·M2 각 10 | M1 20묶음, M2 20묶음 (D0·D1 각 10) | seed 0~9 | - | 충족 |
| 렌더 캡처 | 종류·난이도별 | 10장 (M1·M2 × D0·D1, seed 3, 도면 전부) | ezdxf matplotlib | docs/captures/r2/ | 충족 |
| 관련 문서 갱신 | README, STATUS, 인계 문서 | 아키텍처(식별자 규칙, 묶음 구조, Provenance 정정), 개발·시험(mock 명령·난이도·규칙), 결정 D-019~D-022, 용어 4개 | - | docs/handoff/ | 충족 |

| 묶음 | 개수 | 도면/묶음 | 레이블/묶음 | 엔티티/묶음 |
|---|---|---|---|---|
| M1 D0 | 10 | 3 | 107 | 403 |
| M1 D1 | 10 | 3 | 107 | 492~501 |
| M2 D0 | 10 | 2 | 80 | 404~564 |
| M2 D1 | 10 | 2 | 80 | 513~732 |

## 남은 일
| 회차 | 내용 |
|---|---|
| R3~R9 | 실행계획서 9.2 |
| S1~S3, V1~V2 | 사내 시험, 실시간 연결 (R9 이후) |

## 알려진 한계
| 항목 | 내용 |
|---|---|
| 판단 자리 | 정의·실행 정책만 있고 규칙·LLM resolver는 아직 없음 (R5·R6) |
| 프롬프트 | llm 자리의 프롬프트 파일 이름만 정의되어 있고 파일은 R6에서 작성 |
| 출력 계약 | S01Out~S25Out은 초안. mock 정답 레이블 작성(R2)·규칙 구현(R5) 중 바뀔 수 있으며 변경 시 근거를 PR에 기록 |
| mock 범위 | 형상은 box·cylinder만, 반복은 1단계만, 회전 배치 없음. D2·D3 잡음(겹침, 해치, 축척 혼재, 누락 치수)은 아직 없음 |
| mock 정답 레이블 | S01~S21만. S22~S24는 R7, S25는 사내 태그 목록 필요 |
| 렌더 글꼴 | 캡처 PNG에서 한글이 네모로 보임(matplotlib 글꼴 문제). DXF 안 글자는 정상 |
| 운동 정보 | 도면에 운동 축·스트로크가 없는 경우가 많아 S17·S20·S21은 사람 확인 필수 |
| 콘솔 출력 | 콘솔 인코딩으로 표현할 수 없는 글자는 ?로 바뀐다(영문 Windows cp1252). 한글 Windows(cp949)에서는 한글이 정상 표시된다. 파일 출력은 모두 UTF-8 |

## 적용 기본값 (실행계획서 9.4)
| 항목 | 값 |
|---|---|
| 밖 실제 LLM API | 없음, MockClient·ReplayClient. LLM 정확도는 사내(S1)에서 측정 |
| 실행 환경 | Windows·Linux, Python 3.10~3.12 (3.11 권장), git 없음(zip 반입) |
| DWG 변환 | 기본 AutoCAD accoreconsole, 대안 ODA, DXF 직접 투입 |
| 사내 LLM 접속 | 기본 OpenAI 형식, 예비 원시 HTTP, tool calling 없음 전제 |
| 최종 실행 | `python run.py ui` (localhost:8000), `python run.py batch` |
