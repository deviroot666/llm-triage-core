# CHECKLIST — llm-triage-core

> 진행하면서 `[x]`로 바꾼다. 상세 기준은 SPEC §0(필수 조건), §12(Phase)가 기준.
> 매 Phase 공통 흐름: 계획(Plan) → 승인 → 작게 구현 → 명령 실행·출력 확인 → 커밋 → STATE/HISTORY 갱신

## 공통 필수 조건 (과제) — 충족 시 체크
- [ ] System·User Prompt 분리 (Phase 1~2)
- [ ] 주요 파라미터 설정: max_tokens / stop_sequences / effort (Phase 1)
- [ ] Markdown 프롬프트 템플릿 + 섹션 lint (Phase 1)
- [ ] Few-shot (Phase 2)
- [ ] Decomposition, Prompt Chaining (Phase 2)
- [ ] CoT (Phase 1 스키마 / Phase 2 variant)
- [ ] Rubric (Phase 2)
- [ ] 정보 부족 시 답변 불가 처리 (Phase 1 스키마 / Phase 2 stop_if)
- [ ] Structured Outputs (JSON Schema) (Phase 1~2)
- [ ] Function calling (Phase 2)
- [ ] Context 선별·위치 배치 (Phase 2)
- [ ] 상태 관리 (Phase 3)
- [ ] Prefix cache 고려 배치 + 캐시 토큰 로깅 (Phase 2)
- [ ] 여러 LLM 태스크 조합 (Phase 2)
- [ ] 입력·정답 평가셋과 지표 (Phase 4)
- [ ] Python 자동 채점, CSV·Excel (Phase 4)
- [ ] 품질·응답시간·비용 비교 (Phase 4)
- [ ] Baseline 후 한 변수씩 개선 (Phase 4)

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
- [ ] 계획 승인
- [ ] config + pricing(tier, None 처리)
- [ ] LLMClient + FakeLLMClient
- [ ] prompts (StrictUndefined, lint, hash)
- [ ] schemas (with_reasoning 순서, to_api_schema)
- [ ] `pytest -q tests/unit` 통과 + `ruff check .`
- [ ] 커밋, STATE/HISTORY

## Phase 2 — tools, pipeline, Context 배치
- [ ] 계획 승인
- [ ] ToolRegistry, tool loop
- [ ] LLMStep / ToolStep / Chain
- [ ] 블록 순서 · cache_control 위치 · 재시도 · stop_if 테스트
- [ ] Fake 통합 테스트 통과 + ruff
- [ ] 커밋, STATE/HISTORY

## Phase 3 — state, service, api
- [ ] 계획 승인
- [ ] RequestState + SQLite
- [ ] AnalyzeService, FastAPI 엔드포인트
- [ ] analyze → need_info → supplement → ok 흐름 테스트 통과
- [ ] 커밋, STATE/HISTORY

## Phase 4 — eval 전체 + generate
- [ ] 계획 승인
- [ ] dataset, graders(+단위 테스트), failures
- [ ] runner, metrics, runlog(1-변수 검사)
- [ ] report(CSV + xlsx 시트), generate
- [ ] toy 10건 Fake run → runs/, history.csv, xlsx 생성
- [ ] 1-변수 거부 테스트 통과
- [ ] 커밋, STATE/HISTORY

## Phase 5 — web, CLI, template, triage-init
- [ ] 계획 승인
- [ ] web components, CLI 엔트리포인트
- [ ] template, triage-init
- [ ] 생성 폴더에서 Fake 모드 `triage-eval run` · `triage-serve` 동작
- [ ] 커밋, STATE/HISTORY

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
