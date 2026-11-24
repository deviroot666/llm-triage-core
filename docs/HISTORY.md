# HISTORY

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
