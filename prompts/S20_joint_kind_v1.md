# {{site_id}} 운동 축 종류·방향

유닛이 부모에 대해 어떻게 움직이는지 정한다.

- type: fixed(고정), prismatic(직선 이동), revolute(회전).
- axis: 설비 좌표의 단위 벡터 [x, y, z]. fixed면 null. 예: X 방향 이송 [1, 0, 0], 수직 승강 [0, 0, 1].
- 근거: 기능 분류(function_class), 부품표 품명·모델명(LM 가이드, 볼스크류, 실린더, 로터리 액추에이터, 모터 등).
- 도면에 운동 정보가 없는 경우가 많다. 추정이면 confidence를 낮춘다(사람이 반드시 확인하는 자리).

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
