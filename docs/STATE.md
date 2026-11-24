# STATE

## 지금 하는 일
- 없음 (Phase 0 완료, 커밋됨)

## 다음 할 일
- SPEC §12 Phase 1: config(pricing 포함), LLMClient+Fake, prompts, schemas
- 시작 전 Plan mode로 계획 → 승인. 구현 전 anthropic SDK 소스로 API 파라미터·모델 ID 확인

## 막힌 점
- 없음
- 확인됨: `/hooks`에 Project PostToolUse(Edit|Write) 표시 (터미널 claude, 사용자 확인)
- 미검증: 실제 Edit/Write 때 claude가 hook을 자동 실행하는지 (스크립트 단독 실행은 확인함)

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` / 린트: `python -m ruff check .`
- hook: `.claude/hooks/ruff_format.py` (venv는 `../.venv` 상대 경로 가정)
- 체크리스트: `docs/CHECKLIST.md` (필수 조건 체크는 근거 보고 후 사용자 승인으로)
