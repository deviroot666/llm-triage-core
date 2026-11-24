import json

import pytest
from fastapi.testclient import TestClient
from test_toy_chain import EXTRACT_NEED, EXTRACT_OK, RUN_VARS, SCORE_OK
from toy_domain.chain import build_chain

from triage_core.api import create_app
from triage_core.llm.client import FakeLLMClient
from triage_core.service import AnalyzeService
from triage_core.state import StateStore

INPUT = {"report_text": "Player Zedd used an aimbot.", "reporter_id": "U100"}


@pytest.fixture
def setup(tmp_path, tool_use, final_text):
    script = [
        EXTRACT_NEED,
        EXTRACT_OK,
        tool_use("get_match_record", {"game_id": "M2001"}, "tu_1"),
        final_text("lookups done"),
        SCORE_OK,
    ]
    fake = FakeLLMClient(script)
    service = AnalyzeService(
        build_chain,
        StateStore(tmp_path / "state.db"),
        RUN_VARS,
        fake,
        log_path=tmp_path / "logs" / "requests.jsonl",
    )
    return fake, service, TestClient(create_app(service)), tmp_path


def test_analyze_need_info_supplement_ok_flow(setup):
    fake, service, client, tmp_path = setup

    first = client.post("/analyze", json={"input": INPUT}).json()
    rid = first["request_id"]
    assert first["status"] == "need_info"
    assert first["result"]["follow_up_questions"]
    assert len(fake.calls) == 1

    second = client.post(f"/requests/{rid}/supplement", json={"fields": {"game_id": "M2001"}})
    body = second.json()
    assert body["status"] == "ok" and body["request_id"] == rid
    assert [t["step"] for t in body["traces_summary"]] == ["extract", "lookup", "score"]
    assert body["result"]["ctx"]["score"]["priority"] == "P1"

    state = client.get(f"/requests/{rid}").json()
    assert state["status"] == "ok" and state["missing_fields"] == []
    assert state["facts"][0]["tool"] == "get_match_record"
    assert state["original_input"] == INPUT
    assert [a["status"] for a in state["attempts"]] == ["need_info", "ok"]

    lines = [
        json.loads(x)
        for x in (tmp_path / "logs" / "requests.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [(line["request_id"], line["event"]) for line in lines] == [
        (rid, "analyze"),
        (rid, "supplement"),
    ]


def test_supplement_sends_confirmed_state_not_history(setup):
    fake, service, client, _ = setup
    rid = client.post("/analyze", json={"input": INPUT}).json()["request_id"]
    client.post(f"/requests/{rid}/supplement", json={"fields": {"game_id": "M2001"}})
    rerun_extract = fake.calls[1]["messages"][0]["content"]
    assert "# 확정 상태" in rerun_extract and "M2001" in rerun_extract
    assert rerun_extract.count("Player Zedd") == 1  # new input only, no replayed transcript
    assert "Which match did this happen in?" in rerun_extract  # confirmed prior extract output


def test_state_is_persisted_and_reloadable(setup, tmp_path):
    fake, service, client, _ = setup
    rid = client.post("/analyze", json={"input": INPUT}).json()["request_id"]
    reopened = StateStore(tmp_path / "state.db").get(rid)
    assert reopened.status == "need_info" and reopened.missing_fields == ["game_id"]


def test_unknown_request_returns_404(setup):
    _, _, client, _ = setup
    assert client.get("/requests/missing").status_code == 404
    assert client.post("/requests/missing/supplement", json={"fields": {}}).status_code == 404


def test_rerun_does_not_let_a_stale_later_step_stop_an_earlier_one(tmp_path, prompts, registry):
    """A re-run seeds earlier outputs under `previous`, so stop_if never sees a stale step."""
    from conftest import Extract, Score
    from triage_core.pipeline import Chain, LLMStep

    def step(name, model_cls):
        return LLMStep(
            name=name,
            model="haiku",
            system=[prompts["extract_system"]],
            user_template=prompts["extract_user"],
            output_model=model_cls,
        )

    def stop_if(ctx):
        second = ctx.get("second")
        return "need_info" if second and second["answer_status"] == "need_info" else None

    ready = {"answer_status": "ready", "missing_fields": [], "follow_up_questions": []}
    need = {**ready, "answer_status": "need_info", "missing_fields": ["game_id"]}
    fake = FakeLLMClient([ready, need, ready, {**ready, "game_id": "M2001"}])
    service = AnalyzeService(
        lambda run_vars, overrides: Chain([step("first", Score), step("second", Extract)], stop_if),
        StateStore(tmp_path / "state.db"),
        {},
        fake,
        log_path=None,
    )
    first = service.analyze({"report_text": "report"})
    assert first.status == "need_info" and len(fake.calls) == 2
    second = service.supplement(first.request_id, {"game_id": "M2001"})
    assert second.status == "ok" and len(fake.calls) == 4  # both steps ran again
    rerun_first = fake.calls[2]["messages"][0]["content"]
    assert '"previous"' in rerun_first and "game_id" in rerun_first
    assert "previous" not in service.get(first.request_id).confirmed


def _service(tmp_path, fake, **kwargs):
    return AnalyzeService(
        build_chain, StateStore(tmp_path / "state.db"), RUN_VARS, fake, log_path=None, **kwargs
    )


def test_per_request_models_apply_to_that_request_only(tmp_path, tool_use, final_text):
    from test_toy_chain import happy_script

    fake = FakeLLMClient(happy_script(tool_use, final_text) * 2)
    client = TestClient(create_app(_service(tmp_path, fake)))
    body = {"input": INPUT, "models": {"extract": "sonnet"}}
    assert client.post("/analyze", json=body).json()["status"] == "ok"
    first_models = [c["model"] for c in fake.calls]
    assert first_models == [
        "sonnet",
        "haiku",
        "haiku",
        "haiku",
        "sonnet",
    ]  # toy default: score=sonnet
    fake.calls.clear()
    assert client.post("/analyze", json={"input": INPUT}).json()["status"] == "ok"
    assert [c["model"] for c in fake.calls] == ["haiku", "haiku", "haiku", "haiku", "sonnet"]


def test_request_models_are_merged_over_the_service_default(tmp_path, tool_use, final_text):
    from test_toy_chain import happy_script

    fake = FakeLLMClient(happy_script(tool_use, final_text))
    service = _service(tmp_path, fake, model_overrides={"lookup": "sonnet"})
    service.analyze(INPUT, {"extract": "sonnet"})
    assert [c["model"] for c in fake.calls] == ["sonnet", "sonnet", "sonnet", "sonnet", "sonnet"]


def test_supplement_accepts_models_too(setup):
    fake, service, client, _ = setup
    rid = client.post("/analyze", json={"input": INPUT}).json()["request_id"]
    client.post(
        f"/requests/{rid}/supplement",
        json={"fields": {"game_id": "M2001"}, "models": {"extract": "sonnet"}},
    )
    assert fake.calls[1]["model"] == "sonnet"  # the re-run's extract step


def test_unknown_model_alias_is_rejected_with_422(tmp_path, tool_use, final_text):
    from test_toy_chain import happy_script

    fake = FakeLLMClient(happy_script(tool_use, final_text))
    app = create_app(_service(tmp_path, fake), known_models={"haiku", "sonnet"})
    client = TestClient(app)
    bad = client.post("/analyze", json={"input": INPUT, "models": {"extract": "gpt-9"}})
    assert bad.status_code == 422 and "gpt-9" in bad.text and fake.calls == []
    ok = client.post("/analyze", json={"input": INPUT, "models": {"extract": "sonnet"}})
    assert ok.status_code == 200
