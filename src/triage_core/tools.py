import inspect
import re
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Union, get_args, get_origin

_SIMPLE = {str: "string", int: "integer", float: "number", bool: "boolean"}


@dataclass(frozen=True)
class ToolOutcome:
    """Result of running a tool. On failure `result` is {"error": ...} and is_error is True."""

    result: Any
    is_error: bool = False


def _type_schema(tp: Any) -> dict:
    if tp in _SIMPLE:
        return {"type": _SIMPLE[tp]}
    origin = get_origin(tp)
    if origin is Literal:
        return {"enum": list(get_args(tp))}
    if origin is list:
        (item,) = get_args(tp) or (str,)
        return {"type": "array", "items": _type_schema(item)}
    if origin is Union or origin is types.UnionType:
        return {
            "anyOf": [
                _type_schema(a) if a is not type(None) else {"type": "null"} for a in get_args(tp)
            ]
        }
    raise TypeError(f"unsupported tool parameter type: {tp!r}")


def _docstring_args(fn: Callable) -> dict[str, str]:
    doc = inspect.getdoc(fn) or ""
    match = re.search(r"^Args:\s*\n((?:[ \t]+.*\n?)+)", doc, flags=re.MULTILINE)
    if not match:
        return {}
    out = {}
    for line in match.group(1).splitlines():
        m = re.match(r"\s*(\w+)\s*:\s*(.+)", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def _definition(fn: Callable, description: str | None) -> dict:
    hints = typing.get_type_hints(fn)
    arg_docs = _docstring_args(fn)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, param in inspect.signature(fn).parameters.items():
        schema = _type_schema(hints[name])
        if name in arg_docs:
            schema["description"] = arg_docs[name]
        properties[name] = schema
        if param.default is inspect.Parameter.empty:
            required.append(name)
    if description is None:
        description = (
            (inspect.getdoc(fn) or "").splitlines()[0] if inspect.getdoc(fn) else fn.__name__
        )
    return {
        "name": fn.__name__,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


class ToolRegistry:
    """Registers tool functions; definitions keep registration order (prefix cache friendly)."""

    def __init__(self):
        self._fns: dict[str, Callable] = {}
        self._defs: dict[str, dict] = {}

    def tool(self, description: str | None = None):
        def decorator(fn: Callable) -> Callable:
            self._defs[fn.__name__] = _definition(fn, description)
            self._fns[fn.__name__] = fn
            return fn

        return decorator

    def definitions(self) -> list[dict]:
        return list(self._defs.values())

    def execute(self, name: str, args: dict) -> ToolOutcome:
        fn = self._fns.get(name)
        if fn is None:
            return ToolOutcome({"error": f"unknown tool: {name}"}, is_error=True)
        try:
            return ToolOutcome(fn(**(args or {})))
        except Exception as exc:
            return ToolOutcome({"error": f"{type(exc).__name__}: {exc}"}, is_error=True)
