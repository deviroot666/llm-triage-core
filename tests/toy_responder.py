"""Thread-safe, input-driven fake for the toy_domain chain (tests only; core Fake is unchanged)."""

import json
import re
import threading
import time

from triage_core.llm.client import FakeLLMClient, LLMResult
from triage_core.usage import TokenUsage

USAGE = TokenUsage(input_tokens=100, output_tokens=20, cache_read_input_tokens=50)


class ToyResponder(FakeLLMClient):
    """Answers extract / lookup / score from the user text, so call order does not matter."""

    def __init__(
        self,
        *,
        delay_s: float = 0.0,
        cost_usd: float | None = 0.001,
        cost_by_model: dict[str, float] | None = None,
    ):
        super().__init__()
        self.delay_s = delay_s
        self.cost_usd = cost_usd
        self.cost_by_model = cost_by_model
        self._lock = threading.Lock()
        self._inflight = 0
        self.max_inflight = 0

    def create(
        self,
        model,
        system_blocks,
        messages,
        *,
        tools=None,
        tool_choice=None,
        output_format=None,
        params=None,
    ) -> LLMResult:
        with self._lock:
            self.calls.append({"model": model, "messages": messages, "tools": tools})
            self._inflight += 1
            self.max_inflight = max(self.max_inflight, self._inflight)
        try:
            if self.delay_s:
                time.sleep(self.delay_s)
            return self._respond(model, messages, tools, output_format)
        finally:
            with self._lock:
                self._inflight -= 1

    def _result(self, model, **kwargs) -> LLMResult:
        cost = self.cost_by_model.get(model) if self.cost_by_model else self.cost_usd
        return LLMResult(usage=USAGE, latency_ms=10.0, cost_usd=cost, model=model, **kwargs)

    def _respond(self, model, messages, tools, output_format) -> LLMResult:
        user = messages[0]["content"]
        if tools:
            return self._lookup(model, messages, user)
        props = (output_format or {}).get("properties", {})
        item = self._extract(user) if "game_id" in props else self._score(user)
        text = json.dumps(item)
        return self._result(
            model,
            text=text,
            parsed_json=item,
            stop_reason="end_turn",
            content_blocks=[{"type": "text", "text": text}],
        )

    def _lookup(self, model, messages, user) -> LLMResult:
        game_id = re.search(r"M\d+", user.split("# Input")[-1])
        if len(messages) == 1 and game_id:
            block = {
                "type": "tool_use",
                "id": "tu_1",
                "name": "get_match_record",
                "input": {"game_id": game_id.group()},
            }
            return self._result(model, content_blocks=[block], stop_reason="tool_use")
        return self._result(
            model,
            text="lookups done",
            content_blocks=[{"type": "text", "text": "lookups done"}],
            stop_reason="end_turn",
        )

    @staticmethod
    def _extract(user: str) -> dict:
        text = user.split("# Input")[-1].lower()
        game_id = re.search(r"m\d+", text)
        category = "other"
        for needle, label in [("aimbot", "cheat"), ("cheat", "cheat"), ("insult", "abuse")]:
            if needle in text:
                category = label
                break
        else:
            if "bug" in text:
                category = "bug"
        item = {
            "answer_status": "ready" if game_id else "need_info",
            "missing_fields": [] if game_id else ["game_id"],
            "follow_up_questions": [] if game_id else ["Which match?"],
            "category": category,
            "game_id": game_id.group().upper() if game_id else None,
        }
        return item

    @staticmethod
    def _score(user: str) -> dict:
        cheat = '"category": "cheat"' in user
        return {
            "answer_status": "ready",
            "missing_fields": [],
            "follow_up_questions": [],
            "priority": "P1" if cheat else "P3",
            "evidence_score": 2 if cheat else 1,
        }
