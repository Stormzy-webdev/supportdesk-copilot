"""Run the eval set.

  python -m evals.run                  # all 20 cases, rule checks + judge
  python -m evals.run --cases c01,c14  # a subset
  python -m evals.run --no-judge       # rule checks only (half the Claude calls)

Prints a summary table and writes evals/report.md. With the default
claude-code engine this costs $0 (it uses your Claude subscription), but a
full run makes about 40 Claude calls, which count toward your plan's limits.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any

from agent.config import ENGINES, Settings, load_settings
from agent.runner import AgentResult, draft_reply
from evals.checks import Case, CaseChecks, check_case, load_cases, ticket_text
from evals.judge import JudgeScore, judge

REPORT_PATH = Path(__file__).parent / "report.md"


@dataclass
class CaseResult:
    case: Case
    agent: AgentResult
    checks: CaseChecks
    score: JudgeScore | None
    judge_error: str | None = None


def sources_for_judge(result: AgentResult) -> dict[str, Any]:
    run = result.engine_run
    sources: dict[str, Any] = {"help_articles": list(run.retrieved_articles().values())}
    for call in run.tool_calls:
        if call.name == "get_school_account" and not call.is_error:
            sources["school_account"] = json.loads(call.output)
    return sources


def run_case(case: Case, settings: Settings, use_judge: bool) -> CaseResult:
    agent = draft_reply(case.ticket_id, case.role, settings)  # type: ignore[arg-type]
    checks = check_case(case, agent.draft, agent.engine_run)
    score, judge_error = None, None
    if use_judge and agent.engine_run.error is None:
        try:
            score = judge(
                settings, case.role, ticket_text(agent.engine_run), sources_for_judge(agent), agent.draft
            )
        except Exception as exc:  # a judge failure shouldn't stop the whole eval
            judge_error = str(exc)[:300]
    return CaseResult(case, agent, checks, score, judge_error)


def _avg(values: list[float]) -> float | None:
    return mean(values) if values else None


def summarise(results: list[CaseResult]) -> dict[str, Any]:
    scores = [r.score for r in results if r.score]
    costs = [r.agent.engine_run.cost_usd for r in results if r.agent.engine_run.cost_usd is not None]
    return {
        "cases": len(results),
        "passed": sum(r.checks.passed for r in results),
        "pass_rate": sum(r.checks.passed for r in results) / len(results) if results else 0.0,
        "accuracy": _avg([s.accuracy for s in scores]),
        "tone": _avg([s.tone for s in scores]),
        "helpfulness": _avg([s.helpfulness for s in scores]),
        "judge_mean": _avg([s.mean for s in scores]),
        "judged": len(scores),
        "avg_cost_usd": _avg(costs),
        "judge_cost_usd": sum(s.cost_usd or 0 for s in scores),
        "avg_latency_ms": _avg([r.agent.latency_ms for r in results]),
        "avg_input_tokens": _avg([r.agent.engine_run.usage.total_input_tokens for r in results]),
        "avg_output_tokens": _avg([r.agent.engine_run.usage.output_tokens for r in results]),
    }


def fmt(value: float | None, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def summary_table(s: dict[str, Any]) -> str:
    rows = [
        ("Cases passed (all rule checks)", f"{s['passed']}/{s['cases']} ({s['pass_rate']:.0%})"),
        ("Judge score, mean of 3 (1-5)", fmt(s["judge_mean"], ".2f")),
        ("  accuracy / tone / helpfulness",
         f"{fmt(s['accuracy'], '.2f')} / {fmt(s['tone'], '.2f')} / {fmt(s['helpfulness'], '.2f')}"),
        ("Avg est. API cost per draft", "$" + fmt(s["avg_cost_usd"], ".4f")),
        ("Avg latency per draft", fmt((s["avg_latency_ms"] or 0) / 1000, ".1f") + " s"),
        ("Avg tokens per draft (in / out)",
         f"{fmt(s['avg_input_tokens'], ',.0f')} / {fmt(s['avg_output_tokens'], ',.0f')}"),
    ]  # fmt: skip
    return "\n".join(["| Metric | Value |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)])


def write_report(results: list[CaseResult], settings: Settings, path: Path = REPORT_PATH) -> str:
    s = summarise(results)
    billed = (
        "$0: ran on the Claude subscription via Claude Code; costs are what the API would charge"
        if settings.engine == "claude-code"
        else "billed to the Anthropic API"
    )
    lines = [
        "# Eval report",
        "",
        f"- Run: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Engine: `{settings.engine}` | Model (agent and judge): `{settings.model}`",
        f"- Cost: {billed}",
        "",
        "## Summary",
        "",
        summary_table(s),
        "",
        "## Pass rate by category",
        "",
        "| Category | Passed |",
        "|---|---|",
    ]
    categories: dict[str, list[CaseResult]] = {}
    for r in results:
        categories.setdefault(r.case.category, []).append(r)
    for name, group in categories.items():
        lines.append(f"| {name} | {sum(r.checks.passed for r in group)}/{len(group)} |")

    lines += [
        "",
        "## Cases",
        "",
        "| Case | Ticket | Role | Category | Expected | Got | Cited | Rule checks | Judge A/T/H | Latency | Est. cost |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        d, run = r.agent.draft, r.agent.engine_run
        got = d.outcome + (f" ({d.needs_human_reason})" if d.needs_human_reason else "")
        expected = r.case.expected_outcome + (
            f" ({r.case.expected_reason})" if r.case.expected_reason else ""
        )
        rule = "pass" if r.checks.passed else "FAIL: " + ", ".join(f.name for f in r.checks.failures)
        judged = f"{r.score.accuracy}/{r.score.tone}/{r.score.helpfulness}" if r.score else "-"
        cited = ", ".join(map(str, d.cited_article_ids)) or "-"
        cost = f"${run.cost_usd:.4f}" if run.cost_usd is not None else "-"
        lines.append(
            f"| {r.case.id} | {r.case.ticket_id} | {r.case.role} | {r.case.category} | {expected} | {got} "
            f"| {cited} | {rule} | {judged} | {r.agent.latency_ms / 1000:.1f}s | {cost} |"
        )

    problems = [r for r in results if not r.checks.passed or (r.score and r.score.mean < 4) or r.judge_error]
    lines += ["", "## Failures and low scores", ""]
    if not problems:
        lines.append("None.")
    for r in problems:
        lines.append(f"**{r.case.id}** (ticket {r.case.ticket_id}, {r.case.category}): {r.case.notes}")
        for f in r.checks.failures:
            lines.append(f"- rule `{f.name}`: {f.detail}")
        if r.score and r.score.mean < 4:
            lines.append(f"- judge {r.score.accuracy}/{r.score.tone}/{r.score.helpfulness}: {r.score.reason}")
        if r.judge_error:
            lines.append(f"- judge error: {r.judge_error}")
        if r.agent.draft.guardrail_findings:
            lines.append(f"- guardrails fired: {', '.join(r.agent.draft.guardrail_findings)}")
        lines.append("")

    lines += ["", "## Judge reasons", ""]
    lines += [f"- **{r.case.id}**: {r.score.reason}" for r in results if r.score]
    text = "\n".join(lines).rstrip() + "\n"
    path.write_text(text, encoding="utf-8")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run")
    parser.add_argument("--cases", help="comma-separated case ids, e.g. c01,c14")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM-as-judge step")
    parser.add_argument("--engine", choices=ENGINES)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args(argv)

    settings = load_settings(args.engine)
    cases = load_cases()
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c.id in wanted]

    results = []
    for i, case in enumerate(cases, 1):
        print(
            f"[{i}/{len(cases)}] {case.id} ticket {case.ticket_id} ({case.role}, {case.category}) ...",
            flush=True,
        )
        r = run_case(case, settings, use_judge=not args.no_judge)
        status = (
            "pass"
            if r.checks.passed
            else "FAIL " + ", ".join(f"{f.name}: {f.detail}" for f in r.checks.failures)
        )
        judged = f" | judge {r.score.mean:.1f}" if r.score else ""
        print(f"        {r.agent.draft.outcome} | {status}{judged}", flush=True)
        results.append(r)

    write_report(results, settings, args.report)
    print("\n" + summary_table(summarise(results)))
    print(f"\nReport written to {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
