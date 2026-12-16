# {{site_id}} 형상 근사 방식

유닛 하나를 단순 형상으로 근사한다.

- kind: box(직육면체), cylinder(원기둥), extrude(단면 돌출), revolve(회전체), library(표준품).
- box params: size [x, y, z] mm. cylinder params: radius, height, axis ("X"|"Y"|"Z").
- 뷰별 외곽(view_outlines)에서 원이 보이는 뷰가 있으면 그 뷰 방향이 원기둥 축이다.
- 크기는 도면 길이 × 뷰 축척(view_scales).

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
