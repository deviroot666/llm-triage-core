import copy
from typing import Any, Literal

from pydantic import BaseModel, Field, create_model


class BaseExtraction(BaseModel):
    """Common extraction fields. Values absent from the input must be null; never guess."""

    answer_status: Literal["ready", "need_info", "unsupported"]
    missing_fields: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)


def with_reasoning(model_cls: type[BaseModel]) -> type[BaseModel]:
    """Return a copy of model_cls with a leading `reasoning` string field (CoT)."""
    fields: dict[str, Any] = {"reasoning": (str, ...)}
    for name, info in model_cls.model_fields.items():
        fields[name] = (info.annotation, info)
    return create_model(
        f"{model_cls.__name__}WithReasoning", __module__=model_cls.__module__, **fields
    )


# UNVERIFIED: the exact JSON Schema subset the API accepts for output_config.format
# (e.g. string/number constraint keywords) is not in the SDK types. We stay conservative:
# inline all $ref, drop title/default, set additionalProperties=false, require every property.
_DROP_KEYS = {"title", "default"}


def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            return _inline_refs(copy.deepcopy(defs[name]), defs)
        return {k: _inline_refs(v, defs) for k, v in node.items() if k not in _DROP_KEYS}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def _strictify(node: Any) -> None:
    if isinstance(node, dict):
        if node.get("type") == "object" and "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        for value in node.values():
            _strictify(value)
    elif isinstance(node, list):
        for value in node:
            _strictify(value)


def to_api_schema(model_cls: type[BaseModel]) -> dict[str, Any]:
    """Convert a pydantic model to a JSON Schema for `output_config.format`."""
    raw = model_cls.model_json_schema()
    defs = raw.pop("$defs", {})
    schema = _inline_refs(raw, defs)
    _strictify(schema)
    return schema
