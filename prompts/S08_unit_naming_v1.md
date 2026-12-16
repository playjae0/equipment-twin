# {{site_id}} 유닛 이름·기능

유닛 하나의 이름과 기능 분류를 정한다.

- name: 부품표 행(bom_row)의 품명이 있으면 그대로 쓴다. 없으면 근처 글자(nearby_texts)로 짧은 이름을 만든다.
- function_class: frame(가대·베이스), conveyor(컨베이어·벨트·롤러), linear_axis(직선 이송축, 슬라이더, 실린더), rotary_axis(회전축, 인덱스 테이블), gripper(그리퍼·척·흡착), station(작업 스테이션, 지그), cover(커버·안전 펜스), cabinet(제어반), other.
- 품명의 영문·한글 약어(ASSY, UNIT, AXIS, GRIPPER, CONV 등)와 제조사·규격(예: 로봇 실린더 모델명)을 근거로 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
