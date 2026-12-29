# equipment-twin

사내 2D CAD 도면(DWG/DXF)을 CAD 자료로 읽고, LLM이 부품마다 CadQuery 모델링 코드를 써서 STEP·glb 3D 모델을 만든다. 만든 솔리드는 도면의 뷰와 투영 대조해 맞을 때까지 고친다. 생성한 모델은 설비 상태 시각화용 디지털 트윈의 기준 데이터로 쓴다.

## 새 화면: 3D 만들기 (0.45.0-ih8, 지금 개발하는 본체)

사진이나 도면을 넣으면 모델이 부품 목록을 만들고, 사람이 확인한 뒤 설비 전체의 3D를 만든다. 말이나 숫자로 고치고, 배운 것은 설비 지식으로 저장한다. 단계마다 쓴 토큰을 보여 준다.

| 항목 | 내용 |
|---|---|
| 켜기 | `python run.py ui` → `http://127.0.0.1:8000/app`. 모델 연결은 `config/inhouse.yaml`과 환경변수 `EQTWIN_LLM_KEY` |
| 받는 파일 | PNG, JPG, DXF, DWG. PDF와 STEP은 아직 읽지 못한다 |
| 코드 | `eqtwin/make/`, `eqtwin/ui/library.py`, `eqtwin/ui/static/app/` |
| 명세 | `docs/make3d/명세/설비3D_시스템_명세_v2.md` |
| 상태와 다음 할 일 | `docs/handoff/12_다음_대화_인계.md` |

아래는 옛 화면(`/`, `/editor`, `/twin`)과 도면 읽기의 설명이다. 도면 대조와 레이아웃을 새 화면으로 옮길 때까지 남긴다.

## 현재 상태 (옛 화면과 도면 읽기)

| 항목 | 내용 |
|---|---|
| 판 | 0.30.0 (R30: 트윈 장면·태그 연결표·가짜 신호 상태 색·mock 설비·사진 → 상자·원통 근사. R29: 조립도 배치·노드 glb(m)·사내 7단계). 계획서 `docs/plan/09_CAD코드_형상_계획서_v4.md`, 회차 기록 `STATUS.md` |
| 동작하는 것 | DWG→DXF 변환, DXF 열기·도면 그림·엔티티 집계, CadQuery 제한 실행기(AST 허용 목록·별도 프로세스·시간 상한), HLR 뷰 투영(보이는 선·숨은선), STEP·glb 출력, 정답 시험 세트(정답 모델 15종 → DXF 27장, 작도 습관 변형 12장), 도면 읽기(도곽·부품·뷰·투영법·치수 연결·원↔선 짝·풍선↔부품표·일관성 경고·요약 JSON·크롭, 시험 세트 읽기 채점 18항목), 사내 LLM 점검(연결·JSON·그림·CadQuery 코드), 사내 실행 명령 하나(`inhouse`, 7단계: 판 확인·probe·읽기·부품 모델·조립·합성 세트 정확도·반출), 반출 검사, LLM 모델링(`model`, 고친 코드 다시 돌리기 `--code`), 조립 배치(`assembly`: 부품표 연결·실솔리드 배치·상자·구매품 자리·사유 코드·설비→유닛→부품 노드 glb, m), 작업대(올리기·폴더 열기·영역 상자·단계 즉시 표시·부품 모델 겹쳐 보기·코드 고치기·3D 뷰어·내려받기), 트윈 화면(`twin`: 노드 선택·태그 연결표·신호 상태 색·경고), 사진 근사(`photo`, 해보기) |
| 다음 회차 | 계획서 v4 회차(R26~R30) 끝. 다음은 사내 시험 숫자를 보고 정함 |
| 사내 실행 | `docs/handoff/06_사내_안내서.md` 9장 |
| 정리 | 옛 판단 자리·에이전트·워크플로우 형상 방식은 삭제. 목록은 `docs/handoff/08_정리_남김삭제_목록.md` |

## 빠른 시작

Python 3.11 이상.

```
python -m venv .venv
.venv\Scripts\activate            (Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
python run.py selftest
python run.py testset --out runs/testset
python run.py inhouse runs/testset --llm script --limit 3 --model skip --bench skip --out runs/inhouse
python run.py assembly <설비 폴더> --out runs/assy --models <부품 모델 폴더>
python run.py ui runs/testset                       # http://127.0.0.1:8000
python run.py twin --mock runs/twin_mock            # http://127.0.0.1:8000/twin
python run.py cad-run model.py --out out/run        # CadQuery 코드(def build(dwg)) → STEP·glb
python -m pytest -q
```

## 문서

| 목적 | 문서 |
|---|---|
| 처음 보는 사람 | 이 README → `STATUS.md` → `docs/handoff/01_아키텍처.md` |
| 계획·회차 기준 | `docs/plan/09_CAD코드_형상_계획서_v4.md` |
| 구조 | `docs/handoff/01_아키텍처.md` |
| 개발·시험 | `docs/handoff/03_개발_시험.md` |
| 왜 이렇게 정했는지 | `docs/handoff/04_결정기록.md` |
| 용어 | `docs/handoff/05_용어집.md` |
| 사내 설치·실행·반출 | `docs/handoff/06_사내_안내서.md` |
| 남김·삭제 목록 | `docs/handoff/08_정리_남김삭제_목록.md` |

## 작업 규칙 (브랜치·병합)

| 항목 | 규칙 |
|---|---|
| 순서 | 회차는 하나씩. 현재 회차 PR이 병합되기 전에는 다음 회차 브랜치를 만들지 않음 |
| 이름 | `claude/rNN-짧은설명`, 회차당 브랜치·PR 1개 |
| 병합 | 게이트 충족 + 전체 시험 통과 + PR CI `quick` 통과 후 squash 병합(반입 직전 회차는 `full-ci` 4조합도). main 직접 push 금지 |
| 정리 | 병합된 브랜치는 저장소 설정으로 자동 삭제 |
