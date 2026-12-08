"""Engine tests. No Claude calls: one engine is tested on a recorded stream,
the other with a fake Anthropic client and a fake MCP session."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from agent.config import Settings
from agent.engines.anthropic_api import SUBMIT_TOOL, run_loop, to_claude_tools
from agent.engines.claude_code import (
    ClaudeCodeEngine,
    build_command,
    mcp_config,
    parse_stream,
    subscription_env,
)

FIXTURE = Path(__file__).parent / "fixtures" / "claude_stream_ticket2.jsonl"


def settings(tmp_path: Path, **overrides) -> Settings:
    values = dict(
        engine="claude-code",
        model="claude-sonnet-5-5",
        database_url="postgres://x",
        mcp_server_js=tmp_path / "index.js",
        run_log_path=tmp_path / "runs.jsonl",
        claude_bin="claude",
        timeout_s=30,
    )
    values.update(overrides)
    return Settings(**values)


# --- claude-code engine (free) ---------------------------------------------


def test_subscription_env_strips_paid_credentials():
    env = subscription_env({"ANTHROPIC_API_KEY": "sk-ant-x", "ANTHROPIC_AUTH_TOKEN": "t", "PATH": "/bin"})
    assert env == {"PATH": "/bin"}


def test_command_locks_claude_code_down(tmp_path):
    cmd = build_command(settings(tmp_path), "support", 7, tmp_path / "mcp.json")
    assert cmd[cmd.index("--tools") + 1] == ""  # no built-in tools at all
    assert "--strict-mcp-config" in cmd
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    assert all(t.startswith("mcp__supportdesk__") for t in allowed)
    assert "role: support" in cmd[cmd.index("--system-prompt") + 1]


def test_mcp_config_pins_session_role(tmp_path):
    env = mcp_config(settings(tmp_path), "support")["mcpServers"]["supportdesk"]["env"]
    assert env["MCP_SESSION_ROLE"] == "support"


def test_remote_mode_uses_http_with_the_role_token(tmp_path):
    s = settings(tmp_path, mcp_url="https://mcp.example/mcp", mcp_tokens={"support": "tok-s"})
    server = mcp_config(s, "support")["mcpServers"]["supportdesk"]
    assert server == {
        "type": "http",
        "url": "https://mcp.example/mcp",
        "headers": {"Authorization": "Bearer tok-s"},
    }


def test_remote_mode_without_token_for_role_is_an_error(tmp_path):
    s = settings(tmp_path, mcp_url="https://mcp.example/mcp", mcp_tokens={"support": "tok-s"})
    run = ClaudeCodeEngine(s).run(1, "finance")
    assert run.error == "MCP_SERVER_URL is set but MCP_TOKEN_FINANCE is not."


def test_parse_recorded_stream():
    run = parse_stream(FIXTURE.read_text(encoding="utf-8").splitlines(), "claude-sonnet-5-5")
    assert run.error is None
    assert run.tools_called[0] == "get_ticket"
    assert "search_help_articles" in run.tools_called
    assert 7 in run.retrieved_articles()
    assert run.output is not None and run.output["outcome"] == "draft"
    assert 7 in run.output["cited_article_ids"]
    assert run.usage.total_input_tokens > 0 and run.usage.output_tokens > 0
    assert run.cost_usd is not None and run.billed_via == "subscription"


def test_parse_stream_without_result_is_an_error():
    assert parse_stream([], "m").error == "Claude Code produced no result."


def test_missing_build_is_reported(tmp_path):
    run = ClaudeCodeEngine(settings(tmp_path)).run(1, "support")
    assert run.error is not None and "npm run build" in run.error


# --- anthropic-api engine (paid; tested with fakes) -------------------------


def block(**kw):
    return SimpleNamespace(**kw)


class FakeMessages:
    """Replays scripted responses and records every request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.responses.pop(0)


class FakeSession:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        tool = lambda name, props, req: SimpleNamespace(  # noqa: E731
            name=name,
            description=f"{name} tool",
            inputSchema={"type": "object", "properties": props, "required": req},
        )
        return SimpleNamespace(
            tools=[
                tool("get_ticket", {"ticket_id": {"type": "integer"}}, ["ticket_id"]),
                tool("search_help_articles", {"query": {"type": "string"}}, ["query"]),
                tool(
                    "get_school_account",
                    {"school_id": {"type": "integer"}, "caller_role": {"type": "string"}},
                    ["school_id", "caller_role"],
                ),
            ]
        )

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        outputs = {
            "get_ticket": {"ticket": {"id": 1, "school_id": 4}},
            "search_help_articles": {"results": [{"id": 2, "title": "Unlocking"}]},
            "get_school_account": {"school": {"id": 4}},
        }
        return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(outputs[name]))], isError=False)


def response(content, stop_reason="tool_use"):
    usage = SimpleNamespace(
        input_tokens=100, output_tokens=20, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=usage)


DRAFT = {
    "outcome": "draft",
    "needs_human_reason": None,
    "reply": "Unlock it in Settings > Users.",
    "cited_article_ids": [2],
    "confidence": "high",
    "confidence_note": "Article 2 answers it.",
}


def test_tool_conversion_hides_caller_role_and_adds_submit():
    tools = to_claude_tools(asyncio.run(FakeSession().list_tools()).tools)
    school = next(t for t in tools if t["name"] == "get_school_account")
    assert "caller_role" not in school["input_schema"]["properties"]
    assert "caller_role" not in school["input_schema"]["required"]
    assert tools[-1]["name"] == SUBMIT_TOOL and tools[-1]["strict"] is True


def test_run_loop_calls_tools_and_returns_submitted_draft():
    messages = FakeMessages(
        [
            response([block(type="tool_use", id="a", name="get_ticket", input={"ticket_id": 1})]),
            response(
                [
                    block(type="tool_use", id="b", name="search_help_articles", input={"query": "locked"}),
                    # The model tries to claim finance: must be overridden.
                    block(
                        type="tool_use",
                        id="c",
                        name="get_school_account",
                        input={"school_id": 4, "caller_role": "finance"},
                    ),
                ]
            ),
            response([block(type="tool_use", id="d", name=SUBMIT_TOOL, input=DRAFT)]),
        ]
    )
    session = FakeSession()
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))

    run = asyncio.run(run_loop(client, session, "claude-sonnet-5-5", "support", 1))

    assert run.error is None
    assert run.output == DRAFT
    assert run.tools_called == ["get_ticket", "search_help_articles", "get_school_account"]
    assert ("get_school_account", {"school_id": 4, "caller_role": "support"}) in session.calls
    # Both tool results from turn 2 went back in ONE user message.
    last_user = messages.requests[2]["messages"][-1]
    assert [r["tool_use_id"] for r in last_user["content"]] == ["b", "c"]
    # Usage accumulated over 3 calls and priced.
    assert run.usage.input_tokens == 300 and run.usage.output_tokens == 60
    assert run.cost_usd == round((300 * 2.0 + 60 * 10.0) / 1_000_000, 6)
    assert messages.requests[0]["fallbacks"] == "default"


def test_run_loop_handles_refusal():
    messages = FakeMessages([response([], stop_reason="refusal")])
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    run = asyncio.run(run_loop(client, FakeSession(), "claude-sonnet-5-5", "support", 1))
    assert run.output is None and run.error is not None and "refusal" in run.error


def test_api_engine_refuses_to_run_without_key(tmp_path, monkeypatch):
    from agent.engines.anthropic_api import AnthropicApiEngine

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    run = AnthropicApiEngine(settings(tmp_path, engine="anthropic-api")).run(1, "support")
    assert run.error is not None and "ANTHROPIC_API_KEY" in run.error
