# STATE

## 지금 하는 일
- 없음. Phase 4b(runlog·metrics·runner) 완료. 169 passed, ruff 통과

## 다음 할 일
- (완료) 필수 조건 "상태 관리" 승인·체크됨. 남은 4개: 평가 관련(Phase 4 끝나고 근거 보고 → 승인 후 체크)
- Phase 4 진행(승인된 계획: 테스트 전용 `ToyResponder` fake 사용, core Fake 미변경)
  - 4c: report(CSV + xlsx 4시트) · toy 10건 cases/eval_spec/Run-01·02 · end-to-end 통합 테스트
- 구현 메모: `fields.accuracy`는 필드별 대표 지표(`MAIN_SCORE`) 평균. `avg_tool_calls`는 SPEC의 "왕복 수" 대신 tool 호출 수. 비용은 알려진 값만 합산하고 `cost.unknown_records`로 표시(전부 모르면 None). 노이즈 판정은 `metrics.within_noise`(Run-01 std 이내)
- 4c 입력: `summary.json`(primary/metrics/failures/details), `results.jsonl`(case별 expected·predicted·grades·failures·steps·reasoning), `config.yaml`(record). 테스트용 `tests/toy_responder.py`는 4c의 toy end-to-end에서 재사용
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
- 테스트: `python -m pytest -q` (169 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 예제: `examples/toy_domain/` (extract → lookup(ToolStep) → score), `build_chain(run_vars, model_overrides)`
- 백엔드: `AnalyzeService(chain_factory, StateStore(path), run_vars, client)` → `create_app(service)` (TestClient 사용)
- 문서: `docs/OVERVIEW.md`(인계 요약), `docs/CHECKLIST.md`
- git: core 폴더가 자체 repo. 커밋은 `git -c user.name=deviroot666 -c user.email=deviroot666@users.noreply.github.com commit`
