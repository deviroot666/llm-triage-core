# llm-triage-core

주제별 LLM triage 서비스 repo들이 공통으로 쓰는 Python 패키지 `triage_core`.
설계 기준은 [docs/SPEC.md](docs/SPEC.md), 진행 상태는 [docs/STATE.md](docs/STATE.md).

## 설치 (개발)

```powershell
pip install -e ".[dev]"
```

## 테스트

```powershell
pytest -q          # 기본: API 호출 없음
pytest -m live     # 실제 API 호출 (직접 실행)
```

`.env`에 `ANTHROPIC_API_KEY`를 넣거나, `TRIAGE_FAKE_LLM=1`로 Fake 모드를 쓴다 (`.env.example` 참고).
