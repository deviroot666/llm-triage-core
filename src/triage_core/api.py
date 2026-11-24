from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from triage_core.config import load_models, load_pricing, load_settings
from triage_core.llm.client import create_client
from triage_core.pipeline import ChainResult
from triage_core.project import Project
from triage_core.service import AnalyzeService
from triage_core.state import StateStore


class AnalyzeBody(BaseModel):
    input: dict
    models: dict[str, str] | None = None  # step name -> model alias, for this request only


class SupplementBody(BaseModel):
    fields: dict
    models: dict[str, str] | None = None


def _traces_summary(result: ChainResult) -> list[dict]:
    return [
        {
            "step": t.step,
            "model": t.model,
            "latency_ms": t.latency_ms,
            "cost_usd": t.cost_usd,
            "usage": asdict(t.usage),
            "schema_valid": t.schema_valid,
            "stop_reason": t.stop_reason,
            "tool_calls": len(t.tool_calls),
            "error": t.error,
            "cache_warning": t.cache_warning,
        }
        for t in result.traces
    ]


def _response(result: ChainResult) -> dict:
    follow_ups: list[str] = []
    if result.status == "need_info":
        for value in result.ctx.values():
            if isinstance(value, dict):
                follow_ups += value.get("follow_up_questions", [])
    return {
        "request_id": result.request_id,
        "status": result.status,
        "result": {
            "stop_reason": result.stop_reason,
            "ctx": result.ctx,
            "follow_up_questions": follow_ups,
        },
        "traces_summary": _traces_summary(result),
    }


def create_app(service: AnalyzeService, *, known_models: set[str] | None = None) -> FastAPI:
    """FastAPI app over an AnalyzeService. Keys, model calls and tools stay server-side.

    known_models: the allowed model aliases; a request naming another alias gets a 422.
    """
    app = FastAPI(title="triage")

    def check_models(models: dict[str, str] | None) -> None:
        unknown = sorted(set((models or {}).values()) - known_models) if known_models else []
        if unknown:
            raise HTTPException(status_code=422, detail=f"unknown model alias: {unknown}")

    @app.post("/analyze")
    def analyze(body: AnalyzeBody) -> dict:
        check_models(body.models)
        return _response(service.analyze(body.input, body.models))

    @app.post("/requests/{request_id}/supplement")
    def supplement(request_id: str, body: SupplementBody) -> dict:
        check_models(body.models)
        try:
            return _response(service.supplement(request_id, body.fields, body.models))
        except KeyError:
            raise HTTPException(status_code=404, detail="request not found") from None

    @app.get("/requests/{request_id}")
    def get_request(request_id: str) -> dict:
        try:
            return asdict(service.get(request_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="request not found") from None

    return app


def create_project_app(project: Project, client=None) -> FastAPI:
    """App for a topic repo: state.db and logs/ live under the project root.

    client defaults to the real client, or the Fake client when TRIAGE_FAKE_LLM=1.
    """
    models = load_models(project.root)
    if client is None:
        client = create_client(
            load_settings(project.root / ".env"), models=models, pricing=load_pricing(project.root)
        )
    service = AnalyzeService(
        project.chain_factory,
        StateStore(project.root / "state.db"),
        project.default_run_vars,
        client,
        log_path=project.root / "logs" / "requests.jsonl",
    )
    return create_app(service, known_models=set(models))
