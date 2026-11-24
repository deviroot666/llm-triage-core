# STATE

## 지금 하는 일
- 없음. Phase 4(4a·4b·4c) 구현 완료. 177 passed, ruff 통과

## 다음 할 일
- (완료) 필수 조건 13개 체크 모두 승인·체크됨(평가 관련 4개 포함, 한계 문구 병기). 실제 검증은 Phase 6 live와 주제 repo G4·G6에서
- Phase 5 (Plan mode로 계획 먼저): CLI(`triage-eval run|report`, `triage-serve` 127.0.0.1) + `project.py`(triage.yaml 로딩, `create_app(project)` 연결) + 주제 repo 1개(`game-report-triage`)
- Phase 6: live 테스트, README(정적 prefix 길이·캐시 최소 길이·pricing 출처), `v0.1.0` 태그(승인 후)

## 막힌 점
- 없음
- 미검증: 모델별 effort 지원 범위, 캐시 최소 토큰 길이, count_tokens 모델별 지원·정확도, API JSON Schema 키워드 범위, format+tools 동시 사용 가능 여부, pricing 공식값, Edit/Write 시 hook 자동 실행, 실제 API에서의 warm-up·병렬·캐시 동작
- 확인 대기: SPEC §1의 triage-init 언급(v0.2)
- (완료) SPEC §7.4·§7.5·§7.10을 구현에 맞춤(avg_tool_calls, step_error·`<field>_off_by_n`, CSV utf-8-sig)
- SPEC과 다른 미구현(결정 대기): §7.9 "custom_metrics를 History 시트에 열로 추가" — summary.json에는 `custom.*`로 들어가지만 `report.py` History에는 없음. Phase 5에서 주제 repo 도메인 지표(`domain/metrics.py`)를 붙일 때 같이 구현할지 결정
- 설계 메모: supplement는 체인 전체 재실행(`confirmed["supplement"]` 누적, `prior_facts` 주입). 비용은 알려진 값만 합산+`cost.unknown_records`(전부 모르면 None). `fields.accuracy`=필드별 대표 지표 평균(`MAIN_SCORE`). 노이즈 판정은 parent의 std 이내. Fake 모드 `triage-eval run`은 기존 stub 응답(채점 값은 의미 없음), 입력 기반 `ToyResponder`는 tests 전용

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` (177 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 예제: `examples/toy_domain/` (체인, `data/cases.jsonl` 12건, `eval_spec.yaml`, `configs/runs/Run-01~03.yaml`)
- eval API(함수 호출): `run_eval(config, cases, chain_factory, client, spec, runs_dir=, dataset_hash=)` → `build_report(runs_dir, report_dir)`. 예: `tests/integration/test_report_e2e.py`
- 백엔드: `AnalyzeService(chain_factory, StateStore(path), run_vars, client)` → `create_app(service)`
- 문서: `docs/OVERVIEW.md`(인계 요약), `docs/CHECKLIST.md`
- git: core 폴더가 자체 repo. 커밋은 `git -c user.name=deviroot666 -c user.email=deviroot666@users.noreply.github.com commit`
