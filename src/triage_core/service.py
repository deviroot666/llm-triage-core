import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from triage_core.pipeline import Chain, ChainResult
from triage_core.state import RequestState, StateStore

_SUPPLEMENT_KEY = "supplement"  # user-provided extra fields, kept in 확정 상태
_PRIOR_FACTS_KEY = "prior_facts"  # earlier lookup facts, re-injected as 조회 사실
_PREVIOUS_KEY = (
    "previous"  # earlier step outputs, kept out of the step-name keys (see _initial_ctx)
)


def _is_tool_output(value) -> bool:
    return isinstance(value, dict) and "facts" in value and "calls" in value


def _collect_facts(ctx: dict) -> list[dict]:
    facts: list[dict] = []
    for value in ctx.values():
        if _is_tool_output(value):
            for fact in value["facts"]:
                if fact not in facts:
                    facts.append(fact)
    return facts


class AnalyzeService:
    """Backend logic: run the chain, keep state, re-run with supplemented fields."""

    def __init__(
        self,
        chain_factory: Callable[[dict, dict | None], Chain],
        state_store: StateStore,
        run_vars: dict,
        client,
        *,
        params: dict | None = None,
        model_overrides: dict | None = None,
        log_path: Path | None = Path("logs/requests.jsonl"),
    ):
        self.chain_factory = chain_factory
        self.store = state_store
        self.run_vars = run_vars
        self.client = client
        self.params = params
        self.model_overrides = model_overrides
        self.log_path = log_path

    def analyze(self, input: dict, model_overrides: dict | None = None) -> ChainResult:
        """Start a new request and run the chain on it.

        model_overrides (step name -> model alias) replaces the service default for this call only.
        """
        state = RequestState(request_id=uuid.uuid4().hex, original_input=dict(input))
        return self._run(state, event="analyze", model_overrides=model_overrides)

    def supplement(
        self, request_id: str, fields: dict, model_overrides: dict | None = None
    ) -> ChainResult:
        """Merge user-provided fields into the stored state and re-run the chain."""
        state = self.store.get(request_id)
        merged = {**state.confirmed.get(_SUPPLEMENT_KEY, {}), **fields}
        state.confirmed = {**state.confirmed, _SUPPLEMENT_KEY: merged}
        return self._run(state, event="supplement", model_overrides=model_overrides)

    def get(self, request_id: str) -> RequestState:
        """Stored state of a request. Raises KeyError if unknown."""
        return self.store.get(request_id)

    def _initial_ctx(self, state: RequestState) -> dict:
        """Seed for a re-run. Earlier step outputs go under `previous`, never under their own step
        name: otherwise `stop_if` would see a stale output of a step that has not run yet."""
        ctx: dict = {}
        if _SUPPLEMENT_KEY in state.confirmed:
            ctx[_SUPPLEMENT_KEY] = state.confirmed[_SUPPLEMENT_KEY]
        previous = {k: v for k, v in state.confirmed.items() if k != _SUPPLEMENT_KEY}
        if previous:
            ctx[_PREVIOUS_KEY] = previous
        if state.facts:
            ctx[_PRIOR_FACTS_KEY] = {"calls": [], "facts": list(state.facts)}
        return ctx

    def _run(
        self, state: RequestState, *, event: str, model_overrides: dict | None = None
    ) -> ChainResult:
        overrides = {**(self.model_overrides or {}), **(model_overrides or {})} or None
        chain = self.chain_factory(self.run_vars, overrides)
        result = chain.run(
            self.client,
            state.original_input,
            self.run_vars,
            self.params,
            initial_ctx=self._initial_ctx(state),
        )
        result = replace(result, request_id=state.request_id)
        self._apply(state, result)
        self.store.save(state)
        self._log(state, result, event)
        return result

    @staticmethod
    def _apply(state: RequestState, result: ChainResult) -> None:
        ctx = result.ctx
        skipped = {_PRIOR_FACTS_KEY, _PREVIOUS_KEY}
        state.confirmed = {
            k: v for k, v in ctx.items() if not _is_tool_output(v) and k not in skipped
        }
        state.facts = _collect_facts(ctx)
        state.status = result.status
        missing: list[str] = []
        if result.status == "need_info":
            for value in state.confirmed.values():
                if isinstance(value, dict):
                    missing += [m for m in value.get("missing_fields", []) if m not in missing]
        state.missing_fields = missing
        state.attempts.append(
            {
                "status": result.status,
                "stop_reason": result.stop_reason,
                "latency_ms": result.total_latency_ms,
                "cost_usd": result.total_cost_usd,
                "tokens": {
                    "input": result.total_usage.input_tokens,
                    "output": result.total_usage.output_tokens,
                    "cache_creation": result.total_usage.cache_creation_input_tokens,
                    "cache_read": result.total_usage.cache_read_input_tokens,
                },
            }
        )

    def _log(self, state: RequestState, result: ChainResult, event: str) -> None:
        if self.log_path is None:
            return
        line = {
            "request_id": state.request_id,
            "event": event,
            "status": result.status,
            "stop_reason": result.stop_reason,
            "latency_ms": result.total_latency_ms,
            "cost_usd": result.total_cost_usd,
            "steps": [t.step for t in result.traces],
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
