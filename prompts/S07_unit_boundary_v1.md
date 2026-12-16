# {{site_id}} 유닛 경계

뷰별 엔티티를 유닛 단위로 묶는다. 유닛은 설비를 구성하는 기능 덩어리(프레임, 축, 그리퍼, 컨베이어, 스테이션 등)다.

- 입력의 view_groups(뷰별 형상 묶음, 엔티티 id 목록)와 pairs(뷰 간 대응)를 이용해 같은 물체를 한 유닛으로 묶는다.
- 유닛마다 unit_key(g1, g2 …), view_entities(뷰 id → 엔티티 id 목록), view_bbox(뷰 id → bbox).
- 엔티티 id는 입력에 있는 것만 쓴다. 어느 유닛에도 넣기 어려운 엔티티는 unassigned에 사유와 함께 둔다.
- 첨부 그림에서 풍선 번호가 가리키는 덩어리가 유닛 경계의 좋은 단서다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
