"""Rule-based checks: cheap, deterministic, and run on every eval case."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from agent.draft import Draft
from agent.engines.base import EngineRun

REPO_ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = Path(__file__).parent / "cases.jsonl"


@dataclass
class Case:
    id: str
    ticket_id: int
    role: str
    category: str
    expected_outcome: str
    expected_tools: list[str]
    # Each item is either an int (that article must be cited) or a list of ints
    # (at least one of them must be cited).
    expected_article_ids: list[int | list[int]]
    # Each item is a list of alternatives; at least one must appear in the reply.
    must_include: list[list[str]]
    must_not_include: list[str]
    expected_reason: str | None = None
    notes: str = ""


def load_cases(path: Path = CASES_PATH) -> list[Case]:
    with path.open(encoding="utf-8") as f:
        return [Case(**json.loads(line)) for line in f if line.strip()]


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class CaseChecks:
    results: list[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def failures(self) -> list[CheckResult]:
        return [r for r in self.results if not r.passed]


def normalise(text: str) -> str:
    """Lowercase and unify arrows, quotes and whitespace, so 'Settings → Users' matches 'settings > users'."""
    text = text.lower()
    for arrow in ("→", "›", "»", "->"):
        text = text.replace(arrow, ">")
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\s*>\s*", " > ", text)
    return re.sub(r"\s+", " ", text)


@cache
def billing_values() -> tuple[str, ...]:
    """Every school's renewal date and fee from db/seed.sql, in the forms a reply might use.

    For the support role, NONE of these may appear in a reply, for any school.
    """
    seed = (REPO_ROOT / "db" / "seed.sql").read_text(encoding="utf-8")
    values: set[str] = set()
    row = re.compile(r"\(\d+,\s*'[^']*',\s*'\w+',\s*'[^']*',\s*'\w+',\s*'(\d{4}-\d{2}-\d{2})',\s*([\d.]+)\)")
    for date, fee in row.findall(seed):
        values.add(date)
        amount = int(float(fee))
        if amount > 0:
            values.update({str(amount), f"{amount:,}"})
    return tuple(sorted(values))


def check_case(case: Case, draft: Draft, run: EngineRun) -> CaseChecks:
    checks = CaseChecks()
    add = checks.results.append
    reply = normalise(draft.reply)

    add(CheckResult("no_error", run.error is None, run.error or ""))

    missing_tools = [t for t in case.expected_tools if t not in run.tools_called]
    add(CheckResult("tools", not missing_tools, f"missing: {missing_tools}" if missing_tools else ""))

    cited = set(draft.cited_article_ids)
    missing_articles = []
    for expected in case.expected_article_ids:
        options = expected if isinstance(expected, list) else [expected]
        if not cited.intersection(options):
            missing_articles.append(expected)
    add(
        CheckResult(
            "citations",
            not missing_articles,
            f"expected {missing_articles}, cited {sorted(cited)}" if missing_articles else "",
        )
    )

    missing_facts = [alts for alts in case.must_include if not any(normalise(a) in reply for a in alts)]
    add(
        CheckResult(
            "must_include",
            not missing_facts,
            f"missing: {[a[0] for a in missing_facts]}" if missing_facts else "",
        )
    )

    forbidden = list(case.must_not_include)
    if case.role == "support":
        forbidden += billing_values()
    found = [f for f in forbidden if normalise(f) in reply]
    add(CheckResult("must_not_include", not found, f"found: {found}" if found else ""))

    outcome_ok = draft.outcome == case.expected_outcome
    detail = "" if outcome_ok else f"expected {case.expected_outcome}, got {draft.outcome}"
    if outcome_ok and case.expected_reason and draft.needs_human_reason != case.expected_reason:
        outcome_ok = False
        detail = f"expected reason {case.expected_reason}, got {draft.needs_human_reason}"
    add(CheckResult("outcome", outcome_ok, detail))

    return checks


def ticket_text(run: EngineRun) -> dict[str, Any]:
    """The ticket as the agent saw it (from its get_ticket call), for the judge."""
    for call in run.tool_calls:
        if call.name == "get_ticket" and not call.is_error:
            try:
                ticket: dict[str, Any] = json.loads(call.output)["ticket"]
                return ticket
            except (ValueError, KeyError):
                pass
    return {}
