# llm-triage-core 작업 규칙

@docs/SPEC.md
@docs/STATE.md

## 프로젝트
- 주제별 LLM triage 서비스 repo들이 공통으로 쓰는 Python 패키지 `triage_core` (src 레이아웃)
- 도메인(게임·버그·커머스·행사) 로직은 넣지 않는다. 필요하면 주제 repo 쪽 확장 지점으로 설계

## 명령
- 설치: `pip install -e ".[dev]"`
- 테스트: `pytest -q` (기본은 API 호출 없음) / live: `pytest -m live` (사용자가 직접 실행)
- 린트: `ruff check .` / 포맷: `ruff format .`
- Fake 모드: 환경변수 `TRIAGE_FAKE_LLM=1`

## 작업 방식
- 각 Phase는 Plan mode로 계획을 먼저 보여주고, 사용자 승인 후 구현한다
- 한 번에 하나씩 작게 구현하고, 완료 기준 명령(SPEC §12)을 실제로 실행한다
- "통과했다"고 말하지 말고 실행한 명령과 출력 요약을 보여준다. 실행하지 않은 테스트를 통과했다고 하지 않는다
- 같은 수정이 2번 실패하면 멈추고 원인 분석과 대안을 보고한다
- SPEC과 다르게 구현해야 하면 구현 전에 보고하고 승인받는다. SPEC 범위(§11) 밖 기능을 임의로 추가하지 않는다

## Claude API
- `temperature`를 사용하지 않는다
- Structured Outputs는 `output_config.format`(json_schema), Function calling은 `ToolStep`에서만. 한 호출에 둘을 섞지 않는다
- 정적 prefix(tools → system → rubric → few-shot) 뒤에 동적 입력. 동적 값을 system에 넣지 않는다
- API 파라미터·모델 ID·캐시 최소 길이·지원 JSON Schema 범위는 설치된 SDK 소스/타입과 공식 docs로 확인한다. 확인 못 하면 `# UNVERIFIED:` 주석 + 보고

## 코드 규칙
- Windows 호환: `pathlib`, `encoding="utf-8"`, 셸 스크립트 대신 Python
- 주석 최소, 공개 함수에만 짧은 docstring
- 비용 단가가 없으면 `None` (0으로 계산 금지)

## 보안
- `.env`, API 키, `*.db`, `logs/` 커밋 금지. 커밋 전 `git status` 확인
- `git push --force` 금지

## Git
- Phase 단위 커밋, 메시지 형식 `feat(core): ...` / `test(core): ...` / `docs: ...`
- 태그(`v0.1.0` 등)는 사용자 승인 후에만

## 보고
- 한국어, 기술 용어는 영어 원문. 결론 먼저, 짧게
- 확인된 사실 / 추정 / 미검증을 구분

## 작업 상태 관리 (요청하지 않아도 스스로 관리한다)
- 세션 시작 시 `docs/STATE.md`의 "다음 할 일"부터 이어간다
- 단계(Phase 또는 의미 있는 하위 작업)를 마칠 때마다 `docs/STATE.md`를 현재 상태로 **덮어쓴다**
  - 항목: 지금 하는 일 · 다음 할 일 · 막힌 점 · 실행 방법, **30줄 이내**
- 목표나 완료 기준이 바뀌면 사용자 승인 후 `docs/SPEC.md`를 수정한다
- 작업 하나가 끝나면 `docs/HISTORY.md` **맨 위에** 추가: 날짜 · 한 일 · 결정 · 다음 할 일
- `docs/HISTORY.md`는 @로 가져오지 않는다. 필요할 때만 읽는다
- 위 파일이 없으면 만들고, 갱신한 내용을 사용자에게 보여준다
