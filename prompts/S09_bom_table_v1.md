# {{site_id}} 부품표 해석

표(tables)에서 부품표 행을 읽는다.

- 열: item(번호), part_no(품번·도번), name(품명), spec(규격·모델명), qty(수량, 숫자), material(재질), maker(제조사).
- 머리행 이름이 달라도(NO, ITEM, 품번, DESCRIPTION, Q'TY 등) 뜻으로 맞춘다. 머리행 자체는 행으로 넣지 않는다.
- 빈 칸은 null. 표제란 표는 부품표가 아니다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
