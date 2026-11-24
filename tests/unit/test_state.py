import pytest

from triage_core.state import RequestState, StateStore


def test_save_get_roundtrip_and_overwrite(tmp_path):
    store = StateStore(tmp_path / "state.db")
    state = RequestState(request_id="r1", original_input={"report_text": "신고"})
    store.save(state)
    state.status = "ok"
    state.facts = [{"tool": "t", "args": {}, "result": {"found": True}}]
    store.save(state)
    loaded = store.get("r1")
    assert loaded == state and loaded.original_input == {"report_text": "신고"}


def test_state_survives_reopen(tmp_path):
    path = tmp_path / "state.db"
    first = StateStore(path)
    first.save(RequestState(request_id="r1", original_input={"a": 1}, status="need_info"))
    first.close()
    assert StateStore(path).get("r1").status == "need_info"


def test_unknown_request_id_raises_key_error(tmp_path):
    with pytest.raises(KeyError):
        StateStore(tmp_path / "state.db").get("nope")
