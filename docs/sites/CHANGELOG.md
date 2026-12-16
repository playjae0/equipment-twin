# 판단 자리 변경 기록

| 일자 | 회차 | 변경 | 자리 | 근거(실패 사례·통계) | 활성 자리 수 |
|---|---|---|---|---|---|
| 2026-12-16 | R0 | 초기 등록 | 1~25 | 실행계획서 v1 5장 | 25 |
| 2026-12-16 | R5 | 채점 함수 교체(허용 오차) | S02, S04, S07, S09, S11, S12, S13, S16, S17, S18, S21 | list_f1·exact는 bbox·실수 오차를 0점 처리. 실행계획서 5장 지표(IoU, %, mm)에 맞춤 | 25 |
| 2026-12-16 | R5 | 규칙 resolver 등록 | S01~S07, S09~S19, S21 | 자리 단독 정답률 100% (mock 40묶음) | 25 |
| 2026-12-16 | R6 | 프롬프트 v1 작성, llm resolver 등록 | S01~S03, S05~S11, S13~S15, S19~S23, S25 (19자리) + 공통 _system_v1, _retry_v1 | mock 왕복 19/19 자리 정답, 오류 20% 측정 기록(docs/reports/r6_eval_llm.json) | 25 |
| 2026-12-16 | R7 | 규칙 resolver·검증 함수 등록, 주체 순서 rule>llm>human, 프롬프트 v2(유닛 id 패치 경로) | S22, S23 (S24 requires에 max_iter 추가) | 오류 주입 70건 × 6구성: rule_oracle·llm_oracle 회복 70/70, 악화 패치 24/24 되돌림(docs/reports/r7_eval_diag.json) | 25 |
