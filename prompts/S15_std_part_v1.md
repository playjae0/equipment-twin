# {{site_id}} 표준품

유닛이 시판 표준품인지 판단한다.

- 부품표 행에 제조사(maker)와 모델명(spec)이 있으면 표준품으로 보고 library_id에 모델명을 그대로 쓴다.
- 자체 제작품(제조사 칸이 비었거나 자사명, 도번이 자사 도번)은 library_id null.
- params에는 모델명에서 읽을 수 있는 행정(stroke), 지름 등을 숫자로 넣을 수 있다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
