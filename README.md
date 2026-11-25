# llm-triage-core

주제별 LLM triage 서비스 repo들이 공통으로 쓰는 Python 패키지 `triage_core`.
설계 기준은 [docs/SPEC.md](docs/SPEC.md), 진행 상태는 [docs/STATE.md](docs/STATE.md).
첫 주제 repo: [`game-report-triage`](../game-report-triage).

## 구성

접수 → 분류·추출(Structured Outputs) → 조회(Function calling) → 스코어링을 `Chain`으로 잇고, 상태 저장·FastAPI 백엔드·평가(채점·실패 분류·Run 기록·CSV/Excel 리포트)를 제공한다. 도메인(게임·커머스 등) 로직은 넣지 않고, 주제 repo가 `triage.yaml`로 연결한다.

## 설치

```powershell
# 개발
pip install -e ".[dev]"

# 주제 repo에서 core를 git 태그로 고정해서 설치 (태그는 사용자 승인 후 생성)
pip install "llm-triage-core @ git+https://github.com/<GITHUB_USER>/llm-triage-core.git@v0.1.0"
```

private repo면 pip의 git 설치에 GitHub 인증(토큰 또는 SSH)이 필요하다. 한 주제의 eval이 진행되는 동안에는 core 태그를 바꾸지 않는다(결과 재현성).

## 백엔드, API 키, Fake 모드

- **기본 백엔드는 Claude Code 헤드리스 모드(`claude -p`)**다. API 키 없이 `claude`에 로그인된 상태면 바로 동작한다(아래 절). Messages API는 `TRIAGE_LLM_BACKEND=api`로 고를 때만 쓰며, 그때는 환경변수 또는 `.env`의 **`ANTHROPIC_API_KEY`**가 필요하다.
- API 백엔드에서 쓰는 키다. 이 키는 Claude 앱·Claude Code에 로그인한 계정과 별개이며, 어느 계정의 키를 넣느냐가 API 청구 대상을 정한다. `.env`는 커밋하지 않는다(`.env.example` 참고).
- `ANTHROPIC_BASE_URL`이 환경에 있으면 SDK가 그 주소로 보낸다. 기본 주소(`https://api.anthropic.com`)인지 확인하고 쓴다.
- `TRIAGE_FAKE_LLM=1`이면 API 없이 동작한다. core의 Fake 응답은 스키마 stub이라 점수는 의미 없고 배선 확인용이다.

## Claude Code CLI 백엔드 (기본, API 키 없이 구독 로그인)

기본 경로다. `claude` CLI(Claude Code)로 로그인된 상태여야 한다. 환경변수를 따로 설정할 필요가 없다(`TRIAGE_LLM_BACKEND=claude-cli`와 같다).

```powershell
triage-eval run configs/runs/Run-01.yaml --limit 5
```

- API 키가 환경에 있어도 이 경로는 **키를 쓰지 않는다**(자식 프로세스에서 제거). 사용량은 구독 한도에서 차감된다.
- 한계와 동작은 [SPEC §3.1](docs/SPEC.md)을 본다. 요약: `cache_control`·`effort` 지정 불가, tool 호출은 JSON으로 흉내, 모델의 사고 토큰이 출력에 포함, 비용은 정가 환산값(실제 청구 아님), 호출당 수 초.
- Run 기록에 `llm_backend: claude-cli`가 남고, 다른 백엔드의 Run과는 비교할 수 없다(parent가 다르면 거부).
- 실제 CLI 스모크 테스트: `$env:TRIAGE_LLM_BACKEND="claude-cli"; pytest -m live tests/live/test_live_cli.py`

## CLI

현재 디렉터리의 `triage.yaml` 기준. 계약은 SPEC §5.10.

```powershell
triage-eval run configs/runs/Run-02.yaml [--allow-multi] [--limit N] [--allow-unreviewed]
triage-eval report [--runs Run-01,Run-02]    # reports/history.csv + eval_results.xlsx
triage-serve [--port 8000]                   # FastAPI, 127.0.0.1 (인증 없음, 로컬 전용)
```

`triage-eval run`은 Run 설정이 parent와 **변수 그룹 1개**만 다른지 검사하고(`--allow-multi`로만 예외), parent와 평가셋 해시가 다르면 비교를 거부한다.

## 테스트

```powershell
python -m pytest -q          # 기본: API 호출 없음 (live 제외)
python -m pytest -m live     # 실제 API 호출 (직접 실행, 키 필요)
python -m ruff check .
```

`live` 테스트(`tests/live/`)는 키가 없거나 Fake 모드면 skip된다. 다음을 확인한다: Haiku 호출·사용량·비용, `output_config.format`이 변환된 스키마(정수 enum·중첩·nullable)를 받는지, `count_tokens`, 같은 정적 prefix를 두 번 보냈을 때 두 번째 호출의 `cache_read_input_tokens > 0`. 비용은 Haiku 기준 몇 센트 이하로 예상한다(추정).

## 프롬프트 캐시

메시지는 정적 prefix(tools → system → rubric → few-shot) 뒤에 동적 입력이 오도록 고정하고, 정적 블록 끝에 `cache_control`(ephemeral)을 단다.

- 최소 캐시 길이: **512 tokens**(Claude Haiku 5.5, Sonnet 5.5), 기본 TTL 5분. 출처: [Prompt caching 공식 문서](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) "Cache limitations"(2026-11-24 확인, 문서 일부만 읽음).
- 그보다 짧으면 **오류 없이 캐시되지 않는다**(`cache_creation`·`cache_read` 토큰이 0). 캐시 항목은 첫 응답이 시작된 뒤에야 읽을 수 있어, 러너는 첫 케이스를 먼저 단독 실행(warm-up)하고 나머지를 병렬로 돌린다.
- Step별 정적 prefix 길이는 주제 repo에서 잰다(예: game의 `scripts/measure_prefix.py`). 키가 없을 때의 값은 글자 수 기반 **추정**이다.
- 캐시 경고는 warm-up 이후 호출에서 read가 0이고 prefix가 최소 길이 이상일 때만 낸다.

## 가격

`src/triage_core/defaults/pricing.yaml`(USD / 1M tokens)은 강의자료 값이며, 2026-11-24에 [공식 Pricing 페이지](https://platform.claude.com/docs/en/about-claude/pricing)의 검색 결과 요약과 같은 값임을 확인했다(페이지 전체를 읽은 것은 아님). 주제 repo의 `pricing.yaml`이 우선한다. 단가가 없는 모델의 비용은 0이 아니라 `None`이다.

## 알려진 한계

- 실제 API로 검증한 것이 없다(Fake로만 검증). 미검증 항목은 STATE의 "막힌 점" 참고: 모델별 `effort` 지원, 정수 enum을 포함한 JSON Schema 범위, `count_tokens` 정확도, 실제 병렬·캐시 동작.
- v0.2로 미룬 것: async client, `triage-eval gen`, `triage-init`, `GET /requests` 목록, `--resume`, 인증.
