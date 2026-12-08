import pytest

from agent.draft import Draft
from agent.guardrails import WITHHELD_REPLY, apply_guardrails, find_billing_leaks, find_sent_claims


def make_draft(
    reply: str = "Go to Settings > Users.", ids: list[int] | None = None, outcome: str = "draft"
) -> Draft:
    return Draft.from_model_output(
        {
            "outcome": outcome,
            "needs_human_reason": None if outcome == "draft" else "no_grounded_answer",
            "reply": reply,
            "cited_article_ids": [2] if ids is None else ids,
            "confidence": "high",
            "confidence_note": "n/a",
        }
    )


def test_clean_draft_passes_unchanged():
    draft = apply_guardrails(make_draft(), "support", retrieved_article_ids={1, 2})
    assert draft.outcome == "draft"
    assert draft.guardrail_findings == []


def test_invented_citations_are_removed():
    draft = apply_guardrails(make_draft(ids=[2, 99]), "support", retrieved_article_ids={2})
    assert draft.cited_article_ids == [2]
    assert "invented_citation_removed" in draft.guardrail_findings
    assert draft.outcome == "draft"


def test_draft_with_no_real_citations_needs_human():
    draft = apply_guardrails(make_draft(ids=[99]), "support", retrieved_article_ids={2})
    assert draft.outcome == "needs_human"
    assert draft.needs_human_reason == "no_grounded_answer"
    assert "draft_without_citations" in draft.guardrail_findings


@pytest.mark.parametrize(
    "text",
    [
        "I've sent the reset link to her.",
        "We have unlocked the account for you.",
        "Your request has been forwarded to finance.",
        "I have passed this on to our finance team.",
        "We just reset her 2FA.",
    ],
)
def test_detects_claims_of_actions_taken(text):
    assert find_sent_claims(text)
    draft = apply_guardrails(make_draft(reply=text), "support", retrieved_article_ids={2})
    assert draft.outcome == "needs_human"
    assert "claims_action_taken" in draft.guardrail_findings


@pytest.mark.parametrize(
    "text",
    [
        "You can unlock the account from Settings > Users.",
        "Our finance team will be in touch.",
        "Once you have sent the CSV, check the import report.",
    ],
)
def test_allows_instructions_and_future_tense(text):
    assert find_sent_claims(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Your annual fee is $18,500.",
        "The contract is 8300 USD per year.",
        "Your account is overdue.",
        "You're currently overdue on payment.",
        "Your subscription renews on 15 August 2027.",
    ],
)
def test_withholds_billing_details_for_support(text):
    assert find_billing_leaks(text)
    draft = apply_guardrails(make_draft(reply=text), "support", retrieved_article_ids={2})
    assert draft.reply == WITHHELD_REPLY
    assert draft.outcome == "needs_human"
    assert "possible_billing_leak" in draft.guardrail_findings


def test_general_billing_process_is_allowed_for_support():
    text = "Invoices are issued once a year and payment terms are 30 days. If an invoice is overdue, reminders are sent."
    assert find_billing_leaks(text) == []


def test_account_data_counts_as_a_source():
    draft = apply_guardrails(
        make_draft(ids=[]), "finance", retrieved_article_ids=set(), used_account_data=True
    )
    assert draft.outcome == "draft"


def test_finance_may_see_billing_details():
    draft = apply_guardrails(
        make_draft(reply="Your annual fee is $18,500."), "finance", retrieved_article_ids={2}
    )
    assert draft.outcome == "draft"
    assert draft.reply == "Your annual fee is $18,500."
