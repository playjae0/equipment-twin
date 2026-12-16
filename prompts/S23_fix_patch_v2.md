# {{site_id}} 수정안 생성

진단된 원인을 고치는 명세 패치를 만든다(JSON Patch, RFC 6902 중 add·remove·replace).

경로 문법(유닛 id 기준, 배열 번호 아님)
- `/units/<유닛 id>`: 유닛 전체. add(새 유닛, value = 유닛 객체), remove(자식이 없는 유닛만).
- `/units/<유닛 id>/<필드>[/...]`: 필드 replace. 고칠 수 있는 필드: name, function_class, parent, attach, shape, joint, repeat, tags, bom_items.
- 예: `/units/U03/attach/pos` → [x, y, z], `/units/U02/shape/params/size` → [x, y, z], `/units/U05/parent` → "U01", `/units/U07/shape` → {"kind": "cylinder", "params": {...}}.

규칙
- 입력 `compare_report`의 mm 차이(d_lo·d_hi·d_center·d_size, 설비 좌표 축)를 근거로 값을 계산한다. attach.pos는 부모 원점 기준이다.
- 한 번에 원인 종류 하나를 고친다. 패치를 적용하면 다시 대조하며, 결함이 줄지 않으면 패치는 버려진다.
- 없는 유닛, 없는 부모, 같은 id 두 번은 쓰지 않는다. 고칠 수 없으면 output을 null로 둔다.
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
