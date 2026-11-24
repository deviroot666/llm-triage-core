# STATE

## 지금 하는 일
- Phase 5b 진행 중: 주제 repo `../game-report-triage`(G0~G5). 5a(core CLI·project.py)는 완료. 188 passed, ruff 통과

## 다음 할 일
- (완료) 필수 조건 13개 체크 모두 승인·체크됨(평가 관련 4개 포함, 한계 문구 병기). 실제 검증은 Phase 6 live와 주제 repo G4·G6에서
- (사용자 지시: Phase 계획 승인 생략, 바로 진행. 필수 조건 체크·SPEC 이탈·태그·live는 여전히 승인 필요)
- 5b: `game-report-triage` G0 골격 → G1(DB·rules) → G2(tools·schemas) → G3(prompts·chain) → G4(cases) → G5(app.py) → Fake 모드 `triage-eval run`·`triage-serve` 확인. 주제 repo는 별도 STATE(`game-report-triage/docs/STATE.md`)도 갱신
- 주의: game SPEC §6.2의 `triage-eval gen`(core)은 core v0.2 제외 항목 → G4는 `scripts/build_seeds.py` + 템플릿/수작업으로 대체하거나 보고 후 결정. 사람 검수(label_status: reviewed)는 사용자 몫. game SPEC §9의 `GET /requests`(검토 큐)도 core v0.2 제외
- Phase 6: live 테스트, README(정적 prefix 길이·캐시 최소 길이·pricing 출처), `v0.1.0` 태그(승인 후)

## 막힌 점
- 없음
- 미검증: 모델별 effort 지원 범위, 캐시 최소 토큰 길이, count_tokens 모델별 지원·정확도, API JSON Schema 키워드 범위, format+tools 동시 사용 가능 여부, pricing 공식값, Edit/Write 시 hook 자동 실행, 실제 API에서의 warm-up·병렬·캐시 동작
- 확인 대기: SPEC §1의 triage-init 언급(v0.2)
- (완료) SPEC §7.4·§7.5·§7.10을 구현에 맞춤(avg_tool_calls, step_error·`<field>_off_by_n`, CSV utf-8-sig)
- (완료) SPEC §7.9: `custom.*` 지표를 History 시트·CSV에 열로 추가(primary 뒤, 응답시간 앞). run마다 없으면 빈 칸, 서식은 지정하지 않음. Δ·노이즈 판정은 custom 지표에 적용하지 않음
- 설계 메모: supplement는 체인 전체 재실행(`confirmed["supplement"]` 누적, 이전 step 출력은 `previous`, 이전 facts는 `prior_facts`로 주입 — step 이름 키로 넣으면 stale 출력이 stop_if를 오발함). 비용은 알려진 값만 합산+`cost.unknown_records`(전부 모르면 None). `fields.accuracy`=필드별 대표 지표 평균(`MAIN_SCORE`). 노이즈 판정은 parent의 std 이내. Fake 모드 `triage-eval run`은 기존 stub 응답(채점 값은 의미 없음), 입력 기반 `ToyResponder`는 tests 전용

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` (188 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 예제: `examples/toy_domain/` (체인, `data/cases.jsonl` 12건, `eval_spec.yaml`, `configs/runs/Run-01~03.yaml`)
- eval API(함수 호출): `run_eval(config, cases, chain_factory, client, spec, runs_dir=, dataset_hash=)` → `build_report(runs_dir, report_dir)`. 예: `tests/integration/test_report_e2e.py`
- 백엔드: `AnalyzeService(chain_factory, StateStore(path), run_vars, client)` → `create_app(service)` / 주제 repo용 `create_project_app(project, client=None)`
- CLI(`pip install -e .` 후): `triage-eval run <config> [--allow-multi] [--limit N] [--allow-unreviewed]`, `triage-eval report [--runs a,b]`, `triage-serve [--port]`(127.0.0.1). 현재 디렉터리의 `triage.yaml` 기준. toy: `PYTHONPATH=.. TRIAGE_FAKE_LLM=1`로 examples/toy_domain에서 실행
- 참고: Git Bash에서 `triage-eval.exe` 직접 실행은 Permission denied(원인 미확인), PowerShell·`python -m`은 정상
- 문서: `docs/OVERVIEW.md`(인계 요약), `docs/CHECKLIST.md`
- git: core 폴더가 자체 repo. 커밋은 `git -c user.name=deviroot666 -c user.email=deviroot666@users.noreply.github.com commit`
