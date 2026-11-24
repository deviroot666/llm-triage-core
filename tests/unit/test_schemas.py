import pytest
from pydantic import BaseModel, ValidationError

from triage_core.schemas import BaseExtraction, to_api_schema, with_reasoning


class Report(BaseExtraction):
    category: str | None = None
    game_id: str | None = None


class Inner(BaseModel):
    name: str
    count: int | None = None


class Outer(BaseExtraction):
    items: list[Inner]
    main: Inner


def test_base_extraction_rejects_unknown_answer_status():
    with pytest.raises(ValidationError):
        BaseExtraction(answer_status="maybe")


def test_base_extraction_defaults_are_empty_lists():
    obj = BaseExtraction(answer_status="ready")
    assert obj.missing_fields == []
    assert obj.follow_up_questions == []


def test_with_reasoning_puts_reasoning_first_in_schema():
    schema = with_reasoning(Report).model_json_schema()
    props = list(schema["properties"])
    assert props[0] == "reasoning"
    assert props[1:] == list(Report.model_json_schema()["properties"])


def test_with_reasoning_keeps_validation():
    model = with_reasoning(Report)
    obj = model(reasoning="r", answer_status="need_info", missing_fields=["game_id"])
    assert obj.reasoning == "r"
    with pytest.raises(ValidationError):
        model(answer_status="ready")  # reasoning missing


def test_api_schema_has_no_refs_and_inlines_nested_models():
    schema = to_api_schema(Outer)
    text = str(schema)
    assert "$ref" not in text and "$defs" not in text
    assert schema["properties"]["main"]["properties"]["name"]["type"] == "string"
    assert schema["properties"]["items"]["items"]["properties"]["name"]["type"] == "string"


def test_api_schema_forbids_additional_properties_on_every_object():
    schema = to_api_schema(Outer)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["main"]["additionalProperties"] is False
    assert schema["properties"]["items"]["items"]["additionalProperties"] is False


def test_api_schema_requires_every_property_and_keeps_order():
    schema = to_api_schema(Report)
    assert schema["required"] == list(schema["properties"])
    assert list(schema["properties"])[:3] == [
        "answer_status",
        "missing_fields",
        "follow_up_questions",
    ]


def test_api_schema_keeps_null_option_for_optional_fields():
    schema = to_api_schema(Report)
    types = [opt.get("type") for opt in schema["properties"]["game_id"]["anyOf"]]
    assert "null" in types and "string" in types


def test_api_schema_drops_titles_and_defaults():
    text = str(to_api_schema(Report))
    assert "'title'" not in text and "'default'" not in text
