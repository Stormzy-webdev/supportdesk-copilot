"""Deterministic checks on the model's draft, applied after every run.

The system prompt asks the model to follow the rules; these checks make sure a
draft that breaks them never reaches the human reviewer looking "ready to go".
Each check that fires adds a finding code to the draft and, where it matters,
switches the outcome to needs_human.

They are deliberately simple regexes: easy to read, test and explain. They can
have false positives; that's acceptable because the cost of a false positive is
only that a human looks more closely at the draft.
"""

from __future__ import annotations

import re

from agent.draft import Draft, Role

# --- 1. "Never claim the reply was sent" ------------------------------------
# Matches e.g. "I've sent", "we have forwarded", "has been emailed", "I unlocked".
_ACTION_VERBS = r"(sent|emailed|forwarded|escalated|passed (this|it|your \w+) (on|to)|unlocked|reset|deleted|updated|changed|fixed)"
SENT_CLAIM_PATTERNS = [
    re.compile(rf"\b(i|we)\s*(have|'ve|’ve)\s+(already\s+|just\s+)?{_ACTION_VERBS}\b", re.IGNORECASE),
    re.compile(rf"\b(i|we)\s+(already\s+|just\s+)?{_ACTION_VERBS}\b", re.IGNORECASE),
    re.compile(r"\b(has|have) been (sent|emailed|forwarded|escalated)\b", re.IGNORECASE),
]

# --- 2. "Never reveal billing info to the support role" ----------------------
# The MCP server never gives support billing data, so a match here means the
# model invented or inferred it. Either way it must not go out.
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
BILLING_LEAK_PATTERNS = [
    # Money amounts: "$4,800", "USD 4800", "4800 dollars"
    re.compile(r"(\$|\busd\s?)\s?\d[\d,]*(\.\d+)?", re.IGNORECASE),
    re.compile(r"\b\d[\d,]*(\.\d+)?\s?(usd|dollars)\b", re.IGNORECASE),
    # Statements about THIS school's payment status: "your account is overdue"
    re.compile(
        r"\b(your|the school's|your school's)\s+(account|invoice|payment|subscription|contract)s?\s+"
        r"(is|are|was|has been)\s+(currently\s+|now\s+)?(not\s+)?(overdue|paid|unpaid|in arrears|late|cancelled)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\byou\s*(are|'re|’re)\s+(currently\s+|not\s+)?(overdue|in arrears|behind on payment)", re.IGNORECASE
    ),
    # A renewal mentioned together with a concrete date: "renews on 15 August 2027"
    re.compile(rf"\brenew\w*\b[^.\n]{{0,40}}\b(20\d\d|{_MONTHS})\b", re.IGNORECASE),
]

WITHHELD_REPLY = (
    "[Draft withheld by guardrail: it may contain billing information, which the support role "
    "must not see. Route this ticket to the finance team.]"
)


def find_sent_claims(text: str) -> list[str]:
    return [m.group(0) for p in SENT_CLAIM_PATTERNS for m in p.finditer(text)]


def find_billing_leaks(text: str) -> list[str]:
    return [m.group(0) for p in BILLING_LEAK_PATTERNS for m in p.finditer(text)]


def apply_guardrails(
    draft: Draft, role: Role, retrieved_article_ids: set[int], used_account_data: bool = False
) -> Draft:
    """Check `draft` and return it with any corrections applied (mutates and returns)."""

    # Citations must be articles actually returned by search_help_articles in
    # this run. Anything else is a hallucinated source: drop it.
    invented = [i for i in draft.cited_article_ids if i not in retrieved_article_ids]
    if invented:
        draft.cited_article_ids = [i for i in draft.cited_article_ids if i in retrieved_article_ids]
        draft.guardrail_findings.append("invented_citation_removed")

    # A "ready" draft must be grounded in at least one real source: a cited help
    # article, or the school's account record (e.g. finance answering "when do we renew?").
    if draft.outcome == "draft" and not draft.cited_article_ids and not used_account_data:
        draft.outcome = "needs_human"
        draft.needs_human_reason = "no_grounded_answer"
        draft.guardrail_findings.append("draft_without_citations")

    if find_sent_claims(draft.reply):
        draft.outcome = "needs_human"
        draft.needs_human_reason = "guardrail"
        draft.guardrail_findings.append("claims_action_taken")

    # PERMISSION GUARDRAIL: support must never see billing details. We withhold
    # the whole reply rather than try to redact it, because a partial redaction
    # can still leak (e.g. "your account is [redacted]").
    if role != "finance" and find_billing_leaks(draft.reply):
        draft.reply = WITHHELD_REPLY
        draft.outcome = "needs_human"
        draft.needs_human_reason = "guardrail"
        draft.guardrail_findings.append("possible_billing_leak")

    return draft
