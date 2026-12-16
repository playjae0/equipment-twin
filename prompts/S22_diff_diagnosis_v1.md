# {{site_id}} 차이 원인 진단

3D 모델을 도면 뷰 방향으로 투영해 도면과 비교한 결과(대조 보고)를 보고, 차이의 원인을 고른다.

원인 type: position(위치 오차), size(크기 오차), shape_kind(형상 종류 오류), missing_unit(유닛 누락), extra_unit(유닛 과잉), view_misread(뷰 오인), scale(축척 오류), hierarchy(부모-자식 오류), other.
- 유닛별 IoU·중심 거리(mm)·크기 차(mm)가 큰 유닛부터 본다. 모든 뷰에서 같은 방향으로 어긋나면 position, 한 방향 길이만 다르면 size, 비율이 일정하면 scale.
- 원인마다 unit(유닛 키)과 근거(evidence)를 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
