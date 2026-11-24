from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from triage_core.pipeline import ChainResult
from triage_core.service import AnalyzeService


class AnalyzeBody(BaseModel):
    input: dict


class SupplementBody(BaseModel):
    fields: dict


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


def create_app(service: AnalyzeService) -> FastAPI:
    """FastAPI app over an AnalyzeService. Keys, model calls and tools stay server-side."""
    app = FastAPI(title="triage")

    @app.post("/analyze")
    def analyze(body: AnalyzeBody) -> dict:
        return _response(service.analyze(body.input))

    @app.post("/requests/{request_id}/supplement")
    def supplement(request_id: str, body: SupplementBody) -> dict:
        try:
            return _response(service.supplement(request_id, body.fields))
        except KeyError:
            raise HTTPException(status_code=404, detail="request not found") from None

    @app.get("/requests/{request_id}")
    def get_request(request_id: str) -> dict:
        try:
            return asdict(service.get(request_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="request not found") from None

    return app
