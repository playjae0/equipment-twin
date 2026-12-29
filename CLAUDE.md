# equipment-twin 작업 규칙 (사내 Claude Code용)

"3D 만들기"를 이어서 할 때는 `docs/handoff/12_다음_대화_인계.md`를 먼저 읽는다. 지금 상태와 다음 할 일이 있다.

자세한 구조·반복 고리·첫 작업은 `docs/handoff/09_사내_개발_가이드.md`. 이 파일은 매번 지킬 것만 적는다.
새 기능 "3D 만들기"는 `docs/make3d/시작하기.md`와 `docs/make3d/명세/설비3D_시스템_명세_v2.md`를 따른다. 옛 명세·가이드와 어긋나면 이 명세 v2가 우선이다. `docs/make3d/`의 도면은 가상 설비와 공개 도면인 시험 자료라 3번의 예외이고, 사내 도면은 여전히 레포에 넣지 않는다.

## 무엇을 만드는가
사내 도면(DWG/DXF)·스캔·PPT를 읽어 설비 3D(CadQuery STEP/glb)를 만들고, 조립·트윈 화면(상태 색)까지 잇는 프로그램이다. 블록 수준이 아니라 설비 수준 형상이 목표다.

## 두 LLM의 역할 (가장 중요)
- 너(Claude Code) = 이 프로그램의 코드를 고치는 개발자다.
- 사내 API 모델(`config/inhouse.yaml`의 llm) = 프로그램이 실행 중에 불러 CadQuery 코드·장면 초안을 쓰는 부품이다.
- 너는 부품 모델 코드(`model.py`)를 직접 써서 통과시키지 않는다. 사내 모델 성능을 잴 수 없게 된다.
  - 예외: 원인을 가르는 진단에서는 손 코드를 쓸 수 있다(`run.py model --code`). 이때 결과는 `source human`으로 남고, 성능 숫자에 넣지 않는다.

## 매번 지킬 것
1. 키는 환경변수 `EQTWIN_LLM_KEY`로만 둔다. 파일·로그·출력에 쓰지 않는다.
2. 반출(사외로 가져가는 것)은 `python run.py export-check <파일>`이 [OK]인 숫자·코드 JSON만이다.
   - 도면·도면 글자·파일 이름·경로·좌표는 반출하지 않는다.
   - `calls.jsonl`·`llm/`·`model.py`·`verify.json`·`result.json`·그림은 사내에 둔다.
3. 도면 파일을 레포(tests 포함)에 넣지 않는다. 결함은 합성 도면 시험으로 재현한다(가이드 6장).
4. 통과 기준을 낮추지 않는다.
   - 대상: `eqtwin/model/verify.py`의 재현·정밀 0.99·허용 오차, 시험의 게이트 숫자.
   - 시험을 지우거나 기대값을 바꿔 통과시키지 않는다. 바꿔야 하면 이유를 적고 사용자에게 묻는다.
5. 한 번에 원인 하나만 고친다. 고친 뒤 같은 도면으로 다시 돌리고 회귀 검사를 한다(가이드 4장). 숫자가 나빠지면 되돌린다.
6. 고칠 때마다 판을 올린다(`0.45.0-ihN`, 세 곳: `pyproject.toml`, `eqtwin/__init__.py`, `tests/test_r26_core.py`). `docs/handoff/10_사내_작업기록.md`에 한 줄을 남긴다.
7. git은 이 PC 안에서만 쓴다(브랜치 `ih/<주제>`). 원격 push·패치 반출은 사용자 결정이다.
8. 새 패키지 설치, LLM 호출 상한(`LIMITS`) 올리기, 모델 바꾸기, 통과 기준 변경은 사용자에게 먼저 묻는다.

## 자주 쓰는 명령 (레포 폴더, 가상환경 활성화 상태)
```
python run.py selftest
python run.py llm-probe --out runs/probe
python run.py inhouse <도면 폴더> --out runs/<이름> --limit 3 --bench skip
python run.py read <도면.dxf> --out runs/read/<이름>
python run.py model <도면.dxf> --out runs/model/<이름> [--part S001.P1] [--code <손 코드.py>]
python run.py testset --out runs/testset --read
python tools/model_gates.py runs/testset
python tools/realdwg_check.py <도면 폴더> --out runs/rc
python -m pytest -q
```
