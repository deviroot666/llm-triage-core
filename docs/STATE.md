# STATE

## 지금 하는 일
- 없음. Phase 3(state·service·api) 구현 완료. 106 passed, ruff 통과

## 다음 할 일
- 필수 조건 "상태 관리" 체크: 근거 보고 → 사용자 승인 후 CHECKLIST 체크 (아직 안 함)
- Phase 4: eval(dataset·graders·failures·runner·metrics·runlog·report). runner는 to_thread+semaphore, warm-up 1건 먼저. 1-변수는 그룹 단위. xlsx 4시트 (Plan mode로 계획 먼저)
- Phase 5: CLI(`triage-eval`, `triage-serve` 127.0.0.1) + project.py(`create_app(project)` 연결) + 주제 repo 1개
- Phase 6: live 테스트, README(정적 prefix 길이·캐시 최소 길이·pricing 출처), `v0.1.0` 태그(승인 후)

## 막힌 점
- 없음
- 미검증: 모델별 effort 지원 범위, 캐시 최소 토큰 길이, count_tokens 모델별 지원·정확도, API JSON Schema 키워드 범위, format+tools 동시 사용 가능 여부, pricing 공식값, Edit/Write 시 hook 자동 실행
- 확인 대기: SPEC §1의 triage-init 언급(v0.2)
- 설계 메모: supplement는 체인 전체 재실행. `fields`는 `confirmed["supplement"]`로 누적(확정 상태에 노출), 이전 facts는 `prior_facts`로 주입. `create_app(service)`는 Phase 5에서 project 연결

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` (106 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 예제: `examples/toy_domain/` (extract → lookup(ToolStep) → score), `build_chain(run_vars, model_overrides)`
- 백엔드: `AnalyzeService(chain_factory, StateStore(path), run_vars, client)` → `create_app(service)` (TestClient 사용)
- 문서: `docs/OVERVIEW.md`(인계 요약), `docs/CHECKLIST.md`
- git: core 폴더가 자체 repo. 커밋은 `git -c user.name=deviroot666 -c user.email=deviroot666@users.noreply.github.com commit`
