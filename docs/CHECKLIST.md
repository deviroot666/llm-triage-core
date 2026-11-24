# CHECKLIST — llm-triage-core

> 진행하면서 `[x]`로 바꾼다. 상세 기준은 SPEC §0(필수 조건), §12(Phase)가 기준.
> 매 Phase 공통 흐름: 계획(Plan) → 승인 → 작게 구현 → 명령 실행·출력 확인 → 커밋 → STATE/HISTORY 갱신

## 공통 필수 조건 (과제) — 충족 시 체크
- [x] System·User Prompt 분리 (Phase 1~2)
- [x] 주요 파라미터 설정: max_tokens / stop_sequences / effort (Phase 1)
- [x] Markdown 프롬프트 템플릿 + 섹션 lint (Phase 1)
- [x] Few-shot (Phase 2)
- [x] Decomposition, Prompt Chaining (Phase 2)
- [x] CoT (Phase 1 스키마 / Phase 2 variant)
- [x] Rubric (Phase 2)
- [x] 정보 부족 시 답변 불가 처리 (Phase 1 스키마 / Phase 2 stop_if)
- [x] Structured Outputs (JSON Schema) (Phase 1~2)
- [x] Function calling (Phase 2)
- [x] Context 선별·위치 배치 (Phase 2)
- [x] 상태 관리 (Phase 3) — Fake 기준 검증. 실제 모델의 확정 상태 활용은 Phase 6 live에서 확인
- [x] Prefix cache 고려 배치 + 캐시 토큰 로깅 (Phase 2) — 배치·경고 규칙까지 확인. 실제 cache hit는 Phase 6 live에서 확인
- [x] 여러 LLM 태스크 조합 (Phase 2)
- [x] 입력·정답 평가셋과 지표 (Phase 4) — toy 12건 기준. 실제 정답 라벨은 주제 repo G4에서 작성·검수
- [x] Python 자동 채점, CSV·Excel (Phase 4) — openpyxl로 확인, Excel 앱에서는 미확인
- [x] 품질·응답시간·비용 비교 (Phase 4) — Fake가 만든 값. 실제 비교는 live Run 필요, pricing 단가는 강의자료 값(미검증)
- [x] Baseline 후 한 변수씩 개선 (Phase 4) — 규칙 강제 메커니즘까지 확인. 실제 baseline→개선 Run은 주제 repo G6에서

## Phase 0 — 초기화
- [x] 계획 승인
- [x] pyproject.toml, `src/triage_core/__init__.py`
- [x] .gitignore, .env.example, README 골격
- [x] `.claude/settings.json` (PostToolUse ruff format, deny: .env / push --force)
- [x] `pip install -e ".[dev]"` 실행·출력 확인
- [x] `python -c "import triage_core"` 확인
- [x] `ruff check .`, `pytest -q` 실행·출력 확인
- [x] hook 실제 동작 확인 (스크립트 단독 실행 + `/hooks` 표시 확인, 자동 실행은 미확인)
- [x] git status 확인 후 커밋 `feat(core): phase 0 scaffold`
- [x] STATE 덮어쓰기, HISTORY 맨 위 추가

## Phase 1 — config, LLMClient+Fake, prompts, schemas
- [x] 계획 승인
- [x] config + pricing(tier, None 처리)
- [x] LLMClient(sync) + FakeLLMClient
- [x] prompts (StrictUndefined, lint, hash)
- [x] schemas (with_reasoning 순서, to_api_schema)
- [x] `pytest -q tests/unit` 통과 + `ruff check .`
- [x] 커밋, STATE/HISTORY

## Phase 2 — tools, pipeline, Context 배치 (2a / 2b로 분할)
- [x] 계획 승인
- [x] 2a: ToolRegistry(스키마 생성·순서 고정·예외 처리)
- [x] 2a: 요청 조립(블록 순서·cache_control·fewshot/rubric/cot/context/reminder variant)
- [x] 2a: LLMStep(검증 재시도·prompt_json·trace)
- [x] 2b: ToolStep(tool loop, facts는 tool_result 원본)
- [x] 2b: Chain(stop_if, ChainResult, 캐시 경고 warm-up 조건)
- [x] 2b: count_tokens 래퍼 + 정적 prefix 길이 측정
- [x] 2b: Fake 통합 테스트(toy_domain) 통과 + ruff
- [x] 커밋, STATE/HISTORY

## Phase 3 — state, service, api
- [x] 계획 승인
- [x] RequestState + SQLite
- [x] AnalyzeService, FastAPI 엔드포인트
- [x] analyze → need_info → supplement → ok 흐름 테스트 통과
- [x] 커밋, STATE/HISTORY

## Phase 4 — eval (dataset·graders·failures·runner·metrics·runlog·report)
- [x] 계획 승인
- [x] dataset, graders(+단위 테스트), failures (4a)
- [x] runner(to_thread+semaphore, warm-up), metrics, runlog(1-변수 그룹 검사) (4b)
- [x] report(CSV + xlsx 4시트: History·PerCase·Failures·ModelCompare) (4c)
- [x] toy 10건 Fake run → runs/, history.csv, xlsx 생성 (4c)
- [x] 1-변수 그룹 검사 테스트 통과 (models 3개 동시 변경 허용)
- [x] 커밋, STATE/HISTORY

## Phase 5 — CLI + 주제 repo 1개
- [x] 계획 승인 (사용자 지시로 계획 승인 절차 생략)
- [x] CLI 엔트리포인트(triage-eval, triage-serve)
- [x] 주제 repo 1개 (도메인 체인·app.py·cases·Run-01) — `../game-report-triage`. cases 120건은 label_status: unreviewed(사람 검수 대기)
- [x] Fake 모드 `triage-eval run` · `triage-serve` · streamlit 동작 — 실제 서버·브라우저로 확인
- [x] 커밋, STATE/HISTORY

## Phase 6 — live smoke, README
- [ ] 계획 승인
- [ ] live 테스트 작성, README(캐시 최소 길이·pricing 출처 기록)
- [ ] 사용자가 키 넣고 `pytest -m live` 실행 → cache read > 0 확인
- [ ] 사용자 승인 후 `v0.1.0` 태그

## 습관 체크 (매 세션)
- [ ] 시작: STATE '다음 할 일'부터 이어가기
- [ ] Plan mode로 계획 먼저
- [ ] 완료 기준 명령 실제 실행, 출력 보고
- [ ] 같은 수정 2번 실패 → 멈추고 원인 분석
- [ ] 종료 전: STATE 갱신 + HISTORY 추가
- [ ] 컨텍스트가 길어지면 /clear 후 STATE부터 재시작
