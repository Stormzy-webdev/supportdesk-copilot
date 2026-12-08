"""Engine 1 (default, free): run Claude through Claude Code in headless mode.

`claude -p` uses the Claude subscription you're logged into, so runs cost $0
extra (they count toward your plan's usage limits). Claude Code acts as the MCP
client: we give it ONLY our MCP server, disable all of its built-in tools
(no shell, no file access), replace its system prompt with ours, and ask for
output matching DRAFT_SCHEMA.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from agent.config import Settings
from agent.draft import DRAFT_SCHEMA, Role
from agent.engines.base import MCP_TOOLS, EngineRun, ToolCall
from agent.prompts import system_prompt, user_prompt

SERVER_NAME = "supportdesk"
TOOL_PREFIX = f"mcp__{SERVER_NAME}__"  # how Claude Code names MCP tools

# Env vars that would make Claude Code bill an API account instead of using the
# subscription. We strip them from the subprocess so a key sitting in .env can
# never be used by accident. This is what keeps the default engine free.
PAID_AUTH_ENV_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def subscription_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    for var in PAID_AUTH_ENV_VARS:
        env.pop(var, None)
    return env


def mcp_config(settings: Settings, role: Role) -> dict[str, Any]:
    if settings.mcp_url:
        # Remote (deployed) server: the bearer token decides the role server-side.
        return {
            "mcpServers": {
                SERVER_NAME: {
                    "type": "http",
                    "url": settings.mcp_url,
                    "headers": {"Authorization": f"Bearer {settings.mcp_token(role)}"},
                }
            }
        }
    return {
        "mcpServers": {
            SERVER_NAME: {
                "command": "node",
                "args": [str(settings.mcp_server_js)],
                "env": {
                    "DATABASE_URL": settings.database_url,
                    # PERMISSION: pin the session role in the MCP server, so even a
                    # prompt-injected model can't call get_school_account as finance.
                    "MCP_SESSION_ROLE": role,
                },
            }
        }
    }


def build_command(settings: Settings, role: Role, ticket_id: int, mcp_config_path: Path) -> list[str]:
    claude = shutil.which(settings.claude_bin) or settings.claude_bin
    return [
        claude,
        "-p",
        user_prompt(ticket_id),
        "--output-format",
        "stream-json",
        "--verbose",  # required for stream-json; gives us every tool call
        "--model",
        settings.model,
        "--system-prompt",
        system_prompt(role),
        "--mcp-config",
        str(mcp_config_path),
        "--strict-mcp-config",  # ignore any other MCP servers you have configured
        "--tools",
        "",  # disable ALL built-in tools (Bash, file edits, web...)
        "--allowedTools",
        ",".join(TOOL_PREFIX + t for t in MCP_TOOLS),
        "--json-schema",
        json.dumps(DRAFT_SCHEMA),
        "--no-session-persistence",
    ]


def parse_stream(lines: list[str], model: str) -> EngineRun:
    """Turn Claude Code's stream-json output into an EngineRun."""
    run = EngineRun(model=model, billed_via="subscription")
    calls_by_id: dict[str, ToolCall] = {}
    result_event: dict[str, Any] | None = None

    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "assistant":
            for block in event["message"].get("content", []):
                if block.get("type") == "tool_use" and block["name"].startswith(TOOL_PREFIX):
                    new_call = ToolCall(name=block["name"][len(TOOL_PREFIX) :], input=block.get("input", {}))
                    calls_by_id[block["id"]] = new_call
                    run.tool_calls.append(new_call)
        elif kind == "user":
            content = event["message"].get("content", [])
            for block in content if isinstance(content, list) else []:
                call = calls_by_id.get(block.get("tool_use_id", ""))
                if block.get("type") == "tool_result" and call is not None:
                    call.output = _text_of(block.get("content"))
                    call.is_error = bool(block.get("is_error"))
        elif kind == "result":
            result_event = event

    if result_event is None:
        run.error = "Claude Code produced no result."
        return run

    # Token usage across every model Claude Code used in this run.
    for stats in (result_event.get("modelUsage") or {}).values():
        run.usage.input_tokens += stats.get("inputTokens", 0)
        run.usage.output_tokens += stats.get("outputTokens", 0)
        run.usage.cache_read_tokens += stats.get("cacheReadInputTokens", 0)
        run.usage.cache_write_tokens += stats.get("cacheCreationInputTokens", 0)
    run.cost_usd = result_event.get("total_cost_usd")

    if result_event.get("is_error"):
        run.error = f"Claude Code error: {result_event.get('subtype')}: {result_event.get('result', '')}"[
            :500
        ]
    elif isinstance(result_event.get("structured_output"), dict):
        run.output = result_event["structured_output"]
    else:
        run.error = "Claude Code returned no structured output."
    return run


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


class ClaudeCodeEngine:
    name = "claude-code"

    def __init__(self, settings: Settings):
        self.settings = settings

    def run(self, ticket_id: int, role: Role) -> EngineRun:
        if not self.settings.mcp_url and not self.settings.mcp_server_js.exists():
            return EngineRun(
                model=self.settings.model,
                billed_via="subscription",
                error=f"MCP server not built: {self.settings.mcp_server_js} missing. "
                "Run `npm run build` in mcp-server/.",
            )
        try:
            config = mcp_config(self.settings, role)
        except ValueError as exc:
            return EngineRun(model=self.settings.model, billed_via="subscription", error=str(exc))
        # Run in an empty temp dir so Claude Code doesn't pick up this repo's
        # (or any) project files and instructions. The dir (and the MCP config,
        # which may hold a bearer token) is deleted when the run ends.
        with tempfile.TemporaryDirectory(prefix="supportdesk-") as workdir:
            config_path = Path(workdir) / "mcp.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            try:
                proc = subprocess.run(
                    build_command(self.settings, role, ticket_id, config_path),
                    cwd=workdir,
                    env=subscription_env(),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=self.settings.timeout_s,
                )
            except FileNotFoundError:
                return EngineRun(
                    model=self.settings.model,
                    billed_via="subscription",
                    error=f"`{self.settings.claude_bin}` not found. Install Claude Code and run `claude` once to log in.",
                )
            except subprocess.TimeoutExpired:
                return EngineRun(
                    model=self.settings.model,
                    billed_via="subscription",
                    error=f"Timed out after {self.settings.timeout_s}s.",
                )

        run = parse_stream(proc.stdout.splitlines(), self.settings.model)
        if run.error and proc.returncode != 0 and proc.stderr.strip():
            run.error += f" (stderr: {proc.stderr.strip()[:300]})"
        return run
