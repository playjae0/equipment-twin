# {{site_id}} 형상 고르기

유닛 하나의 3D 형상을 고른다. 좌표는 코드가 도면 윤곽에서 이미 만들었다. 너는 후보 중 하나를 고르기만 한다.

- candidate_summary: 후보 목록. id(C1, C2 …), kind, note(어떻게 만든 후보인지), iou(뷰별 투영이 도면 윤곽과 겹치는 정도, 1이 완전 일치), iou_min(가장 낮은 뷰).
- kind 뜻: box 직육면체, cylinder 원기둥, prism 한 뷰 윤곽(구멍 포함)을 시선 방향으로 돌출, lathe 축 대칭 회전체(계단 축·모터·롤러), hull 여러 뷰 윤곽의 교차(L 브래킷, 계단 블록).
- outline_summary: 뷰별 윤곽 요약. kind(rect 사각형, circle 원, profile 그 밖), through_holes(관통 구멍으로 판정된 원), feature_circles(구멍이 아닌 원 개수).
- 고르는 기준: iou_min이 가장 높은 후보 중 가장 단순한 것(box < cylinder < prism < lathe < hull). 관통 구멍이 있으면 구멍을 가진 후보. 첨부 그림에서 물체가 회전체로 보이면 lathe·cylinder.
- 맞는 후보가 없으면(전부 iou_min < 0.9) 신뢰도를 낮게 하고 가장 가까운 후보를 고른다.

출력: {"candidate": "<후보 id>", "shape": {"kind": "<그 후보 kind>", "params": {}}}. params는 비워도 된다(코드가 후보 형상으로 채움). 후보가 없으면(candidate_summary 없음) 예전처럼 box(size [x, y, z] mm) 또는 cylinder(radius, height, axis)를 직접 쓴다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
