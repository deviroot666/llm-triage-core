# SPEC — `llm-triage-core` (공통 구조) v0.1

> 이 문서가 단일 기준(source of truth)이다. 다르게 구현해야 할 이유가 생기면 구현 전에 사용자에게 보고하고 승인받는다.
> 근거 자료: 1주차 강의자료 「LLM API와 AI 서비스」(이하 "강의"). 강의와 공식 docs가 다르면 공식 docs를 따르고 보고한다.

---

## 0. 목표

과제: 4개 주제(게임 운영 / 개발팀 업무 / 커머스 운영 / 행사 운영) 중 선택해
**접수 → 분류·추출·스코어링 → Function calling 조회 → 결과 화면** 서비스와 평가 체계를 만든다.

- 주제마다 별도 GitHub repo. 공통 로직은 이 repo를 Python 패키지로 만들어 각 주제 repo에 **git 태그 고정 pip 설치**로 주입한다.
- core에는 도메인(게임 등) 로직을 넣지 않는다.
- 마감 이틀 → §11 v0.1 범위만 구현. 과설계 금지.

### 강의 필수 조건 → 구현 위치

| 필수 조건 (강의 "공통 필수 조건") | core 담당                                                                    | 주제 repo 담당            |
| --------------------------------- | ---------------------------------------------------------------------------- | ------------------------- |
| System·User Prompt 분리           | `Step`이 system 블록 / user 메시지 분리                                      | 내용                      |
| 주요 파라미터 설정                | Run config `params` (`max_tokens`, `stop_sequences`, `output_config.effort`) | 값                        |
| Markdown 프롬프트 템플릿          | `PromptTemplate` + 섹션 lint                                                 | `.md` 파일                |
| Few-shot                          | `fewshot` 블록, 개수 variant(0/3)                                            | 예시(정상·복합·누락 사례) |
| Decomposition, Prompt Chaining    | `Chain` (Step 순차, ctx 전달)                                                | 체인 구성                 |
| CoT                               | `cot` variant → 스키마 앞쪽 `reasoning` 필드                                 | —                         |
| Rubric                            | `rubric` variant (파일 버전 선택)                                            | rubric `.md`              |
| 정보 부족 시 답변 불가            | `answer_status`(ready/need_info/unsupported) + `stop_if` + null 규칙         | 판정 기준                 |
| Structured Outputs (JSON Schema)  | `output_config.format` 네이티브 (기본)                                       | pydantic 모델             |
| Function calling                  | `ToolStep` + `ToolRegistry`                                                  | 조회 함수                 |
| Context 선별·위치 배치·상태 관리  | `context_selector`, 블록 순서 고정, `RequestState` 저장소                    | selector                  |
| Prefix cache 고려 배치            | 정적 블록 끝 `cache_control`, 캐시 토큰 로깅                                 | 정적/동적 구분            |
| 여러 LLM 태스크 조합              | `Chain`                                                                      | —                         |
| 입력·정답 평가셋과 지표           | `eval/dataset.py`, `eval_spec.yaml` 태스크별 지표                            | 정답 라벨                 |
| Python 자동 채점, CSV·Excel       | `graders`, `report` (CSV + xlsx)                                             | —                         |
| 품질·응답시간·비용 비교           | metrics, ModelCompare 시트                                                   | —                         |
| Baseline 후 한 변수씩 개선        | `runlog` 1-변수 검사                                                         | Run 계획                  |

---

## 1. Repo 전략

```
<GITHUB_USER>/llm-triage-core         # 공통 패키지 (이 repo)
<GITHUB_USER>/game-report-triage      # 게임 운영
<GITHUB_USER>/bug-issue-linker        # 개발팀 업무 (선택)
<GITHUB_USER>/commerce-cs-triage      # 커머스 운영 (선택)
<GITHUB_USER>/event-proposal-checker  # 행사 운영 (선택)
```

- 제출용: `llm-triage-core @ git+https://github.com/<GITHUB_USER>/llm-triage-core.git@v0.1.0`
- 로컬 개발: `pip install -e ../llm-triage-core`
- core 수정 시 태그 상향(`v0.1.1`). 한 주제의 eval 진행 중에는 core 태그를 바꾸지 않는다(결과 재현성).
- private repo면 pip git 설치에 GitHub 인증 필요 → README 명시.
- 새 주제 repo: `triage-init <dir> --name <repo>` (§9).

---

## 2. 기술 스택

- Python 3.13 이상 (사용자 로컬: 3.14.10), Windows 11 → `pathlib`, `encoding="utf-8"` 명시
- 의존성: `anthropic`, `pydantic>=2`, `jinja2`, `pyyaml`, `openpyxl`, `fastapi`, `uvicorn`, `httpx`, `streamlit`, `python-dotenv`
- 개발: `pytest`, `ruff`
- 버전은 설치 시점 최신 안정판, `pyproject.toml`에 하한만
- `src/` 레이아웃, 패키지명 `triage_core`
- 비밀값: `.env`의 `ANTHROPIC_API_KEY`(`TRIAGE_LLM_BACKEND=api`일 때만 필요). `.env` 커밋 금지, `.env.example`만 커밋

---

## 3. Claude API 사용 규칙 (강의 기준, 구현 전 SDK로 재확인)

| 항목                    | 규칙                                                                                                         |
| ----------------------- | ------------------------------------------------------------------------------------------------------------ |
| `temperature`           | **사용하지 않는다.** 강의 기준 삭제된 파라미터. → 출력이 비결정적이므로 eval에 `repeats`로 노이즈 측정(§7.4) |
| `max_tokens`            | Step별 설정. 실제 길이는 `usage`로 기록                                                                      |
| `stop_sequences`        | 선택. Step 설정에서 지정 가능                                                                                |
| `output_config.effort`  | 선택 파라미터. 지원 값은 모델별로 다름 → 미지원 모델이면 전송하지 않음                                       |
| `output_config.format`  | `{"type":"json_schema","schema":...}` — Structured Outputs 기본 방식                                         |
| `tools` / `tool_choice` | `ToolStep`에서만 사용                                                                                        |
| `stream`                | v0.1 미사용                                                                                                  |
| `cache_control`         | 정적 prefix 끝에 `{"type":"ephemeral"}` (TTL 5분). 모델별 최소 길이는 공식 docs 확인 후 README에 기록        |

- 모델 ID는 `models.yaml` 별칭으로만 참조: `haiku: claude-haiku-5-5`, `sonnet: claude-sonnet-5-5`
- 지원 JSON Schema 범위(예: `additionalProperties`, 제약 키워드)는 SDK/공식 docs 확인 → pydantic 스키마를 변환하는 `to_api_schema()`에서 처리
- `output_config.format`과 `tools`를 한 호출에 같이 쓸 수 있는지는 확인 전까지 **같이 쓰지 않는다** (§5.7 Step 분리 구조로 회피)
- 확인하지 못한 항목은 코드에 `# UNVERIFIED:` 주석 + 사용자 보고

### 3.1 LLM 백엔드 (3종)

> 개정(2026-11-25, 사용자 요청): **기본 백엔드를 Claude Code CLI(헤드리스 `claude -p`)로 변경**했다. Messages API는 `TRIAGE_LLM_BACKEND=api`로 명시할 때만 쓰고 그때만 `ANTHROPIC_API_KEY`가 필요하다.

`create_client(settings)`가 환경변수로 고른다. 모두 같은 `create()` 계약(`LLMResult`)을 따른다.

| 백엔드          | 선택                            | 인증                   | 비고                                                       |
| --------------- | ------------------------------- | ---------------------- | ---------------------------------------------------------- |
| Claude Code CLI | **기본** (`TRIAGE_LLM_BACKEND=claude-cli`) | 구독 로그인(키 불필요) | 헤드리스 `claude -p`. 아래 한계 참고 |
| Messages API    | `TRIAGE_LLM_BACKEND=api`        | `ANTHROPIC_API_KEY`    | `cache_control`·`effort`·네이티브 tool_use 사용. 정식 경로 |
| Fake            | `TRIAGE_FAKE_LLM=1`             | 없음                   | 항상 우선. 스키마 stub                                     |

`claude-cli` 백엔드(`llm/cli_client.py`)는 요청마다 `claude -p`를 빈 작업 폴더에서 `--safe-mode`·`--tools ""`로 실행한다.

- 구조화 출력은 `--json-schema`의 `structured_output`, 시스템 프롬프트는 `--system-prompt-file`, 사용자 메시지는 stdin으로 넘긴다. `--bare`는 API 키만 받으므로 쓰지 않는다.
- **tool 호출은 흉내**: 모델이 `{tool_calls, final_text}` JSON을 답하면 클라이언트가 `tool_use` 블록으로 바꾸고, 도구 실행·결과 전달은 앱(ToolStep)이 그대로 한다. `tools`와 `output_format`을 한 호출에 같이 쓰지 않는 규칙(§3)은 동일.
- **할 수 없는 것**: `cache_control` 위치 지정(CLI가 자체 캐시를 쓰고 기본 프롬프트 약 1k tokens를 더함), `stop_sequences`, 토큰 정확 계수(`count_tokens`는 글자 수 추정). 모델이 구조화 출력 전에 **사고(thinking) 토큰**을 쓰고(약 500~900) 끌 수 없어서, 출력 상한은 `max_tokens + 3000`으로 전달한다.
- `cost_usd`는 보고된 토큰의 **API 정가 환산값**(실제 청구 아님). 한도를 넘으면 `CliUsageLimitError`, 출력 상한 초과는 `stop_reason="max_tokens"`(재시도 없음).
- 자식 프로세스 환경에서 `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN`을 **제거**해, 키가 설정돼 있어도 이 경로로는 과금되지 않는다.
- Run 기록(`config.yaml`)에 `llm_backend`를 남기고, **parent와 백엔드가 다르면 Run을 거부**한다(CLI는 기본 프롬프트·사고가 달라 비교 불가). History 시트에 "백엔드" 열이 있다.

---

## 4. 디렉터리 구조

```
llm-triage-core/
├─ CLAUDE.md
├─ .claude/settings.json          # hooks·permissions (Phase 0)
├─ docs/{SPEC.md, STATE.md, HISTORY.md}
├─ pyproject.toml  README.md  .env.example  .gitignore
├─ src/triage_core/
│  ├─ config.py                   # Settings, models.yaml, pricing.yaml
│  ├─ llm/client.py               # LLMClient(sync) + FakeLLMClient
│  ├─ prompts.py                  # PromptTemplate, 섹션 lint
│  ├─ schemas.py                  # BaseExtraction, with_reasoning, to_api_schema
│  ├─ tools.py                    # ToolRegistry, tool loop
│  ├─ pipeline.py                 # LLMStep, ToolStep, Chain, ChainResult, StepTrace
│  ├─ state.py                    # RequestState + SQLite 저장소
│  ├─ service.py                  # AnalyzeService (백엔드 로직)
│  ├─ api.py                      # FastAPI 앱 팩토리
│  ├─ project.py                  # triage.yaml 로딩
│  ├─ eval/{dataset,graders,failures,runner,metrics,runlog,report}.py
│  ├─ cli.py
├─ examples/toy_domain/
└─ tests/
```

---

## 5. 핵심 모듈

### 5.1 `config.py`

- `.env` 로딩, 키 없으면 명확한 에러 (Fake 모드 제외)
- `models.yaml` (주제 repo 루트 우선, 없으면 core 기본)
- `pricing.yaml` — USD / 1M tokens. **강의자료 기준값**으로 기본 파일 생성 (공식 pricing으로 재확인 권장, README에 출처·날짜 명시):
  ```yaml
  # source: 1주차 강의자료 (2026-11). Cache write = TTL 5분 기준
  claude-sonnet-5-5:
    tiers:
      [
        {
          max_prompt_tokens: null,
          input: 2.00,
          output: 10.00,
          cache_write: 2.50,
          cache_read: 0.10,
        },
      ]
  claude-haiku-5-5:
    tiers:
      - {
          max_prompt_tokens: 100000,
          input: 0.10,
          output: 0.50,
          cache_write: 0.125,
          cache_read: 0.01,
        }
      - {
          max_prompt_tokens: null,
          input: 0.50,
          output: 2.50,
          cache_write: 0.625,
          cache_read: 0.05,
        }
  ```
- 비용 계산: 프롬프트 총 토큰(input + cache_write + cache_read)으로 tier 선택 → 4종 토큰 × 단가 합산. 모델이 pricing에 없으면 `None` (0 금지)

### 5.2 `llm/client.py`

- `create(model, system_blocks, messages, *, tools=None, tool_choice=None, output_format=None, params) -> LLMResult` (sync 전용. 병렬은 runner가 담당, §7.7)
- `LLMResult`: `content_blocks`, `text`, `parsed_json`(format 사용 시), `stop_reason`, `usage`(input / output / cache_creation_input / cache_read_input), `latency_ms`, `cost_usd`, `model`, `retries`
- 재시도: 429/529/네트워크 오류 지수 백오프 최대 4회
- `stop_reason`이 정상 종료가 아니면(`max_tokens`, 거절 등) 결과에 표시 — 강의: "거절·중단·내용 오류는 별도 처리"
- `FakeLLMClient`: 스크립트된 응답 반환. 환경변수 `TRIAGE_FAKE_LLM=1`이면 전역 사용

### 5.3 `prompts.py` — Markdown 템플릿

- Jinja2, `StrictUndefined`. 렌더 결과 sha256 앞 12자 = prompt hash (로그 기록)
- 표준 섹션 (강의 템플릿): `# Task`, `# Context`, `# Constraints`, `# Input`, `# Output format`, `# Success criteria`
  - 정적(system): Task, Context, Constraints, Output format, Success criteria, (Rubric), (Examples)
  - 동적(user): Input
- `lint_prompt(step)`: 정적+동적 합쳐 표준 섹션 누락 시 경고. 테스트에서 실행

### 5.4 `schemas.py`

- `BaseExtraction`:
  - `answer_status: Literal["ready", "need_info", "unsupported"]`
  - `missing_fields: list[str]`
  - `follow_up_questions: list[str]` — 추가로 필요한 정보를 질문 형태로 (강의 "정보 부족을 다루는 프롬프트")
  - 규칙: 원문에 없는 값은 `null`. 추측 금지
- `with_reasoning(model_cls)`: 맨 앞에 `reasoning: str` 추가 (CoT). 생성된 JSON Schema에서 순서 유지 테스트
- `to_api_schema(model_cls) -> dict`: pydantic → API 지원 JSON Schema 변환(§3)

### 5.5 `tools.py`

- `@registry.tool(description=...)`: type hint + docstring → tool 정의 자동 생성. 지원 타입: str/int/float/bool/list/Optional/Literal
- tool 목록은 등록 순서로 고정 (prefix cache 유지)
- 함수 예외 → `is_error: true` tool_result로 모델에 전달 + trace 기록
- 조회 결과가 없으면 예외가 아니라 `{"found": false}` 반환 규칙 (모델이 "없음"을 사실로 다루게)

### 5.6 Context 배치 규칙 (강의 4장)

요청 1회의 메시지 구성 순서 고정:

```
[tools 정의]                         ← 정적 (ToolStep만)
[system] Task·Context·Constraints·Output format·Success criteria
[system] Rubric (variant)
[system] Examples (few-shot)      ← 여기 끝에 cache_control
[user]   # 확정 상태      (이전 Step 결과 중 selector가 고른 것)
         # 조회 사실      (tool 결과, 출처 tool명 표시)
         # Input          (현재 입력 — 맨 끝 근처)
         # Reminder       (선택 variant: 핵심 규칙 1~3줄 재강조 — 끝에 둠)
```

- 동적 값(입력, 조회 결과, 시각, request_id)은 절대 system에 넣지 않는다
- "중간에 놓인 근거는 놓치기 쉽다" → 가장 중요한 규칙은 system 앞부분, 현재 입력은 끝
- 캐시 hit 확인: 응답 usage의 cache_creation_input_tokens/cache_read_input_tokens 기록.
  - 정적 prefix 길이: Phase 2에서 Step과 함께 count_tokens로 Step별 측정해 README에 기록. 모델별 최소 캐시 길이 미달이면 "캐시 미적용"으로 표시 (# UNVERIFIED: 최소 길이)
  - 경고 조건: warm-up(§7.7) 이후 호출에서 read가 0이면 경고. warm-up 이전·최소 길이 미달 Step은 경고 제외

### 5.7 `pipeline.py`

Step 두 종류로 분리 (Structured Outputs와 Function calling을 한 호출에 섞지 않음):

```python
@dataclass
class LLMStep:            # 분류·추출·스코어링: output_config.format 사용
    name: str
    model: str                         # 별칭
    system: list[Path]                 # 정적 블록 (순서대로)
    rubric: dict[str, Path] | None     # variant명 → 파일
    fewshot: Path | None               # 예시 파일. 예시를 `---` 줄로 구분, 앞에서 N개 사용 (0이면 제외)
    reminder: Path | None              # run_vars.reminder가 켜질 때만 user 끝에 `# Reminder`로 추가
    user_template: Path
    output_model: type[BaseModel]
    context_selector: Callable[[dict, dict], dict] | None = None  # (ctx, run_vars) → 템플릿 변수. 예약 키 `confirmed`(확정 상태), `facts`(조회 사실)는 해당 섹션으로, 나머지는 user 템플릿 변수로 쓴다 (run_vars.context=selected일 때만. full이면 이전 ctx 전체)
    max_tokens: int = 1024
    structured_mode: Literal["native", "prompt_json"] = "native"

@dataclass
class ToolStep:           # Function calling: 모델이 tool 선택 → 앱 실행 → 결과 반환 루프
    name: str
    model: str
    system: list[Path]
    user_template: Path
    tools: ToolRegistry
    max_tool_rounds: int = 3
    context_selector: ... = None
    # 출력: ctx[name] = {"calls": [{tool, args, result, is_error}], "facts": [...]}
    # facts는 앱이 tool_result 원본에서 생성한다 (tool명·args·result). 모델 텍스트로 facts를 만들지 않는다

class Chain:
    steps: list[LLMStep | ToolStep]
    stop_if: Callable[[dict], str | None] | None   # 각 Step 후 호출, 사유 반환 시 중단
    def run(client, inputs, run_vars, params=None, *, warm=False, initial_ctx=None) -> ChainResult  # state는 Phase 3에서 service가 initial_ctx로 주입
```

- `stop_if(ctx)`가 반환한 사유가 `need_info`/`unsupported`면 그대로 ChainResult.status가 되고, 그 외 사유는 `error`. Step 실패는 stop_reason `schema_error`/`step_error`, API 예외는 `api_error`
- ToolStep에서 `is_error`인 tool 결과는 `calls`에만 남기고 `facts`에는 넣지 않는다
- `stop_if` 위치는 주제 repo가 결정. 조회로 누락값을 채울 수 있는 도메인이면 lookup Step 이후에 판정한다
- `structured_mode="prompt_json"`: format 없이 프롬프트로 JSON 요청 → 앱에서 파싱 (강의 "Prompt JSON vs Structured Outputs" 비교 Run용)
- pydantic 검증 실패 → 에러를 붙여 1회 재요청 → 그래도 실패면 `schema_valid=False`, Step 실패
- `run_vars` (Run config `prompt_variant`): `fewshot`(0 또는 N), `cot`, `rubric`, `context`(`full`/`selected`), `reminder`, `structured_mode`
- `ChainResult`: `request_id`, `status`(`ok`/`need_info`/`unsupported`/`error`), `stop_reason`, `ctx`, `traces`, 합계 latency/cost/tokens
- `StepTrace`: step, model, prompt hash, 렌더된 user 입력, tool calls, parsed, `schema_valid`, `stop_reason`, usage, latency, cost, retries, error

### 5.8 `state.py` — 상태 관리 (강의 "상태를 따로 저장")

- `RequestState`: `request_id`, `created_at`, `original_input`, `confirmed`(확정 필드 dict), `missing_fields`, `facts`(조회 사실), `attempts`(각 실행의 ChainResult 요약), `status`
- SQLite 저장소(`state.db`, gitignore). 원본 이력은 서버에 보관, 다음 호출에는 **확정 상태 + 관련 조회 사실 + 새 입력만** 전송
- 재분석: 사용자가 누락 정보(예: 게임 ID)를 추가 → 기존 state에 병합 → 체인 재실행

### 5.9 `service.py` + `api.py` — 백엔드 (강의 "웹과 모바일이 같은 AI 백엔드")

- `AnalyzeService(chain_factory, state_store, run_vars, client)`: `analyze(input, model_overrides=None) -> ChainResult`, `supplement(request_id, fields, model_overrides=None) -> ChainResult`, `get(request_id)`. 요청별 `model_overrides`(Step명 → 모델 별칭)는 서비스 기본값 위에 병합되어 그 요청에만 적용된다
- API 키·모델 호출·도구 실행은 서버에서만
- FastAPI (`create_app(service, known_models=None)`, 주제 repo용 `create_project_app(project, client=None)`):
  - `POST /analyze` (body: `{input, models?}`) → `{request_id, status, result, traces_summary}`
  - `POST /requests/{request_id}/supplement` (body: `{fields, models?}`)
  - `models`의 별칭이 `known_models`(`models.yaml`)에 없으면 422. 화면의 Step별 모델 토글(§6)이 사용
  - `GET /requests/{request_id}`
- 요청 로그: `logs/requests.jsonl`, 모든 줄에 `request_id`
- triage-serve 기본 바인딩 127.0.0.1 (인증 없음, v0.1은 로컬 전용)

### 5.10 `project.py` — 주제 repo 연결 계약 (`triage.yaml`)

```yaml
name: game-report-triage
chain_factory: domain.chain:build_chain # (run_vars, model_overrides) -> Chain
eval_spec: eval_spec.yaml
dataset: data/cases.jsonl
dataset_version: eval-v1
runs_dir: runs
configs_dir: configs/runs
report_dir: reports
custom_metrics: domain.metrics:compute # (선택) (results: list[dict]) -> dict[str, float]
default_run_vars:
  {
    fewshot: 3,
    cot: true,
    rubric: v1,
    context: selected,
    reminder: false,
    structured_mode: native,
  }
```

---

## 6. 웹 (주제 repo app.py)

v0.1은 core에 web 모듈을 두지 않는다. 아래 화면 요구사항은 주제 repo의 app.py에 직접 구현한다.

- Streamlit 화면은 FastAPI를 `httpx`로 호출 (UI ↔ 백엔드 분리). `BACKEND_URL` 환경변수
- 화면 흐름 (강의): **요청 입력 → 처리 중 → 결과 확인 → (누락 시) ID 추가해 다시 분석**
- 컴포넌트:
  - `render_status(result)`: ok / need_info / unsupported / error 배지
  - `render_claims_vs_facts(result)`: **입력 주장(추출 결과)과 조회 사실(tool 결과)을 나란히 구분 표시** + 일치/불일치 표시
  - `render_need_info(result)`: missing_fields, follow_up_questions, 보충 입력 폼 → supplement 호출
  - `render_traces(result)`: Step별 모델·latency·cost·캐시 토큰·tool 호출·parsed JSON·reasoning (expander)
  - `render_model_toggle()`: Step별 haiku/sonnet 선택

---

## 7. Eval

### 7.1 데이터셋 `data/cases.jsonl`

```json
{
  "id": "G-001",
  "split": "test",
  "tags": ["cheat", "clear"],
  "label_status": "reviewed",
  "input": { "report_text": "...", "reporter_id": "U100" },
  "expected": {
    "status": "ok",
    "extract.category": "cheat",
    "extract.game_id": "M2001",
    "score.priority": "P1",
    "lookup.tools": ["get_match_record", "get_report_history"]
  }
}
```

- `split`: `dev`(튜닝·few-shot 출처) / `test`(보고용). few-shot 예시는 test와 겹치면 안 됨 → `load_cases()`가 fewshot 파일의 입력 문장과 test 입력 중복 검사
- `label_status`: `unreviewed`인 케이스는 test 실행 시 거부 (`--allow-unreviewed`로만)
- `expected.status != "ok"`인 케이스는 status만 채점
- 데이터셋 파일 sha256을 Run마다 기록. parent와 해시가 다르면 비교 거부 (강의: 같은 평가셋으로 비교)

### 7.2 (v0.2로 연기) 평가 데이터 생성

v0.1은 cases.jsonl을 직접 작성(label_status: reviewed)

### 7.3 채점 명세 `eval_spec.yaml` — **태스크별** (과제 제출물 "태스크별 평가 결과")

```yaml
tasks:
  classification:
    primary: category.accuracy
    fields:
      category: { grader: exact, path: extract.category } # 다중 라벨이면 grader: set
  extraction:
    primary: fields.accuracy
    fields:
      game_id: { grader: exact_nullable, path: extract.game_id }
      target_user: { grader: exact_nullable, path: extract.target_user }
      content: { grader: keywords, path: extract.content } # expected: 필수 키워드 목록
  answerability:
    primary: refusal.f1
    fields:
      refusal: { grader: answer_status }
  tool_use:
    primary: tools.recall
    fields:
      tools: { grader: tool_calls, step: lookup }
  scoring:
    primary: priority.within_1
    fields:
      evidence:
        {
          grader: ordinal,
          path: score.evidence_score,
          order: [0, 1, 2],
          tolerance: 0,
        }
      priority: {
          grader: ordinal,
          path: score.priority,
          order: [P4, P3, P2, P1],
          tolerance: 1,
        } # exact도 함께 보고
```

### 7.4 `graders.py` (순수 함수, 단위 테스트 필수)

- `exact`; `exact_nullable`: 기대 null인데 값 생성 시 **hallucination**으로 별도 집계
- `set`: 다중 라벨 exact-set + micro F1
- `keywords`: 기대 키워드 포함 비율
- `ordinal`: exact, within_tolerance, MAE
- `answer_status`: need_info/unsupported를 positive로 precision·recall·F1, 혼동행렬
- `tool_calls`: 기대 tool 집합 대비 precision·recall(micro), 완전 일치율, 평균 tool 호출 수(`avg_tool_calls`. 한 왕복에 tool을 여러 개 부를 수 있어 왕복 수가 아니라 호출 수를 센다)

### 7.5 `failures.py` — 실패 유형 자동 분류 (강의 Baseline STEP 4)

`schema_error`, `step_error`(tool 루프 초과·stop_if의 기타 사유), `wrong_label(expected→pred)`, `hallucinated_field`, `missed_need_info`, `false_need_info`, `missing_tool`, `extra_tool`, `<field>_off_by_n`(서수 필드마다. 예: `priority_off_by_n`, `evidence_off_by_n`), `api_error` — 케이스별 `{type, detail}`로 태깅, Run별 유형 집계 → 다음 Run에서 바꿀 변수를 고르는 근거

### 7.6 Run config `configs/runs/Run-XX.yaml`

```yaml
run_id: Run-02
parent: Run-01
changed: fewshot # 이번에 바꾼 변수 1개
description: "few-shot 0 → 3건 (정상·복합·누락)" # = 리포트 '개선사항' 열
prompt_version: v1
models: { extract: haiku, lookup: haiku, score: sonnet }
params: { max_tokens: { extract: 512, lookup: 512, score: 1024 }, effort: null }
prompt_variant:
  {
    fewshot: 3,
    cot: false,
    rubric: v1,
    context: full,
    reminder: false,
    structured_mode: native,
  }
dataset: { split: test }
concurrency: 8
repeats: 1
```

- parent 대비 변경 그룹이 2개 이상이면 실행 거부 (`--allow-multi`로만 허용, 리포트에 경고).
  변경 그룹 단위: models, params.max_tokens, params.effort, prompt_version, prompt_variant의 각 키, dataset. 같은 그룹 안의 여러 leaf 변경은 1개로 센다 (예: models 3개 Step 동시 변경 = 1)
  비교 제외: `run_id, parent, changed, description, concurrency, repeats`
- 실제 diff를 `changed_actual`로 기록, `changed`와 다르면 경고
- `temperature`가 없으므로 baseline은 `repeats: 2` 이상 권장 → 지표 평균±표준편차. Run 간 차이가 표준편차 이내면 리포트에 "노이즈 범위" 표시

### 7.7 `runner.py`

- `asyncio.to_thread` + semaphore로 sync client 병렬 실행. 케이스 예외는 `status=error`로 기록하고 계속
- warm-up: 병렬 시작 전 첫 케이스 1건을 단독 실행해 Step별 캐시 생성 후 나머지 병렬 실행
- 케이스 완료마다 jsonl append
- `--limit N` 디버그 실행 (리포트에 표시)

### 7.8 `runlog.py` 출력

```
runs/Run-02/
  config.yaml      # 사용 config + changed_actual + 날짜 + core 버전 + git commit + prompt hash + dataset hash
  results.jsonl    # 케이스별 expected / predicted / status / grades / failure_types / traces 요약
  summary.json
```

### 7.9 `metrics.py`

- 태스크별 primary·세부 지표, `schema_valid_rate`, `error_rate`, `hallucination_rate`
- 응답시간: **평균(s)**, p50, p95 (케이스 전체 + Step별)
- 비용: **총비용($)**, 케이스당 평균, Step·모델별
- 캐시: read 토큰 비율
- `repeats>1`이면 평균±표준편차
- 도메인 추가 지표: `triage.yaml`의 `custom_metrics` 함수가 있으면 호출해 summary와 History 시트에 열로 추가 (core는 내용을 모름)

### 7.10 `report.py` → CSV + Excel

- `reports/history.csv` + `reports/eval_results.xlsx`. CSV는 Excel에서 한글이 깨지지 않도록 BOM이 붙은 UTF-8(`utf-8-sig`)로 쓴다

| 시트            | 내용                                                                                                                                |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| History         | **Run ID · 날짜 · 모델 · Prompt 버전 · 태스크별 primary 지표 · 평균 응답(s) · 총비용($) · 개선사항** (강의 표 형식) + parent 대비 Δ |
| PerCase\_<run>  | 케이스별 expected/predicted/pass·fail/실패유형/latency/cost                                                                         |
| Failures\_<run> | 실패 케이스 + reasoning + 실패 유형 집계                                                                                            |
| ModelCompare    | 모델만 바뀐 Run 쌍: 품질·평균 응답·총비용 비교                                                                                      |

- 숫자 셀 유지, % 서식, 첫 행 고정, 열 너비 자동

---

## 8. CLI

```
triage-eval run configs/runs/Run-02.yaml [--allow-multi] [--limit N] [--allow-unreviewed]
triage-eval report [--runs Run-01,Run-02]
triage-serve [--port 8000]          # FastAPI (uvicorn), 127.0.0.1
```

모든 명령은 현재 디렉터리의 `triage.yaml` 기준. `TRIAGE_FAKE_LLM=1`이면 API 호출 없이 동작.

---

## 9. 주제 repo 구조 (v0.1은 수동 생성. template/·triage-init는 v0.2)

```
<repo>/
├─ CLAUDE.md                    # core CLAUDE.md 규칙 + 도메인 TODO
├─ .claude/settings.json
├─ docs/{SPEC.md, STATE.md, HISTORY.md}   # SPEC은 도메인 내용 TODO 골격
├─ README.md  triage.yaml  models.yaml  pricing.yaml  requirements.txt  .env.example  .gitignore
├─ domain/{schemas.py, tools.py, chain.py}
├─ db/seed.py                   # 더미 DB 생성 (.db는 gitignore)
├─ prompts/<step>/{system.md, rubric_v1.md, fewshot.md, user.md}
├─ data/{seeds.jsonl, cases.jsonl}
├─ eval_spec.yaml
├─ configs/runs/Run-01.yaml
├─ runs/  reports/  logs/
└─ app.py                       # Streamlit (components 사용, 백엔드 호출)
```

`system.md`는 §5.3 표준 섹션 헤더 포함.

---

## 10. 테스트 (기본은 API 호출 없음)

- 단위: prompts(StrictUndefined, lint, hash), schemas(with_reasoning 순서, to_api_schema), pricing(tier 선택, None 처리), tools(스키마 생성, 고정 순서, 예외 처리), graders 전체, failures, runlog(1-변수 검사, dataset hash 검사)
- 통합(Fake): toy_domain 체인 — ToolStep 2회 왕복, facts가 tool_result 원본과 일치, 검증 실패 재시도, stop_if need_info 중단, 메시지 블록 순서와 cache_control 위치, supplement 재분석, FastAPI 3개 엔드포인트(TestClient), runner warm-up 순서, 1-변수 그룹 검사(models 3개 동시 변경 허용), eval run → report 생성(4개 시트 확인)
- live(`@pytest.mark.live`, 기본 skip): Haiku 1회 + `output_config.format` 1회 + 같은 prefix 2회 호출로 cache read > 0 확인

---

## 11. 범위

v0.1 필수: §3, §5.1~§5.10, §6(주제 repo app.py), §7(7.2 제외), §8, §10. 주제 repo 1개 실동작.
v0.1 제외(v0.2): async client/arun, eval/generate.py, template/·triage-init, core web 모듈, GET /requests 목록, --resume, Task*/Summary* 시트, tag별 분해, stream, extended thinking, triage-eval diff, DB 추상화, 인증, 모바일 클라이언트.

---

## 12. 작업 단계와 완료 기준

각 Phase: **Plan mode로 계획 → 승인 → 구현 → `pytest -q`와 `ruff check .` 실제 실행 → 출력 보고 → 커밋 → STATE/HISTORY 갱신**

| Phase | 작업                                                                                           | 완료 기준 (명령)                                                                                       |
| ----- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| 0     | repo 초기화, pyproject, .gitignore, .env.example, CLAUDE.md, docs 3종, `.claude/settings.json` | `pip install -e ".[dev]"`, `python -c "import triage_core"`, `/hooks`에 hook 표시                      |
| 1     | config(pricing 포함), LLMClient+Fake, prompts, schemas                                         | `pytest -q tests/unit` 통과                                                                            |
| 2     | tools, pipeline(LLMStep/ToolStep/Chain), Context 배치                                          | Fake 통합 테스트 통과 (블록 순서·cache_control·tool loop·재시도·stop_if)                               |
| 3     | state, service, api                                                                            | TestClient로 analyze → need_info → supplement → ok 흐름 통과                                           |
| 4     | eval (dataset·graders·failures·runner·metrics·runlog·report)                                   | toy 10건 Fake run → `runs/` + `reports/history.csv` + xlsx 4개 시트 생성, 1-변수 그룹 검사 테스트 통과 |
| 5     | CLI + 주제 repo 1개 (도메인 체인·app.py·cases·Run-01)                                          | 주제 repo에서 Fake 모드 `triage-eval run`·`triage-serve`·streamlit 동작                                |
| 6     | live smoke test, README                                                                        | 사용자가 키 넣고 `pytest -m live` 실행해 캐시 hit 확인 → `v0.1.0` 태그 (사용자 승인 후)                |

---

## 13. 하네스 설정 (Phase 0, 강의 부록)

"CLAUDE.md는 부탁, Hooks는 강제" → 반드시 지킬 동작은 `.claude/settings.json`으로 강제한다. 형식은 Claude Code 공식 docs로 확인 후 작성하고 `/hooks`로 검증.

- **PostToolUse** (matcher `Edit|Write`): 수정된 `.py` 파일에 `ruff format` 실행 (Windows에서 동작하는 Python 명령으로)
- **permissions.deny**: `.env` 읽기/수정, `git push --force`
- 상태 파일: `docs/STATE.md`(30줄 이내, 단계마다 덮어쓰기), `docs/HISTORY.md`(작업 끝날 때 맨 위에 추가, @로 가져오지 않음)
- 필요 시 MCP: Context7(최신 SDK 문서 확인용). 그 외 MCP는 추가하지 않는다
