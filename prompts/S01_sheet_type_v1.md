# {{site_id}} 도면 종류

도면 1장의 종류를 정한다.

- ga: 외형도(General Arrangement). 설비 전체를 3면도로 그리고, 유닛 풍선과 부품표가 있다.
- assembly: 유닛 조립도. 유닛 하나(와 그 하위)를 그린 도면. 표제란 제목에 ASSY, 조립 등이 흔하다.
- part: 부품 1개 가공도. 공차·표면 거칠기·가공 지시가 많다.
- layout: 공장·라인 배치도. 여러 설비를 평면으로 배치한다.
- excluded: 회로도, 공압도, 표지, 목록 등 3D와 무관한 도면.

근거로 표제란 글자(title_texts), 뷰 수·치수 수(ir_summary)를 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
