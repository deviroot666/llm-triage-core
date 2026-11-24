# OVERVIEW — llm-triage-core (설계 인계용 요약)

> 상세 기준은 `docs/SPEC.md`. 이 문서는 다른 곳(Claude 채팅 등)에 설계 논의를 넘기기 위한 요약이다.

## 1. 목표
4개 주제(게임 운영 / 개발팀 업무 / 커머스 운영 / 행사 운영) 중 선택해
**접수 → 분류·추출·스코어링 → Function calling 조회 → 결과 화면** 서비스와 평가 체계를 만든다.
- 주제마다 별도 repo. 공통 로직은 이 repo(`triage_core`)를 git 태그 고정 pip 설치로 주입
- core에는 도메인 로직을 넣지 않는다. 마감 이틀 → v0.1 범위만 구현

## 2. 공통 필수 조건 (과제 채점 기준)
- LLM API: System·User Prompt 분리, 주요 파라미터 설정
- Prompt: Markdown 템플릿, Few-shot, Decomposition·Prompt Chaining, CoT·Rubric, 정보 부족 시 답변 불가 처리
- 구조화·도구: Structured Outputs(JSON Schema), Function calling
- 서비스: Context 선별·위치 배치·상태 관리, Prefix cache 고려 배치, 여러 LLM 태스크 조합
- 평가: 입력·정답 평가셋과 지표, Python 자동 채점, CSV·Excel, 품질·응답시간·비용 비교, Baseline 후 한 변수씩 개선

## 3. 핵심 설계 결정
| 영역 | 결정 |
|---|---|
| 파라미터 | `temperature` 미사용(SDK 타입에도 없음). 비결정성은 eval `repeats`로 측정 |
| 구조화 출력 | `output_config.format`(json_schema) 기본. Function calling은 `ToolStep`에서만, 한 호출에 섞지 않음 |
| 파이프라인 | `LLMStep`(분류·추출·스코어링) / `ToolStep`(tool 루프) 분리. `Chain`이 순차 실행, `stop_if`로 중단 |
| 메시지 순서 | tools → system(Task·Context·Constraints·Output format·Success criteria) → Rubric → Few-shot(끝에 `cache_control`) → 확정 상태 → 조회 사실 → Input → Reminder |
| 정보 부족 | `answer_status`(ready/need_info/unsupported), null 규칙, `follow_up_questions` |
| 상태 | `RequestState`를 SQLite 저장. 다음 호출엔 확정 상태 + 조회 사실 + 새 입력만 전송 |
| 백엔드 | FastAPI(analyze / supplement / get / list). Streamlit은 httpx로 호출 |
| 평가 | `cases.jsonl`(dev/test 분리, 라벨 검수 상태), 태스크별 `eval_spec.yaml`, 순수 함수 graders, 실패 유형 자동 분류 |
| 개선 방식 | Run config: parent 대비 바꾼 변수 1개일 때만 실행. 결과는 CSV + xlsx |
| 모델·비용 | `models.yaml` 별칭(haiku, sonnet)만 참조. `pricing.yaml` tier·캐시 토큰 4종 계산, 단가 없으면 `None`(0 금지) |

## 4. 모듈 구조 (`src/triage_core/`)
config · usage · llm/client(+Fake) · prompts · schemas · tools · pipeline · state · service · api · project · eval/{dataset, generate, graders, failures, runner, metrics, runlog, report} · web/components · cli · template/

## 5. Phase 계획
0 초기화 → 1 config·client·prompts·schemas → 2 tools·pipeline·Context 배치 → 3 state·service·api → 4 eval 전체 → 5 web·CLI·template·`triage-init` → 6 live 테스트·README·`v0.1.0` 태그

## 6. 현재 상태 (2026-11-24)
- Phase 0 완료·커밋
- Phase 0 완료·커밋, Phase 1 구현 완료(TDD): config·pricing, schemas, prompts, llm/client(재시도·Fake·async). `pytest -q` 43 passed, `ruff check .` 통과

## 7. 미검증 (공식 docs 확인 필요)
- 모델별 `effort` 지원 범위
- 캐시 최소 토큰 길이
- API가 받는 JSON Schema 키워드 범위 (`to_api_schema`는 보수적으로 변환)
- Edit/Write 시 hook 자동 실행 (`/hooks` 표시는 확인함)

## 8. 환경
Windows 11, Python 3.14.10, venv `C:\simhwa\triage\.venv`. 명령은 이 python의 `-m pip` / `-m pytest` / `-m ruff`.
