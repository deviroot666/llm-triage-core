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
