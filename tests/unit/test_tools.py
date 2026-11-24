from typing import Literal, Optional

from triage_core.tools import ToolRegistry


def make_registry():
    registry = ToolRegistry()

    @registry.tool(description="Look up a match record.")
    def get_match_record(game_id: str, limit: int = 5, strict: bool = False):
        """Fetch a match.

        Args:
            game_id: Match ID such as M2001.
            limit: Max rows.
        """
        if game_id == "BOOM":
            raise RuntimeError("db down")
        if game_id == "NONE":
            return {"found": False}
        return {"found": True, "game_id": game_id, "limit": limit}

    @registry.tool(description="Count things.")
    def count_items(
        tags: list[str],
        ratio: float,
        kind: Literal["a", "b"],
        note: Optional[str] = None,  # noqa: UP045  (typing.Optional must also work)
    ):
        return {"n": len(tags)}

    return registry


def test_schema_types_required_and_description():
    defs = {d["name"]: d for d in make_registry().definitions()}
    d = defs["get_match_record"]
    assert d["description"] == "Look up a match record."
    schema = d["input_schema"]
    assert schema["type"] == "object"
    assert schema["properties"]["game_id"]["type"] == "string"
    assert schema["properties"]["limit"]["type"] == "integer"
    assert schema["properties"]["strict"]["type"] == "boolean"
    assert schema["required"] == ["game_id"]
    assert schema["additionalProperties"] is False


def test_schema_list_float_literal_optional():
    props = {d["name"]: d for d in make_registry().definitions()}["count_items"]["input_schema"][
        "properties"
    ]
    assert props["tags"] == {"type": "array", "items": {"type": "string"}}
    assert props["ratio"]["type"] == "number"
    assert props["kind"]["enum"] == ["a", "b"]
    assert {o.get("type") for o in props["note"]["anyOf"]} == {"string", "null"}


def test_param_descriptions_come_from_docstring():
    props = make_registry().definitions()[0]["input_schema"]["properties"]
    assert props["game_id"]["description"] == "Match ID such as M2001."
    assert props["limit"]["description"] == "Max rows."


def test_definitions_keep_registration_order():
    names = [d["name"] for d in make_registry().definitions()]
    assert names == ["get_match_record", "count_items"]


def test_execute_returns_result():
    outcome = make_registry().execute("get_match_record", {"game_id": "M1"})
    assert outcome.is_error is False
    assert outcome.result == {"found": True, "game_id": "M1", "limit": 5}


def test_not_found_result_passes_through_unchanged():
    outcome = make_registry().execute("get_match_record", {"game_id": "NONE"})
    assert outcome.is_error is False and outcome.result == {"found": False}


def test_exception_becomes_error_outcome():
    outcome = make_registry().execute("get_match_record", {"game_id": "BOOM"})
    assert outcome.is_error is True
    assert "db down" in outcome.result["error"]


def test_unknown_tool_and_bad_args_are_error_outcomes():
    registry = make_registry()
    assert registry.execute("nope", {}).is_error is True
    assert registry.execute("get_match_record", {}).is_error is True
    assert registry.execute("get_match_record", {"game_id": "M1", "zzz": 1}).is_error is True
