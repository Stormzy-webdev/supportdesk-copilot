import json

from agent.engines.base import EngineRun, ToolCall, Usage
from agent.runner import draft_reply
from agent.stats import format_report, percentile, summarize
from tests.test_engines import DRAFT, settings


class FakeEngine:
    name = "fake"

    def __init__(self, run: EngineRun):
        self._run = run

    def run(self, ticket_id, role):
        return self._run


def engine_run(output=DRAFT, error=None) -> EngineRun:
    return EngineRun(
        model="claude-sonnet-5-5",
        billed_via="subscription",
        tool_calls=[
            ToolCall("get_ticket", {"ticket_id": 1}, '{"ticket": {}}'),
            ToolCall("search_help_articles", {"query": "x"}, json.dumps({"results": [{"id": 2}]})),
        ],
        output=output,
        usage=Usage(input_tokens=10, output_tokens=5, cache_read_tokens=90),
        cost_usd=0.01,
        error=error,
    )


def test_runner_applies_guardrails_and_logs_metadata_only(tmp_path):
    s = settings(tmp_path)
    result = draft_reply(1, "support", s, engine=FakeEngine(engine_run()))

    assert result.draft.outcome == "draft"
    record = json.loads(s.run_log_path.read_text(encoding="utf-8"))
    assert record["ticket_id"] == 1
    assert record["tools_called"] == ["get_ticket", "search_help_articles"]
    assert record["input_tokens"] == 100 and record["output_tokens"] == 5
    assert record["estimated_cost_usd"] == 0.01 and record["billed_via"] == "subscription"
    assert record["outcome"] == "draft" and isinstance(record["latency_ms"], int)
    # Privacy: the log never contains the reply text.
    assert DRAFT["reply"] not in json.dumps(record)


def test_runner_turns_engine_errors_into_needs_human(tmp_path):
    result = draft_reply(
        1, "support", settings(tmp_path), engine=FakeEngine(engine_run(output=None, error="boom"))
    )
    assert result.draft.outcome == "needs_human"
    assert result.draft.needs_human_reason == "error"


def test_runner_rejects_invalid_model_output(tmp_path):
    bad = {**DRAFT, "outcome": "sent!"}
    result = draft_reply(1, "support", settings(tmp_path), engine=FakeEngine(engine_run(output=bad)))
    assert result.draft.needs_human_reason == "error"


def test_percentile():
    assert percentile([], 50) == 0.0
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile(list(range(1, 101)), 95) == 95


def test_summary_and_report(tmp_path):
    runs = [
        {
            "engine": "claude-code",
            "model": "m",
            "latency_ms": 1000,
            "estimated_cost_usd": 0.02,
            "billed_via": "subscription",
            "outcome": "draft",
            "tools_called": ["get_ticket"],
            "input_tokens": 10,
            "output_tokens": 2,
        },
        {
            "engine": "anthropic-api",
            "model": "m",
            "latency_ms": 3000,
            "estimated_cost_usd": 0.03,
            "billed_via": "api",
            "outcome": "needs_human",
            "needs_human_reason": "out_of_scope",
            "tools_called": ["get_ticket"],
            "input_tokens": 30,
            "output_tokens": 4,
        },
    ]
    s = summarize(runs)
    assert s["runs"] == 2 and s["latency_avg_ms"] == 2000
    assert s["actual_api_spend_usd"] == 0.03  # subscription runs cost nothing
    assert round(s["estimated_cost_total_usd"], 4) == 0.05

    log = tmp_path / "runs.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in runs) + "\nnot json\n", encoding="utf-8")
    report = format_report(log)
    assert "claude-code / m" in report and "out_of_scope=1" in report


def test_report_when_no_runs(tmp_path):
    assert "No runs logged yet" in format_report(tmp_path / "missing.jsonl")
