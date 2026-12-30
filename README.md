# equipment-twin

## 설비 3D 만들기 · 0.45.0-ih17

사진이나 도면을 넣으면 모델이 부품 목록을 만들고, 사람이 확인한 뒤 설비 전체의 3D를 만든다. 말이나 숫자로 고치고, 배운 것은 설비 지식으로 저장한다. 단계마다 쓴 토큰을 보여 준다.

| 항목 | 내용 |
|---|---|
| 켜기 | `python run.py ui` → `http://127.0.0.1:8000/app`. 모델 연결은 `config/inhouse.yaml`과 환경변수 `EQTWIN_LLM_KEY` |
| 받는 파일 | PNG, JPG, DXF, DWG. PDF와 STEP은 아직 읽지 못한다 |
| 코드 | `eqtwin/make/`, `eqtwin/ui/library.py`, `eqtwin/ui/static/app/` |
| 명세 | `docs/make3d/명세/설비3D_시스템_명세_v2.md` |
| 상태와 다음 할 일 | `docs/handoff/12_다음_대화_인계.md` |

## 시작하기

Python 3.11 또는 3.12 환경에서 배포용 의존성은 `requirements-lock.txt`, 개발용은 `requirements-dev.txt`를 사용한다.

```sh
python run.py selftest
python run.py ui
```

`/`는 `/app`으로 연결된다. 기본 주소는 http://127.0.0.1:8000/app 이다.
브라우저를 자동으로 열지 않으려면 `--no-browser`를 붙인다. 포트는 `--port`로 바꾼다.
DXF와 이미지는 바로 열 수 있다. DWG 변환 도구는 `config/inhouse.example.yaml`을 참고해 지정한다.
모델 연결 없이도 기존 설비를 열고 동작을 확인할 수 있다.

## 설비와 동작

설비를 열고 고치기에서 구동부와 동작점을 확인한다. ⑦ 동작에서 직접 이동하거나 경로를 기록하고 재생한다.
동작은 설비 판별로 저장된다. 새 판에서는 이전 동작이 자동으로 이어지지 않는다.
레이아웃 예시는 `/app#tray-flow/3`, `/app#factory-line/3`, `/app#aging-cell/3`에서 연다.
에이징 예시의 설비 교체는 새로고침하면 초기화된다.

## 시험과 배포

```sh
python tools/run_tests.py 6
node tests/js/smoke_factory.js
python tools/make_package.py --out dist
python tools/package_smoke.py dist
```

Node.js 22로 물류 시험을 실행한다. 패키지 점검은 압축을 풀고 무결성, selftest, 화면과 API를 확인한다.
실제 화면 시험에는 이 PC에 저장된 응답이 필요하다. [인계 문서](docs/handoff/12_다음_대화_인계.md)를 참고한다.
로컬 `ih/<주제>` 브랜치에서 작업하고 사용자 승인 후 PR을 올린다. main 직접 push는 금지한다.
전체 시험과 PR의 quick 검사 통과 후 squash 병합한다. 반입 전에는 full-ci로 Windows와 Linux를 확인한다.
