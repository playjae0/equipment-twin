# {{site_id}} 태그↔유닛·축

설비 제어 태그(PLC 주소·이름)를 유닛과 축에 연결한다.

- role: position(축 위치), state(상태·센서), alarm(알람), speed(속도), other.
- 태그 이름의 약어(예: X_POS, GRIP_CLOSE, CONV_RUN)와 유닛 이름·기능을 맞춘다.
- 대응 유닛이 없으면 unit null.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
