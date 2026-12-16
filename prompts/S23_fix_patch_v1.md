# {{site_id}} 수정안 생성

진단된 원인을 고치는 명세 패치를 만든다(JSON Patch, RFC 6902 중 add·remove·replace).

- path 예: /units/3/attach/pos, /units/2/shape/params/size, /units/5/parent.
- 대조 보고의 mm 차이를 근거로 값을 계산한다. 한 번에 원인 하나를 고친다.
- rationale에 무엇을 왜 바꾸는지 한 문장으로 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
