"""CLI.

python -m agent draft --ticket 12 --role support [--engine claude-code|anthropic-api] [--json]
python -m agent stats
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from agent.config import ENGINES, load_settings
from agent.draft import ROLES
from agent.runner import AgentResult, draft_reply, to_log_record
from agent.stats import format_report

NEEDS_HUMAN_LABELS = {
    "no_grounded_answer": "no help article answers this ticket",
    "out_of_scope": "request is outside Brightpath support scope",
    "billing_request": "needs the finance team (billing details)",
    "guardrail": "a safety check changed this draft",
    "error": "the agent run failed",
}


def print_result(result: AgentResult) -> None:
    d, run = result.draft, result.engine_run
    print(f"=== Ticket {result.ticket_id} | role: {result.role} | {result.engine} ({run.model}) ===\n")
    if d.outcome == "needs_human":
        reason = NEEDS_HUMAN_LABELS.get(d.needs_human_reason or "", d.needs_human_reason or "")
        print(f"*** NEEDS HUMAN: {reason} ***\n")
    print("--- Draft reply (NOT sent: a human must review and send it) ---")
    print(d.reply or "(no draft)")
    print("----------------------------------------------------------------\n")
    print(f"Cited articles: {', '.join(map(str, d.cited_article_ids)) or 'none'}")
    print(f"Confidence:     {d.confidence}: {d.confidence_note}")
    if d.guardrail_findings:
        print(f"Guardrails:     {', '.join(d.guardrail_findings)}")
    print(f"Tools called:   {' -> '.join(run.tools_called) or 'none'}")
    cost = f"${run.cost_usd:.4f}" if run.cost_usd is not None else "n/a"
    billed = "$0 billed, used subscription" if run.billed_via == "subscription" else "billed to API key"
    print(
        f"Usage:          {run.usage.total_input_tokens:,} in / {run.usage.output_tokens:,} out tokens | "
        f"est. API cost {cost} ({billed}) | {result.latency_ms / 1000:.1f}s"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent", description="SupportDesk Copilot")
    sub = parser.add_subparsers(dest="command", required=True)

    p_draft = sub.add_parser("draft", help="Draft a reply to a ticket")
    p_draft.add_argument("--ticket", type=int, required=True)
    p_draft.add_argument("--role", choices=ROLES, required=True)
    p_draft.add_argument("--engine", choices=ENGINES, help="default: $AGENT_ENGINE or claude-code (free)")
    p_draft.add_argument("--json", action="store_true", help="print machine-readable JSON")

    sub.add_parser("stats", help="Cost and latency summary of logged runs")

    args = parser.parse_args(argv)
    settings = load_settings(getattr(args, "engine", None))

    if args.command == "stats":
        print(format_report(settings.run_log_path))
        return 0

    result = draft_reply(args.ticket, args.role, settings)
    if args.json:
        print(json.dumps({"draft": asdict(result.draft), "run": to_log_record(result)}, indent=2))
    else:
        print_result(result)
    return 0 if result.draft.needs_human_reason != "error" else 1


if __name__ == "__main__":
    sys.exit(main())
