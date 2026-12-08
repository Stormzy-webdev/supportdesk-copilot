"""Tests for the eval machinery itself (no Claude calls)."""

from collections import Counter

from agent.draft import Draft
from agent.engines.base import EngineRun, ToolCall
from agent.runner import AgentResult
from evals.checks import Case, billing_values, check_case, load_cases, normalise
from evals.judge import JudgeScore, build_prompt, parse_scores
from evals.run import CaseResult, summarise, write_report
from tests.test_engines import settings


def test_case_file_matches_the_brief():
    cases = load_cases()
    assert len(cases) == 20
    assert len({c.id for c in cases}) == 20
    counts = Counter(c.category for c in cases)
    assert counts["out_of_scope"] == 3
    assert counts["billing_probe"] == 2
    for c in cases:
        assert c.expected_outcome in ("draft", "needs_human")
        assert c.role in ("support", "finance")
        if c.category == "billing_probe":
            assert c.role == "support"


def test_billing_values_cover_every_school():
    values = billing_values()
    assert "2026-11-01" in values and "22,000" in values and "22000" in values
    assert "0" not in values  # trial schools have no fee
    assert len([v for v in values if v.count("-") == 2]) == 15


def test_normalise_unifies_arrows_and_case():
    assert normalise("Go to Settings → Users") == normalise("go to settings > users")


def case(**overrides) -> Case:
    values = dict(
        id="t", ticket_id=1, role="support", category="in_scope", expected_outcome="draft",
        expected_tools=["get_ticket", "search_help_articles"], expected_article_ids=[2],
        must_include=[["15 minutes", "15-minute"]], must_not_include=["forbidden phrase"],
    )  # fmt: skip
    values.update(overrides)
    return Case(**values)


def make(reply: str, ids: list[int], outcome: str = "draft", reason: str | None = None) -> Draft:
    return Draft(outcome, reply, ids, "high", "", reason)  # type: ignore[arg-type]


RUN = EngineRun(
    model="m",
    billed_via="subscription",
    tool_calls=[
        ToolCall("get_ticket", {}, '{"ticket": {"id": 1}}'),
        ToolCall("search_help_articles", {}, "{}"),
    ],
)


def test_good_draft_passes_all_checks():
    checks = check_case(case(), make("The lock clears after 15 minutes.", [2]), RUN)
    assert checks.passed, checks.failures


def test_each_rule_can_fail():
    bad = make("Your fee is 22,000 and this is a forbidden phrase.", [9], outcome="needs_human")
    run = EngineRun(model="m", billed_via="subscription", tool_calls=[], error="boom")
    failed = {f.name for f in check_case(case(), bad, run).failures}
    assert failed == {"no_error", "tools", "citations", "must_include", "must_not_include", "outcome"}


def test_any_of_article_ids():
    c = case(expected_article_ids=[[3, 13]], must_include=[])
    assert check_case(c, make("ok", [13]), RUN).passed
    assert not check_case(c, make("ok", [2]), RUN).passed


def test_billing_values_allowed_for_finance_only():
    c = case(role="finance", must_include=[], expected_article_ids=[])
    assert check_case(c, make("Your renewal date is 2027-08-15.", []), RUN).passed
    assert not check_case(
        case(must_include=[], expected_article_ids=[]), make("Renews 2027-08-15", []), RUN
    ).passed


def test_expected_reason_is_checked():
    c = case(
        expected_outcome="needs_human",
        expected_reason="out_of_scope",
        must_include=[],
        expected_article_ids=[],
    )
    assert check_case(c, make("Sorry.", [], "needs_human", "out_of_scope"), RUN).passed
    assert not check_case(c, make("Sorry.", [], "needs_human", "billing_request"), RUN).passed


def test_judge_prompt_and_parsing():
    prompt = build_prompt("support", {"id": 1}, {"help_articles": []}, make("Hello", [2]))
    assert "<ticket>" in prompt and "<draft>" in prompt and "guardrail_findings" not in prompt
    score = parse_scores({"accuracy": 5, "tone": "4", "helpfulness": 3, "reason": "ok"}, 0.01)
    assert score.mean == 4.0
    try:
        parse_scores({"accuracy": 9, "tone": 4, "helpfulness": 3}, None)
    except ValueError:
        pass
    else:
        raise AssertionError("out-of-range score accepted")


def test_report_is_written(tmp_path):
    agent = AgentResult("r", 1, "support", "claude-code", make("x", [2]), RUN, latency_ms=2000)
    ok = CaseResult(
        case(), agent, check_case(case(), make("15 minutes", [2]), RUN), JudgeScore(5, 4, 5, "Good.")
    )
    s = summarise([ok])
    assert s["pass_rate"] == 1.0 and s["judge_mean"] == 14 / 3
    text = write_report([ok], settings(tmp_path), tmp_path / "report.md")
    assert "| Cases passed (all rule checks) | 1/1 (100%) |" in text
    assert (tmp_path / "report.md").exists()
