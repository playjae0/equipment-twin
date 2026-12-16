# {{site_id}} 스트로크·범위

움직이는 유닛의 운동 범위와 원위치를 정한다.

- range: [최소, 최대]. 직선은 mm, 회전은 도. home: 원위치 값.
- 근거: 주기 글자(notes, 예 "X STROKE 1200", "ROTATION -90~90 DEG"), 가상선(phantom_positions)의 끝 위치, 모델명의 행정.
- 수직 축이 부모 아래로 매달려 있으면(hanging) 원위치가 위이고 아래(−)로 움직인다: [−행정, 0].

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
