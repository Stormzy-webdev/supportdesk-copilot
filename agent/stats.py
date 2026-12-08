"""`python -m agent stats`: cost and latency summary from logs/runs.jsonl."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from agent.runlog import read_runs


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (simple and good enough for a dashboard)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = math.ceil(pct / 100 * len(ordered))  # 1-based rank
    return ordered[max(rank, 1) - 1]


def summarize(runs: list[dict[str, Any]]) -> dict[str, Any]:
    latencies = [r["latency_ms"] for r in runs if isinstance(r.get("latency_ms"), int | float)]
    costs = [r["estimated_cost_usd"] for r in runs if isinstance(r.get("estimated_cost_usd"), int | float)]
    # Only API-engine runs cost real money; subscription runs are $0.
    actual_cost = sum(r.get("estimated_cost_usd") or 0 for r in runs if r.get("billed_via") == "api")
    tools: Counter[str] = Counter(t for r in runs for t in r.get("tools_called", []))
    return {
        "runs": len(runs),
        "outcomes": Counter(r.get("outcome", "?") for r in runs),
        "needs_human_reasons": Counter(r["needs_human_reason"] for r in runs if r.get("needs_human_reason")),
        "errors": sum(1 for r in runs if r.get("error")),
        "latency_avg_ms": mean(latencies) if latencies else 0.0,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "input_tokens_avg": mean([r.get("input_tokens", 0) for r in runs]) if runs else 0.0,
        "output_tokens_avg": mean([r.get("output_tokens", 0) for r in runs]) if runs else 0.0,
        "estimated_cost_total_usd": sum(costs),
        "estimated_cost_avg_usd": mean(costs) if costs else 0.0,
        "actual_api_spend_usd": actual_cost,
        "tool_calls": tools,
    }


def format_report(path: Path) -> str:
    runs = list(read_runs(path))
    if not runs:
        return f"No runs logged yet in {path}. Try: python -m agent draft --ticket 1 --role support"

    lines = [f"Runs logged in {path}", ""]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        groups[f"{r.get('engine', '?')} / {r.get('model', '?')}"].append(r)

    header = f"{'engine / model':<36}{'runs':>6}{'avg ms':>9}{'p50 ms':>9}{'p95 ms':>9}{'avg in':>9}{'avg out':>9}{'est $/run':>11}{'est $ total':>12}"
    lines += [header, "-" * len(header)]
    for name, group in sorted(groups.items()):
        s = summarize(group)
        lines.append(
            f"{name:<36}{s['runs']:>6}{s['latency_avg_ms']:>9.0f}{s['latency_p50_ms']:>9.0f}{s['latency_p95_ms']:>9.0f}"
            f"{s['input_tokens_avg']:>9.0f}{s['output_tokens_avg']:>9.0f}{s['estimated_cost_avg_usd']:>11.4f}"
            f"{s['estimated_cost_total_usd']:>12.4f}"
        )

    total = summarize(runs)
    outcomes = ", ".join(f"{k}={v}" for k, v in total["outcomes"].most_common())
    reasons = ", ".join(f"{k}={v}" for k, v in total["needs_human_reasons"].most_common()) or "none"
    tools = ", ".join(f"{k}={v}" for k, v in total["tool_calls"].most_common())
    lines += [
        "",
        f"Outcomes:            {outcomes}",
        f"Needs-human reasons: {reasons}",
        f"Errors:              {total['errors']}",
        f"Tool calls:          {tools}",
        f"Estimated API cost:  ${total['estimated_cost_total_usd']:.4f} total "
        f"(${total['estimated_cost_avg_usd']:.4f}/run)",
        f"Actually billed:     ${total['actual_api_spend_usd']:.4f} via API "
        "(claude-code runs use the subscription: $0)",
    ]
    return "\n".join(lines)
