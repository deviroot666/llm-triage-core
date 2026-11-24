# HISTORY

## 2026-11-24 — Claude Code CLI 백엔드 (API 키·크레딧 없이 실제 모델로 실행)
- 배경: 제출 마감이 목요일인데 Max 크레딧은 약 11/27부터 연결 가능하고, 사용자가 API 비용을 쓰고 싶지 않다고 해서 `claude` CLI(구독 로그인) 경로를 사용자 승인으로 추가
- 한 일: `llm/cli_client.py`(`ClaudeCliClient`: `claude -p` 헤드리스, 구조화 출력 `--json-schema`, tool 호출 흉내, 재시도·한도·출력 상한 처리, API 키 환경변수 제거), `config`의 `TRIAGE_LLM_BACKEND`, `create_client` 분기, Run 기록 `llm_backend`와 백엔드 불일치 Run 거부, History "백엔드" 열, SPEC §3.1, README, 단위 21개·통합 4개 테스트, 실제 CLI 스모크 `tests/live/test_live_cli.py`
- 실제 CLI로 확인: 평문·`Score` 스키마 구조화(정수 enum 포함 검증 통과)·tool 흉내(올바른 도구와 인자) 호출, game 체인 3케이스 end-to-end(분류·추출·도구 사용 모두 정답, 3케이스 76초, 정가 환산 $0.0144). 5시간 한도는 3케이스(약 18번 호출)로 15%→15%라 1% 미만(정수 단위 측정)
- 발견: 모델이 구조화 출력 전에 사고 토큰을 500~900개 쓰고 끌 수 없음(4가지 방법 시도) → 출력 상한이 부족하면 정상 응답도 실패. 상한에 +3000 여유를 두고, 한도 초과는 재시도하지 않고 `stop_reason=max_tokens`로 반환(처음 구현에서 이 오류를 3번 재시도해 한도를 낭비했음)
- 한계: `cache_control`·`effort` 지정 불가, tool 호출은 JSON 흉내, 비용은 정가 환산값, 호출당 수 초, 이 대화와 같은 구독 한도 사용
- 확인: `pytest -q` 217 passed(+7 live deselected), `ruff check .` 통과
- 다음 할 일: game repo 문서·measure_prefix 정리, 사람 검수 후 Run-01을 CLI 백엔드로 `--limit` 확대 측정

## 2026-11-24 — Phase 6 준비 (live 테스트·README, 실행 전)
- 한 일: `tests/live/test_live.py`(Haiku 호출·비용, 정수 enum 포함 `output_config.format`, `count_tokens`, 같은 prefix 2회 호출의 cache read), README 전면 작성(설치·태그 고정·private repo 인증, API 키/Fake/`ANTHROPIC_BASE_URL` 주의, CLI, 캐시 최소 길이 512 tokens·TTL 5분, pricing 출처, 한계)
- 확인: `pytest -q` 192 passed + 4 deselected(live), `pytest -m live`는 키 없이 4개 모두 skip(API 호출 없음). 캐시 최소 길이와 가격은 공식 문서·검색 요약으로 확인(문서는 일부만 읽음)
- 확인된 환경 사실: 이 컴퓨터에는 `ANTHROPIC_API_KEY`가 환경변수(프로세스·사용자·시스템)·`.env`·repo 어디에도 없음 → 지금까지 실제 API 호출 0회. `ANTHROPIC_BASE_URL`은 `https://api.anthropic.com`
- 다음 할 일: 사용자 키로 live 실행(승인), 사람 검수, `v0.1.0` 태그(승인 후)

## 2026-11-24 — SPEC §5.9 갱신 (요청별 models)
- 한 일: 사용자 승인으로 SPEC §5.9에 `analyze/supplement(..., model_overrides)`, `models` 요청 필드, `known_models` 422, `create_project_app`을 반영
- 다음 할 일: 사람 검수(사용자, game cases) → Phase 6

## 2026-11-24 — Phase 5 완료 (core CLI + 주제 repo game-report-triage)
- 한 일: core 5a(`project.py`·`cli.py`)에 이어 주제 repo G0~G5 구현(더미 DB·rules·tools·schemas·prompts·chain·cases 120건·few-shot·Streamlit·Run-01). 자세한 내용은 `../game-report-triage/docs/HISTORY.md`
- core에서 game 작업 중 발견·수정한 것: ① supplement 재실행이 이전 step 출력을 step 이름 키로 넣어 stop_if를 오발(→ `previous`로 이동) ② Streamlit 모델 토글을 위한 요청별 `models` override
- 확인: core `pytest -q` 192 passed, game 124 passed, 양쪽 `ruff check .` 통과. 실제 `triage-serve`(Fake)·`streamlit run`을 띄워 curl과 브라우저로 접수→결과→큐 확인
- 남은 일: 사람 검수(사용자), SPEC 이탈 항목 결정(game STATE 참고), Phase 6(live 테스트·README·`v0.1.0` 태그는 승인 후)

## 2026-11-24 — 요청별 모델 override (SPEC §6 render_model_toggle 지원)
- 한 일: `POST /analyze`·`/requests/{id}/supplement`에 선택 필드 `models`(step→alias), `AnalyzeService.analyze/supplement(…, model_overrides)`, `create_app(service, known_models=)`(모르는 alias는 422), `create_project_app`이 models.yaml의 alias만 허용. 테스트 4개 추가
- 결정: 요청별 override는 서비스 기본 `model_overrides` 위에 병합되고 해당 요청에만 적용. SPEC §6이 화면의 Step별 haiku/sonnet 토글을 요구하는데 백엔드가 모델을 고정하고 있어 필요했던 변경(SPEC에 API 필드로 명시돼 있지 않음 → 보고 대상)
- 확인: `pytest -q` 192 passed, `ruff check .`·`ruff format --check .` 통과. STATE를 30줄 이내로 정리
- 다음 할 일: game G5

## 2026-11-24 — core 결함 수정: supplement 재실행의 stale step 출력
- 발견: game 체인(classify→extract→...)을 만들다 확인. `AnalyzeService._initial_ctx`가 이전 step 출력을 step 이름 키로 넣어서, 재실행 중 첫 step 직후 `stop_if`가 아직 실행 안 된 뒤쪽 step의 낡은 `need_info`를 보고 체인을 중단함(toy는 첫 step이 extract라 덮어써져 안 드러남)
- 수정: 이전 step 출력은 `previous`, 보충 값은 `supplement`, 이전 facts는 `prior_facts` 아래에 둠. 저장되는 `confirmed`에서 `previous`는 제외(항상 최신 실행의 출력만). 모델에는 `# 확정 상태`에 `previous`로 계속 노출
- 확인: 새 테스트가 옛 동작에서는 실패(need_info로 멈춤)하고 수정 후 통과. `pytest -q` 188 passed, `ruff check .` 통과
- 다음 할 일: game-report-triage G3

## 2026-11-24 — Phase 5a 완료 (core CLI·project.py)
- 한 일: `project.py`(`load_project`: triage.yaml 로딩, `module:function` import, 경로는 root 기준), `cli.py`(`triage-eval run|report`, `triage-serve` 127.0.0.1, 사용자 오류는 exit 2), `api.create_project_app`(state.db·logs를 프로젝트 루트에), `pyproject [project.scripts]`, toy `triage.yaml`, 테스트 8개
- 결정: 사용자 지시로 Phase 계획 승인 절차 생략(메모리에 기록). Fake 모드 `triage-eval run`은 기존 stub 응답이라 점수가 0(배선 확인용). fewshot 경로는 chain 스텝의 `fewshot` 속성에서 가져와 test 입력 누출 검사에 사용
- 확인: `pytest -q` 187 passed, `ruff check .`·`ruff format --check .` 통과. 설치된 `triage-eval.exe`를 PowerShell에서 toy 프로젝트에 실행해 run·report 동작 확인. 테스트 4건은 처음에 fixture 버그(`runs` 무시 패턴이 `configs/runs`까지 제외)로 실패 → fixture 수정
- 다음 할 일: 5b `game-report-triage` G0~G5

## 2026-11-24 — custom_metrics를 History 시트에 추가 (SPEC §7.9)
- 한 일: `report.py` History에 `custom.<name>` 열 추가(`_custom_keys`: 모든 run의 `custom.*` 합집합, 정렬). 위치는 primary 뒤·평균 응답 앞. run에 없으면 빈 칸. CSV에도 동일하게 포함. 테스트 2개 추가
- 결정: custom 지표는 의미(비율 여부)를 core가 몰라서 % 서식을 지정하지 않음. Δ·노이즈 판정은 primary에만 유지(SPEC 요구 없음)
- 확인: `pytest -q` 179 passed, `ruff check .`·`ruff format --check .` 통과. SPEC은 이미 이 동작을 서술하고 있어 수정 없음
- 다음 할 일: Phase 5 (Plan mode로 계획 먼저)

## 2026-11-24 — SPEC을 Phase 4 구현에 맞춤
- 한 일: 사용자 승인으로 SPEC §7.4(`avg_tool_calls`=tool 호출 수), §7.5(`step_error` 추가, `<field>_off_by_n`, `{type, detail}`), §7.10(CSV utf-8-sig) 수정
- 발견: SPEC §7.9의 "custom_metrics를 History 시트 열로 추가"가 `report.py`에 없음(summary.json에는 `custom.*`로 존재). 승인 범위 밖이라 수정하지 않고 STATE에 결정 대기로 기록
- 확인: 문서만 변경(코드·테스트 변경 없음)
- 다음 할 일: custom_metrics History 열 처리 결정 / Phase 5 (Plan mode로 계획 먼저)

## 2026-11-24 — 평가 관련 필수 조건 4개 체크
- 한 일: 근거 보고 후 사용자 승인을 받아 CHECKLIST의 평가 관련 필수 조건 4개를 체크(줄마다 한계 병기)
- 결정: 한계 문구 — toy 12건 기준 / openpyxl 확인(Excel 앱 미확인) / Fake 값·pricing 미검증 / 규칙 메커니즘만(실제 Run은 G6). 필수 조건 13개 모두 체크 완료
- 확인: 코드 변경 없음(문서만). 직전 `pytest -q` 177 passed
- 다음 할 일: Phase 5 (Plan mode로 계획 먼저). SPEC과 달라진 점(avg_tool_calls, step_error·`<field>_off_by_n`, CSV BOM) 처리 결정 대기

## 2026-11-24 — Phase 4c 완료 (Phase 4 끝)
- 한 일: `eval/report.py`(`build_report`: `history.csv` + `eval_results.xlsx` — History·ModelCompare·PerCase_<run>·Failures_<run>), toy 데이터(`data/cases.jsonl` dev 2 + test 10, `eval_spec.yaml`, `configs/runs/Run-01~03.yaml`), end-to-end 테스트 8개. `ToyResponder`에 모델별 비용 옵션 추가(tests 전용)
- 결정: History는 Δ(parent 대비)와 노이즈 판정(parent std 이내)을 열로 포함, ModelCompare는 `changed_actual == ["models"]`인 쌍만. 숫자 셀 유지, % 서식(primary·Δ), 첫 행 고정, 열 너비 자동. CSV는 utf-8-sig(Excel 한글). toy test 10건 중 T-009·T-010은 실패 보고 경로를 검증하려고 일부러 틀리게 라벨링(wrong_label, priority_off_by_n)
- 확인: `pytest -q` 177 passed, `ruff check .`·`ruff format --check .` 통과. 생성된 xlsx를 직접 열어 시트 8개(History, ModelCompare, PerCase×3, Failures×3)와 값 확인. 테스트 1건은 처음에 실패(xlsx가 0.0을 int 0으로 읽음) → 테스트 검사를 수정
- 한계: toy는 입력 기반 Fake라 fewshot·모델 변경에 응답이 같아 Δ가 0이고 "노이즈 범위 이내"로 나옴(배선 검증용, 품질 비교 아님)
- 다음 할 일: 필수 조건 평가 관련 4개 근거 보고 → 승인 후 체크 / Phase 5 (Plan mode로 계획 먼저)

## 2026-11-24 — Phase 4b 완료 (runlog·metrics·runner)
- 한 일: `eval/runlog.py`(변경 그룹 계산·1-변수 검사·parent dataset hash 비교·`RunWriter`·run record), `eval/metrics.py`(태스크별 primary·세부 지표, 응답시간 평균/p50/p95, 비용, 캐시 비율, repeats 평균±표준편차, `within_noise`, custom_metrics 훅), `eval/runner.py`(`run_eval`: warm-up 1건 단독 → to_thread+semaphore 병렬, 케이스 단위 jsonl append), `pipeline.static_prompt_hash`, 테스트용 `tests/toy_responder.py`, 테스트 33개 추가
- 결정: `fields.accuracy`는 필드별 대표 지표 평균. 비용은 알려진 값만 합산 + `cost.unknown_records`, 전부 모르면 None. 에러 케이스는 `status=error`로 기록하고 계속(채점 자체가 실패하면 grades 비움). 기존 run 디렉터리는 덮어쓰지 않고 거부(--resume 없음). run record의 출처 키는 diff 대상에서 제외. config 기록의 prompt hash는 케이스 동적 값을 뺀 static hash
- 확인: `pytest -q` 169 passed, `ruff check .`·`ruff format --check .` 통과. 테스트 1건이 처음에 실패했고(에러 기록 경로의 재채점 예외) 에러 경로를 방어하도록 수정 후 통과
- 다음 할 일: Phase 4c (report + toy 10건 end-to-end)

## 2026-11-24 — Phase 4a 완료 (dataset·graders·failures)
- 한 일: `eval/dataset.py`(`load_cases`: split 선택, test의 unreviewed 거부, few-shot 중복 거부, `dataset_hash`), `eval/graders.py`(7개 grader + `aggregate` + `load_eval_spec` + `grade_case`), `eval/failures.py`(`classify_failures`, `summarize_failures`), 단위 테스트 30개
- 결정: Phase 4는 4a/4b/4c로 분할. Fake는 core 미변경, 테스트 전용 `ToyResponder` 사용(Phase 5 Fake 모드는 기존 stub). `expected` 키는 필드 `path`와 같고 tool_calls는 `<step>.tools`. few-shot 중복 검사는 입력의 가장 긴 문자열 값 기준 휴리스틱. expected.status≠ok이면 answer_status 필드만 채점. 실패 유형은 SPEC 9종 + `step_error`, `<field>_off_by_n`
- 확인: `pytest -q` 136 passed, `ruff check .` 통과, `ruff format --check .` 통과
- 다음 할 일: Phase 4b (runlog·metrics·runner)

## 2026-11-24 — Phase 3 완료
- 한 일: `state.py`(RequestState + SQLite StateStore, JSON 한 행), `service.py`(AnalyzeService: analyze/supplement/get, `logs/requests.jsonl`), `api.py`(FastAPI `create_app(service)`: POST /analyze, POST /requests/{id}/supplement, GET /requests/{id}), 테스트 7개 추가
- 결정: supplement는 체인 전체 재실행(SPEC §5.8). fields는 `confirmed["supplement"]`에 누적해 `# 확정 상태`로 전달, 이전 facts는 `prior_facts`로 `# 조회 사실`에 주입. Chain이 만든 request_id는 state의 id로 교체(Chain 미수정). `create_app`은 service를 받음(`project` 연결은 Phase 5)
- 확인: `pytest -q` 106 passed, `ruff check .` 통과, `ruff format --check .` 통과
- 다음 할 일: 필수 조건 "상태 관리" 근거 보고 → 사용자 승인 후 체크 / Phase 4 (Plan mode로 계획 먼저)

## 2026-11-24 — Phase 2b 완료 (Phase 2 끝)
- 한 일: `ToolStep`(tool 루프, facts는 tool_result 원본), `Chain`/`ChainResult`(stop_if, params per step, warm-up 이후 캐시 경고), `LLMClient.count_tokens` + `measure_static_prefix`/`Chain.measure_prefixes`, `examples/toy_domain/`(extract→lookup→score), 통합 테스트 8개, conftest를 tests 루트로 이동
- 결정: `Chain.run(client, inputs, run_vars, params=None, *, warm, initial_ctx)` / stop_if 사유 need_info·unsupported는 그대로 status, 그 외는 error / is_error tool 결과는 calls에만 / Fake count_tokens는 글자수÷4 추정치. SPEC §5.7 반영
- 확인: `pytest -q` 99 passed, `ruff check .` 통과. 커밋 9530aad(ToolStep·Chain) + 이번 커밋(count_tokens·toy_domain)
- 다음 할 일: 필수 조건 근거 검토(사용자) → Phase 3 (Plan mode로 계획 먼저)

## 2026-11-24 — Phase 2a 완료
- 한 일: `tools.py`(ToolRegistry: 타입힌트·docstring→스키마, 등록 순서 고정, 예외→is_error), `pipeline.py`(요청 조립 `build_request`, `LLMStep.run`, `StepTrace`), 단위 테스트 22개 추가
- 결정: few-shot 파일은 `---` 줄로 구분·앞에서 N개 / `reminder: Path|None` 필드 추가 / `context_selector` 예약 키 `confirmed`·`facts` / system 템플릿은 변수 없이 렌더(StrictUndefined로 동적 값 혼입 차단) / CoT의 `reasoning`은 trace에만 보관 / prompt_json은 스키마를 정적 system 블록으로 추가. SPEC §5.7에 반영
- 확인: `pytest -q` 65 passed, `ruff check .` 통과
- 다음 할 일: Phase 2b (Plan mode로 계획 먼저)

## 2026-11-24 — client.py sync 전용 정리
- 한 일: `AsyncLLMClient`·`FakeLLMClient.acreate` 삭제, async 테스트 2개 삭제, pyproject에서 `pytest-asyncio`와 asyncio 설정 제거, SPEC §2·§5.6 수정
- 결정: 사용처 없는 의존성은 제거(사용 계획 있으면 유지가 기준). `count_tokens` 래퍼는 사용처가 생기는 Phase 2로 연기(제외 아님), SPEC §5.6 "Phase 1"→"Phase 2"
- 확인: `pytest -q` 41 passed(`-p no:asyncio`로도 통과), `ruff check .` 통과
- 다음 할 일: Phase 2 (Plan mode로 계획 먼저)

## 2026-11-24 SPEC v0.1 범위 축소·결함 수정
- 결함: 동시 실행 캐시 warm-up, 캐시 경고 조건, facts 생성 규칙, 1-변수 그룹 단위
- 축소: async·generate·template·triage-init·core web·GET /requests·--resume·일부 시트 → v0.2
- 기타: Windows 11, serve 127.0.0.1, priority exact 병행 보고

## 2026-11-24 — Phase 1 완료
- 한 일: `usage.py`, `config.py`(+`defaults/models.yaml`, `pricing.yaml`), `schemas.py`, `prompts.py`, `llm/client.py`(LLMClient sync/async, FakeLLMClient, create_client), 단위 테스트 43개, `docs/OVERVIEW.md`
- 결정: tier는 input+cache_write+cache_read 합으로 선택, 단가 없으면 None. `to_api_schema`는 $ref 인라인·title/default 제거·additionalProperties=false·전 필드 required(보수적, UNVERIFIED). 재시도는 429/529/연결 오류 최대 4회(1,2,4,8초). Fake는 스크립트 없으면 output schema로 stub 생성. 커밋 작성자는 repo 설정 없이 `-c`로 지정
- 확인: SDK 타입으로 output_config(format/effort), cache_control(ttl), Usage 4종 토큰, temperature 부재, 모델 ID 확인
- 관찰: 이 데스크톱 세션에서는 hook이 자동 실행되지 않는 것으로 보임(수동 `ruff format`으로 처리)
- 다음 할 일: Phase 2 (Plan mode로 계획 먼저)

## 2026-11-24 — Phase 0 완료
- 한 일: pyproject(hatchling, src 레이아웃), `triage_core/__init__.py`, .gitignore, .env.example, README 골격, `.claude/settings.json` + `hooks/ruff_format.py`, 스모크 테스트, `docs/CHECKLIST.md`
- 결정: hook은 Python 스크립트(Windows 호환)로 작성, deny는 `.env` 읽기·수정과 `git push --force/-f`. pytest는 `-m 'not live'` 기본
- 확인: pip install -e ".[dev]" 성공, import 성공, ruff 통과, pytest 1 passed, hook이 실제로 파일 포맷함
- `/hooks` 화면 표시: 사용자가 터미널 claude에서 확인함 (2026-11-24)
- 미검증: Edit/Write 시 hook 자동 실행
- 다음 할 일: Phase 1 (Plan mode로 계획 먼저)

## 2026-11-24 — 설계 확정
- 한 일: SPEC v0.1 작성 (1주차 강의자료 반영)
- 결정: 공통 core는 pip 패키지 + git 태그 고정 주입 / 주제별 별도 repo / `temperature` 미사용 / Structured Outputs는 `output_config.format` / LLMStep·ToolStep 분리 / Streamlit → FastAPI 백엔드
- 다음 할 일: Phase 0
