# equipment-twin

사내 2D CAD 도면(DWG/DXF)을 해석하여 설비 명세(JSON)와 설비 단위 3D 모델(glTF)을 생성하는 시스템. 생성한 모델은 설비 상태 시각화용 디지털 트윈의 기준 데이터로 사용한다.

## 현재 상태

| 항목 | 내용 |
|---|---|
| 진행 회차 | 밖 작업 R1~R9 완료(G3), 사내 S1 수정 R10, 작업대 흐름 R11(도면 조사·범위)·R12(화면 도면 고르기·상자 그리기·제안 카드)·R13(단계 막대·처음 사용자 시험), 형상 개선 R14(부품 형상·현실적 mock)·R15(윤곽 기반 형상)·R16(3D 화면 품질) 완료, 사내 S1 수정 R17(DWG 변환 경로·실패 표시), LLM 주도 재설계 R18(성능 점검 `llm-probe`)·R19(LLM 에이전트 `python run.py agent`)·R20(작업대 LLM 작업자 방식: 과정 화면·자연어 지시)·R21(기준 세트 평가 `agent-bench`, 숫자만 반출) 완료. 도구형 LLM 워크플로우(`docs/plan/08`) R23(번호 체계·치수 결합·형상 도구·검증 V1~V5, `python run.py flow`)·R24(영역 분할·해석 계획 LLM 호출·토큰 표시·작업대 워크플로우 방식, 밖 G2 충족)·R25(사내 실행 명령 하나 `python run.py inhouse <DXF 폴더>`, llm-probe pick·agree·usage, 호출마다 토큰·시간 표시) 완료, 버전 0.25.0. 사내 실행 순서는 `docs/handoff/06_사내_안내서.md` 9.0 (회차별 결과는 `STATUS.md`) |
| 동작하는 것 | 명세·도면 IR·판단 기록 데이터 계약, 판단 자리 26개 정의·적재·실행 정책, 설정, mock 도면 생성기(M1·M2, 난이도 D0·D1, 정답 명세·자리 레이블, 부품 형상 채점용 M3·D3), 부품 형상(prism 돌출·lathe 회전·hull 세 뷰 교차, 구멍), 윤곽 기반 형상 판단(뷰 외곽선·관통 구멍 → 후보 → 투영 IoU로 고르기, LLM은 후보 id만), DXF 파서(블록 전개, 치수·글자·표·풍선 추출, 손상 파일 복구), IR 렌더러(영역 자르기·강조), 명세 → 3D(glb, 노드 계층·관절), 투영 대조(유닛별 IoU·mm 오차), 오류 주입 7종, 규칙 판단 19자리, 전체 통로(DXF 폴더 → 판단 자리 → 명세 → glb → 자기 대조, 미채택은 사람 확인 큐), 자리별 채점(단독·전체 통로), LLM 어댑터(OpenAI 형식·원시 HTTP·Mock·Replay, JSON 약속 규약·재요청, 프롬프트 19자리, 호출 기록·재생), 진단 루프(대조 → 원인 S22 → 수정안 S23 → 재대조, 개선 시 채택·아니면 되돌림, 반복 상한·이관 S24), 작업대 화면(도면 끌어다 놓기·파일 올리기, 도면·명세·3D 3분할, 3D는 불투명 면·유닛별 색·모서리 선·바닥 격자·그림자·선택 강조·시점 단추, 유닛 동시 강조, 사람 확인 큐 답·다시 실행, 명세 편집·되돌리기, 관절 슬라이더, 결과 = CLI), DWG 변환 래퍼(accoreconsole·ODA·명령 틀), 일괄 실행(설비별 예외 격리·결과 코드·자리별 통계·정답 대조), 3D 그림 렌더러(브라우저 없이 작업대와 같은 모습의 PNG, glb 다시 읽기), 반출 요약(숫자·코드만, 누출 검사), 반입 zip(MANIFEST·lock 파일), 도면 조사(섞인 폴더에서 같은 설비 도면 묶음 찾기, 도곽 찾기, 처리 가능성 S26 판정, 범위 자르기 → prep.json), 작업대 도면 고르기 칸(판정·이유·미리보기·범위 상자), 상자 그리기(뷰 S02·유닛 S07·범위 S26 사람 답), 제안 카드(OK·고치기·건너뛰기, 마지막 OK에서 자동 다시 실행), 단계 막대(①도면 넣기 ②고르기·진단 ③범위 지정 ④제안 확인 ⑤명세·3D, 지금 할 일·막힌 이유·다음에 누를 곳 노란 테두리, 올리면 먼저 조사하고 섞인 폴더면 고르기에서 멈춤), CLI(`selftest`, `prep`, `sites`, `schema`, `mock`, `parse`, `build`, `pipeline`, `llm`, `ui`, `dwg`, `batch`, `export-summary`, `llm-probe`, `agent`, `agent-bench`), LLM 주도 에이전트(LLM이 응답 끝 JSON 한 줄로 도구 19종을 불러 도면 → 명세·3D, 대조 미달이면 스스로 고침, 작업대 기본 방식, 자연어 지시), 사내 LLM 성능 점검(권장 agent 설정), 기준 세트 평가(설비별 도달 단계·대조·호출 수, 숫자만 반출), CI(시험 + 반입 zip 점검) |
| 사내에서 확인할 것 | 실제 AutoCAD 변환, 사내 LLM 응답 형식·정답률·제안 품질, 작업대 브라우저 표시와 처음 사용자가 막대만으로 가는지(점검표 B, 특히 B18~B21 단계 막대·B22~B26 3D 화면), 실도면 규칙 정답률 (`docs/handoff/06_사내_안내서.md` 9장) |
| 최종 형태 | GitHub main을 Code → Download ZIP으로 받아 회사 PC 새 폴더에 풀고 `pip install -r requirements-lock.txt` → `config\inhouse.yaml` 복사 → `python run.py selftest` → `python run.py inhouse <DXF 폴더>`(판 확인 → llm-probe → 권장 설정 → flow-bench → `export/` 반출 묶음, 0.25.0부터) → `python run.py ui`로 `http://127.0.0.1:8000` 작업대(단계 막대를 따라 도면 넣기 → 3D), `python run.py llm-probe` 권장값을 inhouse.yaml에 붙여 넣고 `python run.py agent-bench <폴더>` → `export-summary`로 실도면 숫자 반출(0.21 방식, `docs/handoff/06` 9.1). GitHub에 못 가는 PC는 `python tools/make_package.py` zip (사내 안내서 2장) |

## 빠른 시작

```
python -m venv .venv
.venv\Scripts\activate            (Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
python run.py selftest
python run.py sites list
python run.py mock gen --seeds 0-2
python run.py mock check
python run.py mock eval-parse          # 파서 회수율 측정
python run.py parse mock/out/m1_d0_s000 --out out/parse --png
python run.py build mock/out/m1_d0_s000/spec.json --out out/m1.glb --png
python run.py mock eval-verify          # 3D 대조·오류 주입 측정 (약 1분)
python run.py mock gen-d3 && python run.py mock eval-shape   # 부품 형상 채점 (약 4분)
python run.py pipeline mock/out/m1_d0_s000 --out out/m1      # 설비 1대 전체 통로 → spec.json, model.glb, calls.jsonl, human_queue.json
python run.py mock eval-sites --report out/r5.json            # 판단 자리 채점 (약 30초)
python run.py llm prompts                                      # 프롬프트 파일 확인
python run.py llm ping --client mock                           # LLM 연결 확인 (사내: --config config/inhouse.yaml llm ping --image)
python run.py pipeline mock/out/m1_d0_s000 --out out/m1l --llm mock --fixture mock/out/m1_d0_s000/labels.json --fixture-sites ""
python run.py pipeline mock/out/m1_d0_s000 --out out/m1r --llm replay --replay out/m1l/llm/calls.jsonl   # 기록 재생
python run.py mock eval-llm --report out/r6.json              # LLM 통로 측정 (약 2분)
python run.py pipeline mock/out/m1_d0_s000 --out out/m1d --diag    # 자기 대조 실패 시 진단 루프 → diag.json
python run.py mock eval-diag --paths --report out/r7.json     # 진단 루프·주체별 통로 측정 (약 8분)
python run.py ui                                               # 작업대 http://127.0.0.1:8000 (설비 폴더 목록 = mock/out, DWG·DXF를 끌어다 놓아도 됨)
python run.py pipeline mock/out/m1_d0_s000 --out out/m1h --answers runs/ui/m1_d0_s000/human_answers.json --edits runs/ui/m1_d0_s000/edits.json   # 작업대 결과를 CLI로 재현
python run.py mock gen-d2                                       # 섞인 도면 mock 40묶음 → mock/out_d2
python run.py prep mock/out_d2/m1_d2_s000 --out out/prep         # 도면 조사 → survey.json, prep.json
python run.py pipeline mock/out_d2/m1_d2_s000 --out out/m1p --prep out/prep/prep.json
python run.py mock eval-prep --report out/r11.json             # 조사·범위 채점 (약 70초)
python run.py mock eval-ui --captures out/cap --report out/r8.json   # 작업대 점검 (약 1.5분, node가 있으면 화면 조작 시험 포함)
python run.py dwg <DWG 폴더> --out out/dxf                     # DWG → DXF 변환만 (사내: accoreconsole)
python run.py batch mock/out --out out/batch --llm mock --fixture auto --export out/export   # 일괄 실행 + 반출 요약
python run.py export-summary out/batch --out out/export        # 반출 요약만 다시
python tools/eval_flow.py --seeds 5 --report out/r13.json     # 처음 사용자 시나리오(노란 테두리만 따라가기) 채점 (node 필요, 약 1분)
python tools/make_package.py --out dist                         # 반입 zip
python tools/package_smoke.py dist --report out/pkg.json        # zip 풀기 → selftest → 일괄 실행 → 누출 검사
python -m pytest -q
```

## 문서

| 목적 | 문서 |
|---|---|
| 처음 보는 사람 | 이 README → `STATUS.md` → `docs/handoff/01_아키텍처.md` |
| 구조 | `docs/handoff/01_아키텍처.md` |
| 판단 자리 목록·추가 방법 | `docs/handoff/02_판단자리.md`, `docs/sites/CHANGELOG.md` |
| 개발·시험 | `docs/handoff/03_개발_시험.md` |
| 왜 이렇게 정했는지 | `docs/handoff/04_결정기록.md` |
| 용어 | `docs/handoff/05_용어집.md` |
| 사내 설치·실행·반출 | `docs/handoff/06_사내_안내서.md` |
| 작업대 사용법·점검표 | `docs/handoff/07_작업대_점검표.md` |
| 실행 계획·회차 기준 | `docs/plan/01_실행계획서_v3.md`, `docs/plan/02_판정기준_v1.md`, `docs/plan/03_회차브리프_양식_v3.md` |
| 데이터 계약(JSON schema) | `docs/schema/` |

## 작업 규칙 (브랜치·병합)

| 항목 | 규칙 |
|---|---|
| 순서 | 회차는 하나씩. 현재 회차 PR이 병합되기 전에는 다음 회차 브랜치를 만들지 않음 |
| 이름 | `claude/rNN-짧은설명` (예: `claude/r7-diag`), 회차당 브랜치·PR 1개 |
| 병합 | 완료 기준 충족 + 세션 안 전체 시험 통과 + PR CI `quick` 통과 후 squash 병합(반입 직전 회차는 `full-ci` 6조합도). main 직접 push 금지 |
| 정리 | 병합 직후 브랜치를 로컬·원격 모두 삭제(저장소 설정 "Automatically delete head branches" 권장) |
