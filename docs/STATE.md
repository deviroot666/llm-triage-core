# STATE

## 지금 하는 일
- 없음 (Phase 1 구현·테스트 완료, 커밋됨)

## 다음 할 일
- SPEC §12 Phase 2: tools(ToolRegistry, tool loop), pipeline(LLMStep/ToolStep/Chain), Context 배치
- 시작 전 Plan mode로 계획 → 승인. 확인 필요: `output_config.format`과 `tools` 동시 사용 가능 여부(확인 전까지 분리), 캐시 최소 길이
- 사용자 검토: CHECKLIST 필수 조건(System·User 분리, 파라미터, Markdown 템플릿, CoT, 답변 불가 스키마, Structured Outputs) 근거 확인 후 체크

## 막힌 점
- 없음
- 미검증: 모델별 effort 지원 범위, 캐시 최소 토큰 길이, API JSON Schema 키워드 범위(`schemas.py` UNVERIFIED 주석), Edit/Write 시 hook 자동 실행

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` (43 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 문서: `docs/OVERVIEW.md`(인계 요약), `docs/CHECKLIST.md`(체크는 근거 보고 후 사용자 승인으로)
