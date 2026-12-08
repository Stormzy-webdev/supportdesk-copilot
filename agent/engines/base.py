"""What every engine returns, so the rest of the agent doesn't care which one ran."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from agent.draft import Role

# MCP tool names as the server defines them.
MCP_TOOLS = ("search_help_articles", "get_school_account", "list_open_tickets", "get_ticket")


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    output: str = ""
    is_error: bool = False


@dataclass
class Usage:
    input_tokens: int = 0  # uncached input
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_input_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass
class EngineRun:
    """Raw result of one engine run, before guardrails."""

    model: str
    billed_via: Literal["subscription", "api"]
    tool_calls: list[ToolCall] = field(default_factory=list)
    output: dict[str, Any] | None = None  # the model's structured draft
    usage: Usage = field(default_factory=Usage)
    # Reported by Claude Code; for the API engine we compute it from pricing.py.
    cost_usd: float | None = None
    error: str | None = None

    @property
    def tools_called(self) -> list[str]:
        return [c.name for c in self.tool_calls]

    @property
    def used_account_data(self) -> bool:
        return any(c.name == "get_school_account" and not c.is_error for c in self.tool_calls)

    def retrieved_articles(self) -> dict[int, dict[str, Any]]:
        """Articles returned by search_help_articles in this run, by id."""
        articles: dict[int, dict[str, Any]] = {}
        for call in self.tool_calls:
            if call.name != "search_help_articles" or call.is_error:
                continue
            try:
                for article in json.loads(call.output).get("results", []):
                    articles[int(article["id"])] = article
            except (ValueError, KeyError, TypeError, AttributeError):
                continue  # not JSON (e.g. an error message): nothing retrieved
        return articles


class Engine(Protocol):
    name: str

    def run(self, ticket_id: int, role: Role) -> EngineRun: ...
