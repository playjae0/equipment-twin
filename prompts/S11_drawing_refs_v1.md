# {{site_id}} 도면 간 참조

도면 사이 참조 표기를 찾는다.

- 예: "SEE DWG M1-0000-002", "상세 A 참조", "DETAIL B (SHEET 3)".
- marker는 참조 글자(ref_texts)의 id, source_sheet는 그 글자가 있는 도면, target_sheet는 가리키는 도면 번호(입력 sheets에 있는 것만).
- 도착 도면이 목록에 없으면 target_sheet를 null로 둔다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
