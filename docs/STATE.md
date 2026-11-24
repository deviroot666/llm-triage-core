# STATE

## 지금 하는 일
- Phase 5 완료(core CLI·project.py + 주제 repo `../game-report-triage` G0~G5). core 217 passed, game 146 passed, ruff 통과. 다음은 사람 검수·키/마감 결정 → Phase 6

## 다음 할 일
- (사용자 지시: Phase 계획 승인 생략, 바로 진행. 필수 조건 체크·SPEC 이탈·태그·live/실제 Run은 승인 필요)
- 사용자: game `data/cases.jsonl` 120건 사람 검수(label_status: reviewed) (SPEC 이탈 항목은 승인되어 SPEC에 반영 완료)
- **API 키 없이 실행하는 길**: `TRIAGE_LLM_BACKEND=claude-cli`(Claude Code CLI, 구독 로그인). 실제 CLI로 game 체인 3케이스를 끝까지 실행해 동작 확인. 한계·동작은 SPEC §3.1. Run 기록에 `llm_backend`, 백엔드가 다른 parent와는 비교 거부
- Phase 6: live 테스트·README 작성 완료(API live는 키 없어 **한 번도 실행 안 함**). 남은 것: 사용자가 키를 `.env`에 넣고 `pytest -m live` 실행 → cache read>0 확인 → `v0.1.0` 태그(승인 후)
- 필수 조건 13개는 모두 체크됨(한계 문구 병기). 실제 검증은 Phase 6 live와 game G6에서

## 막힌 점
- 없음. 미검증: 모델별 effort 지원, 캐시 최소 토큰 길이, count_tokens 정확도, API JSON Schema 범위(정수 enum 포함), format+tools 동시 사용, pricing 공식값, hook 자동 실행, 실제 API의 warm-up·병렬·캐시
- 확인 대기: SPEC §1의 triage-init 언급(v0.2)
- 설계 메모: supplement는 체인 전체 재실행. 이전 step 출력은 `previous`, 보충 값은 `supplement`, 이전 facts는 `prior_facts`로 주입(step 이름 키로 넣으면 stale 출력이 stop_if를 오발함)
- 설계 메모: CLI 백엔드는 모델의 사고 토큰(500~900)이 출력에 포함되고 끌 수 없음(시도: MAX_THINKING_TOKENS=0, --effort low, alwaysThinkingEnabled=false, DISABLE_ADAPTIVE_THINKING 모두 효과 없음) → 출력 상한에 +3000 여유
- 설계 메모: `POST /analyze`·`supplement`는 선택 필드 `models`(step→alias)로 요청별 모델 변경, `create_project_app`은 models.yaml alias만 허용(422)
- 설계 메모: 비용은 알려진 값만 합산+`cost.unknown_records`. `fields.accuracy`=필드별 대표 지표 평균. 노이즈=parent std 이내. core Fake 모드 run은 stub이라 점수 0(배선 확인용), `ToyResponder`는 tests 전용

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe`, 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`. 테스트 `python -m pytest -q`(217 passed), 린트 `-m ruff check .`, 포맷 `-m ruff format .`
- eval API: `run_eval(config, cases, chain_factory, client, spec, runs_dir=, dataset_hash=)` → `build_report(runs_dir, report_dir)`
- 백엔드: `AnalyzeService(...)` → `create_app(service, known_models=)` / `create_project_app(project, client=None)`
- CLI: `triage-eval run <config> [--allow-multi] [--limit N] [--allow-unreviewed]`, `triage-eval report [--runs a,b]`, `triage-serve [--port]`(127.0.0.1). 현재 디렉터리의 `triage.yaml` 기준. Git Bash에서 `.exe` 직접 실행은 Permission denied(PowerShell·`python -m`은 정상)
- 예제: `examples/toy_domain/`(`PYTHONPATH=.. TRIAGE_FAKE_LLM=1`). 문서: `docs/OVERVIEW.md`, `docs/CHECKLIST.md`
- git: 자체 repo. 커밋은 `git -c user.name=deviroot666 -c user.email=deviroot666@users.noreply.github.com commit`
