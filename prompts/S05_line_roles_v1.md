# {{site_id}} 선 종류 해석

레이어마다 선의 역할을 정한다.

역할: visible(외형선), hidden(숨은선), center(중심선), phantom(가상선, 운동 끝 위치), dimension(치수), text(문자), border(테두리·표제란), hatch(해칭), other.
근거: 레이어 이름(예: CENTER, HIDDEN, DIM), linetype(CENTER, DASHED, PHANTOM), 엔티티 종류 통계(layer_stats).
입력에 있는 모든 레이어에 역할을 하나씩 준다.

## 입력 (JSON)
범위: {{scope_id}}
```json
{{context}}
```

## 출력 계약 (JSON schema)
```json
{{schema}}
```
