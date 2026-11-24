import re

import pytest
from jinja2 import UndefinedError

from triage_core.prompts import STANDARD_SECTIONS, PromptTemplate, lint_prompt, prompt_hash

FULL_STATIC = """# Task
t
# Context
c
# Constraints
k
# Output format
o
# Success criteria
s
"""
DYNAMIC = "# Input\n{{ text }}\n"


def test_render_fills_variables():
    assert PromptTemplate(DYNAMIC).render(text="안녕") == "# Input\n안녕\n"


def test_render_missing_variable_raises():
    with pytest.raises(UndefinedError):
        PromptTemplate(DYNAMIC).render()


def test_from_file_reads_utf8(tmp_path):
    path = tmp_path / "user.md"
    path.write_text("# Input\n{{ text }} 한글\n", encoding="utf-8")
    assert PromptTemplate.from_file(path).render(text="x") == "# Input\nx 한글\n"


def test_prompt_hash_is_12_hex_and_content_sensitive():
    h1, h2 = prompt_hash("abc"), prompt_hash("abd")
    assert re.fullmatch(r"[0-9a-f]{12}", h1)
    assert h1 == prompt_hash("abc") and h1 != h2


def test_lint_passes_when_static_and_dynamic_cover_all_sections():
    assert lint_prompt([FULL_STATIC, DYNAMIC]) == []


def test_lint_reports_each_missing_section():
    warnings = lint_prompt(["# Task\nt\n# Input\ni\n"])
    missing = {w.split(": ", 1)[1] for w in warnings}
    assert missing == set(STANDARD_SECTIONS) - {"Task", "Input"}


def test_lint_only_counts_headers_at_line_start():
    warnings = lint_prompt(["see the # Task section\n"])
    assert len(warnings) == len(STANDARD_SECTIONS)
