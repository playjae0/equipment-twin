# {{site_id}} 치수↔형상

치수(dimensions)를 유닛의 형상 파라미터에 연결한다.

- param: size[0](설비 X 길이), size[1](Y), size[2](Z), radius, height.
- 치수 정의점이 유닛 외곽의 모서리(선형 치수) 또는 원(지름 치수)에 붙어 있는지로 판단한다.
- 치수 하나는 파라미터 하나에만 연결한다. 다른 유닛의 치수는 넣지 않는다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
