# {{site_id}} 뷰 간 대응

서로 다른 뷰에 그려진 형상 묶음(view_groups) 중 같은 물체를 짝짓는다.

- 정면과 평면은 가로(x) 구간이, 정면과 측면은 세로(y) 구간이 같아야 한다(축척을 고려).
- 짝마다 {view_a, group_a, view_b, group_b}. group id는 입력의 id를 그대로 쓴다.
- 짝을 찾지 못한 묶음은 넣지 않는다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
