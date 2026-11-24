# STATE

## 지금 하는 일
- 없음. client.py sync 전용 정리 완료(41 passed, ruff 통과)

## 다음 할 일
- Phase 2 (Plan mode로 계획 먼저). count_tokens 래퍼는 여기서 Step과 함께 추가: tools, pipeline(LLMStep/ToolStep/Chain, facts는 tool_result 원본으로 생성, stop_if 위치는 주제 repo), Context 배치. 완료: Fake 통합 테스트
- Phase 3: state, service, api(analyze/supplement/get만), triage-serve 127.0.0.1. 완료: TestClient 흐름
- Phase 4: eval(dataset·graders·failures·runner·metrics·runlog·report). runner는 to_thread+semaphore, warm-up 1건 먼저. 1-변수는 그룹 단위. xlsx 4시트. 완료: toy 10건 Fake run
- Phase 5: CLI + 주제 repo 1개(체인·app.py·cases·Run-01). 완료: Fake 모드 run·serve·streamlit
- Phase 6: live 테스트, README(정적 prefix 길이·캐시 최소 길이·pricing 출처), `v0.1.0` 태그(승인 후)
- 제외(v0.2): async, generate, template·triage-init, core web, GET /requests, --resume, Task_/Summary_ 시트, tag별 분해

## 막힌 점
- 없음
- 미검증: 모델별 effort 지원 범위, 캐시 최소 토큰 길이, API JSON Schema 키워드 범위, format+tools 동시 사용 가능 여부, pricing 공식값, Edit/Write 시 hook 자동 실행
- SPEC 잔여 표현: §1의 triage-init 언급 (v0.2, 확인 대기)

## 실행 방법
- python: `C:\simhwa\triage\.venv\Scripts\python.exe` (3.14.10), 항상 `-m pip` / `-m pytest` / `-m ruff`
- 설치: `python -m pip install -e ".[dev]"`
- 테스트: `python -m pytest -q` (41 passed) / 린트: `python -m ruff check .` / 포맷: `python -m ruff format .`
- 문서: `docs/OVERVIEW.md`(인계 요약, SPEC 축소 반영 전), `docs/CHECKLIST.md`(체크는 근거 보고 후 사용자 승인으로)
