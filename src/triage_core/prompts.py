import hashlib
import re
from collections.abc import Iterable
from pathlib import Path

from jinja2 import Environment, StrictUndefined

STANDARD_SECTIONS = [
    "Task",
    "Context",
    "Constraints",
    "Input",
    "Output format",
    "Success criteria",
]

_ENV = Environment(undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False)


class PromptTemplate:
    """Markdown prompt template rendered with Jinja2 StrictUndefined."""

    def __init__(self, text: str):
        self.text = text
        self._template = _ENV.from_string(text)

    @classmethod
    def from_file(cls, path: Path) -> "PromptTemplate":
        return cls(Path(path).read_text(encoding="utf-8"))

    def render(self, **variables) -> str:
        return self._template.render(**variables)


def prompt_hash(rendered: str) -> str:
    """First 12 hex chars of sha256 of the rendered prompt."""
    return hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:12]


def lint_prompt(texts: Iterable[str]) -> list[str]:
    """Warn for each standard section header missing across the given static+dynamic texts."""
    joined = "\n".join(texts)
    warnings = []
    for section in STANDARD_SECTIONS:
        if not re.search(rf"^#\s+{re.escape(section)}\s*$", joined, flags=re.MULTILINE):
            warnings.append(f"missing section: {section}")
    return warnings
