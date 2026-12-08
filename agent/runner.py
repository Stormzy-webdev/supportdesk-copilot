"""Run the agent for one ticket: engine -> guardrails -> run log."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from agent.config import Settings
from agent.draft import Draft, Role
from agent.engines import make_engine
from agent.engines.base import Engine, EngineRun
from agent.guardrails import apply_guardrails
from agent.runlog import append_run


@dataclass
class AgentResult:
    run_id: str
    ticket_id: int
    role: Role
    engine: str
    draft: Draft
    engine_run: EngineRun
    latency_ms: int


def draft_reply(
    ticket_id: int, role: Role, settings: Settings, engine: Engine | None = None, log: bool = True
) -> AgentResult:
    engine = engine or make_engine(settings)
    started = time.perf_counter()
    engine_run = engine.run(ticket_id, role)
    latency_ms = int((time.perf_counter() - started) * 1000)

    if engine_run.error or engine_run.output is None:
        draft = Draft.failed(engine_run.error or "No output from the model.")
    else:
        try:
            draft = Draft.from_model_output(engine_run.output)
            draft = apply_guardrails(
                draft, role, set(engine_run.retrieved_articles()), engine_run.used_account_data
            )
        except ValueError as exc:
            draft = Draft.failed(f"Model output was invalid: {exc}")

    result = AgentResult(
        run_id=uuid.uuid4().hex[:12],
        ticket_id=ticket_id,
        role=role,
        engine=engine.name,
        draft=draft,
        engine_run=engine_run,
        latency_ms=latency_ms,
    )
    if log:
        append_run(settings.run_log_path, to_log_record(result))
    return result


def to_log_record(result: AgentResult) -> dict[str, object]:
    run, draft = result.engine_run, result.draft
    return {
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "run_id": result.run_id,
        "ticket_id": result.ticket_id,
        "role": result.role,
        "engine": result.engine,
        "model": run.model,
        "tools_called": run.tools_called,
        "input_tokens": run.usage.total_input_tokens,
        "output_tokens": run.usage.output_tokens,
        "cache_read_tokens": run.usage.cache_read_tokens,
        # What this run would cost on the API. On the claude-code engine the
        # actual charge is $0 (billed_via = subscription).
        "estimated_cost_usd": run.cost_usd,
        "billed_via": run.billed_via,
        "latency_ms": result.latency_ms,
        "outcome": draft.outcome,
        "needs_human_reason": draft.needs_human_reason,
        "guardrail_findings": draft.guardrail_findings,
        "cited_article_ids": draft.cited_article_ids,
        "error": run.error,
    }
