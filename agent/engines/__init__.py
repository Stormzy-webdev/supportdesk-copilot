from __future__ import annotations

from agent.config import Settings
from agent.engines.base import Engine


def make_engine(settings: Settings) -> Engine:
    if settings.engine == "anthropic-api":
        from agent.engines.anthropic_api import AnthropicApiEngine

        return AnthropicApiEngine(settings)
    from agent.engines.claude_code import ClaudeCodeEngine

    return ClaudeCodeEngine(settings)
