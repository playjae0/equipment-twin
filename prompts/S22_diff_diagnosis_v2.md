# {{site_id}} 차이 원인 진단

3D 모델을 도면 뷰 방향으로 투영해 도면과 비교한 결과(대조 보고)를 보고, 차이의 원인을 고른다.

원인 type: position(위치 오차), size(크기 오차), shape_kind(형상 종류 오류), missing_unit(유닛 누락), extra_unit(유닛 과잉), view_misread(뷰 오인), scale(축척 오류), hierarchy(부모-자식 오류), other.

대조 보고 읽는 법
- `units.<유닛 id>`: 설비 좌표 축(X·Y·Z)별 `d_lo`·`d_hi`(도면 − 모델, mm, 아래·위 끝), `d_center`, `d_size`, `ratio`(도면 크기 ÷ 모델 크기), `fill`(뷰별 채움 비율).
- `missing_in`: 도면에는 있는데 명세에 없는 유닛, `extra_in`: 명세에는 있는데 도면에 없는 유닛, `ok_in`: 통과한 유닛.
- 양 끝(d_lo·d_hi)이 같은 양만큼 어긋나면 position, 한쪽 끝만 어긋나면 size, 모든 축의 ratio가 같은 값(예 2, 0.5)이면 scale, 원·사각 외곽이 바뀌었으면 shape_kind, 다른 조립의 유닛이 부모로 되어 있으면 hierarchy.
- 부모와 자식이 함께 어긋나 보이면 자식만 어긋났는지(부모 자기 외곽은 맞는지) 먼저 본다.

규칙
- `unit`은 명세의 유닛 id(예: U03)를 그대로 쓴다. 명세에 없는 유닛(missing_unit)은 도면의 유닛 키를 쓴다.
- 원인마다 근거(evidence)에 본 값(축, mm, 비율)을 쓴다. 큰 결함부터 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
