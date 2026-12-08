"""The structured draft the model must return, shared by both engines."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Outcome = Literal["draft", "needs_human"]
Role = Literal["support", "finance"]
ROLES: tuple[Role, ...] = ("support", "finance")

# Why a ticket needs a human beyond normal approval. "guardrail" is only ever
# set by our own code (guardrails.py), never chosen by the model.
NEEDS_HUMAN_REASONS = ("no_grounded_answer", "out_of_scope", "billing_request", "guardrail", "error")

# JSON Schema for the model's final answer. Used as --json-schema for the
# claude-code engine and as the strict `submit_draft` tool for the API engine.
DRAFT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "outcome": {
            "type": "string",
            "enum": ["draft", "needs_human"],
            "description": "'draft' if the reply is grounded and ready for review; otherwise 'needs_human'.",
        },
        "needs_human_reason": {
            "type": ["string", "null"],
            "enum": ["no_grounded_answer", "out_of_scope", "billing_request", None],
            "description": "Required when outcome is 'needs_human', null otherwise.",
        },
        "reply": {
            "type": "string",
            "description": "The reply to the school admin. Plain text, no markdown headings.",
        },
        "cited_article_ids": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "IDs of help articles (from search_help_articles) the reply relies on.",
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "confidence_note": {
            "type": "string",
            "description": "One sentence for the human reviewer explaining the confidence level.",
        },
    },
    "required": [
        "outcome",
        "needs_human_reason",
        "reply",
        "cited_article_ids",
        "confidence",
        "confidence_note",
    ],
    "additionalProperties": False,
}


@dataclass
class Draft:
    outcome: Outcome
    reply: str
    cited_article_ids: list[int]
    confidence: str
    confidence_note: str
    needs_human_reason: str | None = None
    # Codes of guardrails that changed this draft (see guardrails.py).
    guardrail_findings: list[str] = field(default_factory=list)

    @classmethod
    def from_model_output(cls, data: dict[str, Any]) -> Draft:
        """Build a Draft from the model's JSON, tolerating small deviations."""
        outcome = data.get("outcome")
        if outcome not in ("draft", "needs_human"):
            raise ValueError(f"invalid outcome: {outcome!r}")
        ids = [int(i) for i in data.get("cited_article_ids") or [] if str(i).isdigit()]
        reason = data.get("needs_human_reason") or None
        if outcome == "needs_human" and reason is None:
            reason = "no_grounded_answer"
        if outcome == "draft":
            reason = None
        return cls(
            outcome=outcome,
            reply=str(data.get("reply") or "").strip(),
            cited_article_ids=sorted(set(ids)),
            confidence=str(data.get("confidence") or "low"),
            confidence_note=str(data.get("confidence_note") or ""),
            needs_human_reason=reason,
        )

    @classmethod
    def failed(cls, message: str) -> Draft:
        """A draft representing a failed run: always routed to a human."""
        return cls(
            outcome="needs_human",
            reply="",
            cited_article_ids=[],
            confidence="low",
            confidence_note=message,
            needs_human_reason="error",
        )
