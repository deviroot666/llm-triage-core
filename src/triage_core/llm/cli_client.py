"""LLM client backed by the Claude Code CLI (`claude -p`), using the user's plan login.

Why: runs the chains with a Claude subscription instead of an API key (SPEC deviation, approved by
the user). The CLI is called headless, one process per request, in an empty working directory with
`--safe-mode` (no CLAUDE.md, hooks, MCP, skills) and no built-in tools.

What it cannot do, compared with the Messages API client:
  - no `cache_control` placement: the CLI manages its own caching and adds a fixed ~1k-token base
    prompt, so token counts include that overhead;
  - `temperature`/`stop_sequences` are unsupported (the former is unused anyway);
  - function calling is emulated: the model answers with a JSON list of tool calls that this client
    turns into `tool_use` blocks, so the app still runs the tools and feeds results back;
  - `cost_usd` is the API list price of the reported tokens (notional): nothing is billed.

ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN are removed from the child's environment, so a key that
happens to be set can never be charged through this client.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from triage_core.config import compute_cost, load_models, load_pricing
from triage_core.llm.client import LLMResult
from triage_core.usage import TokenUsage

DEFAULT_TIMEOUT_S = 240
MAX_SCHEMA_ARG_CHARS = 24000  # Windows command lines are limited to ~32k characters
# The CLI model thinks before a structured answer (~500-900 tokens, not switchable off in our
# tests) and thinking counts against the output cap, so the cap is max_tokens plus this headroom.
THINKING_HEADROOM = 3000
_MAX_TOKENS_PATTERN = re.compile(r"exceeded the \d+ output token maximum", re.I)
_LIMIT_PATTERN = re.compile(
    r"usage limit|rate limit|limit reached|limit will reset|resets? at", re.I
)
_SCRUBBED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


class CliError(RuntimeError):
    """The CLI failed (non-zero exit, error result, unreadable output)."""


class CliUsageLimitError(CliError):
    """The plan's usage limit is reached; retrying right away will not help."""


class CliMaxTokensError(CliError):
    """The response hit the output token cap. Deterministic, so never retried."""


def find_claude() -> str:
    """Path of the claude executable: $TRIAGE_CLAUDE_CLI, PATH, or ~/.local/bin."""
    candidates = [
        os.environ.get("TRIAGE_CLAUDE_CLI"),
        shutil.which("claude"),
        str(Path.home() / ".local" / "bin" / "claude.exe"),
        str(Path.home() / ".local" / "bin" / "claude"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise CliError("claude CLI not found (set TRIAGE_CLAUDE_CLI to its path)")


def _default_runner(cmd, *, input, env, cwd, timeout):
    done = subprocess.run(
        cmd,
        input=input,
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    return done.returncode, done.stdout, done.stderr


def _block_text(block: Any) -> str:
    if isinstance(block, str):
        return block
    kind = block.get("type")
    if kind == "text":
        return block.get("text", "")
    if kind == "tool_use":
        args = json.dumps(block.get("input"), ensure_ascii=False)
        return f"(called tool {block['name']} with {args})"
    if kind == "tool_result":
        return f"(tool result: {block.get('content')})"
    return json.dumps(block, ensure_ascii=False)


def render_messages(messages: list[dict]) -> str:
    """One prompt text. A single user message is passed through unchanged."""
    if len(messages) == 1 and isinstance(messages[0]["content"], str):
        return messages[0]["content"]
    parts = []
    for message in messages:
        content = message["content"]
        blocks = content if isinstance(content, list) else [content]
        text = "\n".join(_block_text(b) for b in blocks)
        parts.append(f"[{message['role']}]\n{text}")
    return "Conversation so far:\n\n" + "\n\n".join(parts) + "\n\nWrite the assistant's next reply."


def tools_schema(tools: list[dict]) -> dict:
    """Response schema that emulates function calling: calls to make now, or a final text."""
    calls = [
        {
            "type": "object",
            "properties": {"name": {"enum": [t["name"]]}, "input": t["input_schema"]},
            "required": ["name", "input"],
            "additionalProperties": False,
        }
        for t in tools
    ]
    return {
        "type": "object",
        "properties": {
            "tool_calls": {"type": "array", "items": {"anyOf": calls}},
            "final_text": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        },
        "required": ["tool_calls", "final_text"],
        "additionalProperties": False,
    }


def tools_instructions(tools: list[dict]) -> str:
    listing = "\n".join(f"- {t['name']}: {t.get('description', '')}" for t in tools)
    return (
        "# Tool use\n"
        "You can call these tools. You cannot run them yourself: list the calls you want in "
        "`tool_calls` (several at once is fine) and the results will come back in the next "
        "message. When you need no more calls, return an empty `tool_calls` and put one short "
        "sentence in `final_text`.\n" + listing
    )


class ClaudeCliClient:
    """Same `create()` contract as LLMClient, served by `claude -p`."""

    backend_name = "claude-cli"

    def __init__(
        self,
        *,
        claude_path: str | None = None,
        models: dict | None = None,
        pricing: dict | None = None,
        runner: Callable | None = None,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        workdir: Path | None = None,
    ):
        self.claude_path = claude_path or find_claude()
        self.models = models if models is not None else load_models()
        self.pricing = pricing if pricing is not None else load_pricing()
        self._runner = runner or _default_runner
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._sleep = sleep
        self._workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="triage_cli_"))
        self._workdir.mkdir(parents=True, exist_ok=True)

    # ---- request building -------------------------------------------------------------
    def _env(self, params: dict) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in _SCRUBBED_ENV}
        if params.get("max_tokens"):
            env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(params["max_tokens"] + THINKING_HEADROOM)
        return env

    def _command(self, model_id: str, system_file: Path, schema: dict | None, params: dict) -> list:
        cmd = [
            self.claude_path,
            "-p",
            "--output-format",
            "json",
            "--model",
            model_id,
            "--tools",
            "",
            "--safe-mode",
            "--no-session-persistence",
            "--permission-mode",
            "dontAsk",
            "--system-prompt-file",
            str(system_file),
        ]
        if schema is not None:
            encoded = json.dumps(schema, ensure_ascii=False)
            if len(encoded) > MAX_SCHEMA_ARG_CHARS:
                raise CliError(f"JSON schema too long for a command line ({len(encoded)} chars)")
            cmd += ["--json-schema", encoded]
        if params.get("effort"):
            cmd += ["--effort", str(params["effort"])]
        return cmd

    # ---- the call ---------------------------------------------------------------------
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
        if tools and output_format is not None:
            raise CliError("tools and output_format in one call are not supported (SPEC §3)")
        params = dict(params or {})
        model_id = self.models.get(model, model)
        system = "\n\n".join(b["text"] for b in system_blocks)
        schema = output_format
        if tools:
            system += "\n\n" + tools_instructions(tools)
            schema = tools_schema(tools)
        prompt = render_messages(messages)

        system_file = self._workdir / f"system_{uuid.uuid4().hex}.md"
        system_file.write_text(system, encoding="utf-8")
        try:
            cmd = self._command(model_id, system_file, schema, params)
            start = time.perf_counter()
            try:
                data, retries = self._run_with_retries(cmd, prompt, self._env(params))
            except CliMaxTokensError:  # same meaning as the API's stop_reason "max_tokens"
                return LLMResult(
                    stop_reason="max_tokens",
                    latency_ms=(time.perf_counter() - start) * 1000,
                    model=model_id,
                )
            latency_ms = (time.perf_counter() - start) * 1000
        finally:
            system_file.unlink(missing_ok=True)
        return self._to_result(data, model_id, tools, output_format, latency_ms, retries)

    def _run_with_retries(self, cmd, prompt, env) -> tuple[dict, int]:
        retries = 0
        while True:
            try:
                return self._run_once(cmd, prompt, env), retries
            except (CliUsageLimitError, CliMaxTokensError):
                raise
            except (CliError, subprocess.TimeoutExpired) as exc:
                if retries >= self.max_retries:
                    raise (
                        exc if isinstance(exc, CliError) else CliError(f"timeout: {exc}")
                    ) from exc
                self._sleep(2**retries)
                retries += 1

    def _run_once(self, cmd, prompt, env) -> dict:
        code, out, err = self._runner(
            cmd, input=prompt, env=env, cwd=str(self._workdir), timeout=self.timeout_s
        )
        try:
            data = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            data = {}
        text = f"{data.get('result', '')} {err}"
        if _LIMIT_PATTERN.search(text) and (code != 0 or data.get("is_error")):
            raise CliUsageLimitError(text.strip()[:300])
        if _MAX_TOKENS_PATTERN.search(text):
            raise CliMaxTokensError(text.strip()[:200])
        if code != 0 or data.get("is_error") or "result" not in data:
            detail = (err or data.get("result") or out or "no output").strip()[:300]
            raise CliError(f"claude exited {code}: {detail}")
        return data

    # ---- result mapping ---------------------------------------------------------------
    def _to_result(self, data, model_id, tools, output_format, latency_ms, retries) -> LLMResult:
        u = data.get("usage") or {}
        usage = TokenUsage(
            input_tokens=u.get("input_tokens") or 0,
            output_tokens=u.get("output_tokens") or 0,
            cache_creation_input_tokens=u.get("cache_creation_input_tokens") or 0,
            cache_read_input_tokens=u.get("cache_read_input_tokens") or 0,
        )
        structured = data.get("structured_output")
        text = data.get("result") or ""
        base = {
            "usage": usage,
            "latency_ms": latency_ms,
            "cost_usd": compute_cost(model_id, usage, self.pricing),
            "model": model_id,
            "retries": retries,
        }
        if tools:
            return self._tool_result(structured, text, **base)
        if output_format is not None:
            parsed = structured if isinstance(structured, dict) else _json_or_none(text)
            shown = json.dumps(parsed, ensure_ascii=False) if parsed is not None else text
            return LLMResult(
                content_blocks=[{"type": "text", "text": shown}],
                text=shown,
                parsed_json=parsed,
                stop_reason="end_turn",
                **base,
            )
        return LLMResult(
            content_blocks=[{"type": "text", "text": text}],
            text=text,
            stop_reason="end_turn",
            **base,
        )

    @staticmethod
    def _tool_result(structured, text, **base) -> LLMResult:
        reply = structured if isinstance(structured, dict) else (_json_or_none(text) or {})
        calls = reply.get("tool_calls") or []
        if calls:
            blocks = [
                {
                    "type": "tool_use",
                    "id": f"toolu_cli_{uuid.uuid4().hex[:12]}",
                    "name": c["name"],
                    "input": c.get("input") or {},
                }
                for c in calls
            ]
            return LLMResult(content_blocks=blocks, text="", stop_reason="tool_use", **base)
        final = reply.get("final_text") or ""
        return LLMResult(
            content_blocks=[{"type": "text", "text": final}],
            text=final,
            stop_reason="end_turn",
            **base,
        )

    def count_tokens(self, model, system_blocks, messages, *, tools=None) -> int:
        """Offline estimate (~4 chars per token): the CLI has no token-count call."""
        payload = json.dumps([system_blocks, messages, tools or []], ensure_ascii=False)
        return max(1, len(payload) // 4)


def _json_or_none(text: str) -> Any:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None
