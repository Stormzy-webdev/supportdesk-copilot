"""Engine 2 (opt-in, PAID): Claude API tool calling with the Anthropic SDK.

This is the "production" version of the agent: our own tool-calling loop,
talking to the MCP server through the official MCP Python client. It needs
ANTHROPIC_API_KEY and is billed per token, so it is never the default.
Select it with AGENT_ENGINE=anthropic-api or --engine anthropic-api.

The loop (see run_loop):
  1. Send the ticket id, system prompt and tools to Claude.
  2. For each tool_use block Claude returns, call the MCP tool and send back the
     result as a tool_result.
  3. Repeat until Claude calls `submit_draft`, our local "final answer" tool.
     Its strict schema guarantees we get a well-formed draft back.
"""

from __future__ import annotations

import asyncio
import copy
import os
from typing import Any

from agent.config import Settings
from agent.draft import DRAFT_SCHEMA, Role
from agent.engines.base import EngineRun, ToolCall
from agent.pricing import estimate_cost_usd
from agent.prompts import SUBMIT_INSTRUCTION, system_prompt, user_prompt

MAX_TURNS = 10
SUBMIT_TOOL = "submit_draft"

# Server-side refusal fallback (beta): if the model declines on a safety
# classifier, the API retries on a fallback model inside the same call.
# Not every model supports it, so we only send it for these.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MODELS_WITH_FALLBACKS = {
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
}


def to_claude_tools(mcp_tools: list[Any]) -> list[dict[str, Any]]:
    """Convert MCP tool definitions to Claude API tool definitions.

    PERMISSION: we remove `caller_role` from get_school_account's schema so the
    model can't choose it at all; execute_tool() fills in the real role.
    """
    tools = []
    for t in mcp_tools:
        schema = copy.deepcopy(t.inputSchema)
        if t.name == "get_school_account":
            schema.get("properties", {}).pop("caller_role", None)
            schema["required"] = [r for r in schema.get("required", []) if r != "caller_role"]
        tools.append({"name": t.name, "description": t.description or "", "input_schema": schema})
    tools.append(
        {
            "name": SUBMIT_TOOL,
            "description": "Submit your final draft. Call exactly once, at the end.",
            "input_schema": DRAFT_SCHEMA,
            "strict": True,
        }
    )
    return tools


async def execute_tool(session: Any, name: str, args: dict[str, Any], role: Role) -> ToolCall:
    if name == "get_school_account":
        args = {**args, "caller_role": role}  # trusted role, never the model's choice
    result = await session.call_tool(name, args)
    text = "\n".join(getattr(c, "text", "") for c in getattr(result, "content", []) or [])
    return ToolCall(name=name, input=args, output=text, is_error=bool(getattr(result, "isError", False)))


async def run_loop(client: Any, session: Any, model: str, role: Role, ticket_id: int) -> EngineRun:
    """The manual tool-calling loop. `client` is an AsyncAnthropic, `session` an MCP ClientSession.

    Both are passed in so unit tests can substitute fakes (no network, no cost).
    """
    run = EngineRun(model=model, billed_via="api")
    tools = to_claude_tools((await session.list_tools()).tools)
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt(ticket_id)}]
    extra: dict[str, Any] = {}
    if model in MODELS_WITH_FALLBACKS:
        extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    for _ in range(MAX_TURNS):
        response = await client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=system_prompt(role) + "\n\n" + SUBMIT_INSTRUCTION,
            tools=tools,
            messages=messages,
            output_config={"effort": "medium"},
            **extra,
        )
        _add_usage(run, response.usage)

        if response.stop_reason == "refusal":
            run.error = "The model declined this request (refusal)."
            break

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        submit = next((b for b in tool_uses if b.name == SUBMIT_TOOL), None)
        if submit is not None:
            run.output = dict(submit.input)
            break

        # Keep the full assistant content (including any thinking blocks) in history.
        messages.append({"role": "assistant", "content": response.content})
        if not tool_uses:
            # Model stopped without submitting: remind it once per turn.
            messages.append({"role": "user", "content": SUBMIT_INSTRUCTION})
            continue

        # Run all requested tools, then return all results in ONE user message.
        results = []
        for block in tool_uses:
            call = await execute_tool(session, block.name, dict(block.input), role)
            run.tool_calls.append(call)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": call.output,
                    "is_error": call.is_error,
                }
            )
        messages.append({"role": "user", "content": results})
    else:
        run.error = f"No draft submitted within {MAX_TURNS} turns."

    run.cost_usd = estimate_cost_usd(
        model,
        run.usage.input_tokens,
        run.usage.output_tokens,
        run.usage.cache_read_tokens,
        run.usage.cache_write_tokens,
    )
    return run


def _add_usage(run: EngineRun, usage: Any) -> None:
    run.usage.input_tokens += getattr(usage, "input_tokens", 0) or 0
    run.usage.output_tokens += getattr(usage, "output_tokens", 0) or 0
    run.usage.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
    run.usage.cache_write_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0


class AnthropicApiEngine:
    name = "anthropic-api"

    def __init__(self, settings: Settings):
        self.settings = settings

    def run(self, ticket_id: int, role: Role) -> EngineRun:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return EngineRun(
                model=self.settings.model,
                billed_via="api",
                error="ANTHROPIC_API_KEY is not set. The anthropic-api engine is paid; "
                "use the default claude-code engine to run for free.",
            )
        return asyncio.run(self._run(ticket_id, role))

    async def _run(self, ticket_id: int, role: Role) -> EngineRun:
        # Imported here so the free engine and the unit tests don't need them.
        from anthropic import AsyncAnthropic
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        if self.settings.mcp_url:
            # Remote (deployed) server: the bearer token decides the role server-side.
            headers = {"Authorization": f"Bearer {self.settings.mcp_token(role)}"}
            async with (
                create_mcp_http_client(headers=headers) as http,
                streamable_http_client(self.settings.mcp_url, http_client=http) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                return await run_loop(AsyncAnthropic(), session, self.settings.model, role, ticket_id)

        server = StdioServerParameters(
            command="node",
            args=[str(self.settings.mcp_server_js)],
            env={
                **{k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "HOME", "USERPROFILE")},
                "DATABASE_URL": self.settings.database_url,
                "MCP_SESSION_ROLE": role,  # second layer: the server enforces the role too
            },
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return await run_loop(AsyncAnthropic(), session, self.settings.model, role, ticket_id)
