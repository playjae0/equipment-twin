# {{site_id}} 뷰 구분

도면 한 장 안의 뷰(정면·평면·측면·상세·단면)를 나눈다.

- 엔티티 군집(entity_clusters)의 bbox를 보고 뷰 영역을 정한다. 표제란·부품표·테두리는 뷰가 아니다.
- 3각법: 정면(front) 위에 평면(top), 오른쪽에 우측면(side_right). 1각법이면 위치가 반대다. 뷰 라벨 글자가 있으면 우선한다.
- view_id는 V1, V2 … 순서로 붙이고 bbox는 [x_min, y_min, x_max, y_max] 도면 좌표다.
- 한 뷰가 여러 군집으로 쪼개져 있을 수 있다(멀리 떨어진 부품). 같은 투영 띠 안이면 합친다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
