import pytest

from triage_core.llm.client import LLMResult
from triage_core.schemas import BaseExtraction
from triage_core.tools import ToolRegistry
from triage_core.usage import TokenUsage


class Extract(BaseExtraction):
    category: str | None = None
    game_id: str | None = None


class Score(BaseExtraction):
    priority: str | None = None


@pytest.fixture
def prompts(tmp_path):
    def write(name, text):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path

    return {
        "extract_system": write("e_sys.md", "# Task\nEXTRACT\n# Context\nc\n"),
        "extract_user": write("e_user.md", "# Input\n{{ report_text }}\n"),
        "lookup_system": write("l_sys.md", "# Task\nLOOKUP with tools\n"),
        "lookup_user": write("l_user.md", "# Input\n{{ report_text }}\n"),
        "score_system": write("s_sys.md", "# Task\nSCORE\n# Context\nc\n"),
        "score_user": write("s_user.md", "# Input\n{{ report_text }}\n"),
    }


@pytest.fixture
def registry():
    reg = ToolRegistry()

    @reg.tool(description="Look up a match.")
    def get_match_record(game_id: str):
        if game_id == "BOOM":
            raise RuntimeError("db down")
        return {"found": True, "game_id": game_id, "result": "cheat confirmed"}

    @reg.tool(description="Reporter history.")
    def get_report_history(reporter_id: str):
        return {"found": False}

    return reg


@pytest.fixture
def tool_use():
    def make(name, args, call_id="tu_1", usage=None):
        return LLMResult(
            content_blocks=[{"type": "tool_use", "id": call_id, "name": name, "input": args}],
            stop_reason="tool_use",
            usage=usage or TokenUsage(),
            model="claude-haiku-5-5",
        )

    return make


@pytest.fixture
def final_text():
    def make(text="done", usage=None):
        return LLMResult(
            content_blocks=[{"type": "text", "text": text}],
            text=text,
            stop_reason="end_turn",
            usage=usage or TokenUsage(),
            model="claude-haiku-5-5",
        )

    return make
