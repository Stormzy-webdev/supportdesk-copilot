"""Settings from environment variables (and .env, which is git-ignored)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

# The default model, overridable with ANTHROPIC_MODEL.
DEFAULT_MODEL = "claude-sonnet-5-5"

ENGINES = ("claude-code", "anthropic-api")


@dataclass(frozen=True)
class Settings:
    engine: str
    model: str
    database_url: str
    # Path to the compiled MCP server (mcp-server/dist/index.js).
    mcp_server_js: Path
    run_log_path: Path
    claude_bin: str
    timeout_s: int


def load_settings(engine: str | None = None) -> Settings:
    load_dotenv(REPO_ROOT / ".env")
    chosen = engine or os.environ.get("AGENT_ENGINE", "claude-code")
    if chosen not in ENGINES:
        raise ValueError(f"Unknown engine {chosen!r}. Choose one of: {', '.join(ENGINES)}.")
    return Settings(
        engine=chosen,
        model=os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL,
        database_url=os.environ.get(
            "DATABASE_URL", "postgres://supportdesk:supportdesk@localhost:5432/supportdesk"
        ),
        mcp_server_js=Path(os.environ.get("MCP_SERVER_JS", REPO_ROOT / "mcp-server" / "dist" / "index.js")),
        run_log_path=Path(os.environ.get("RUN_LOG_PATH", REPO_ROOT / "logs" / "runs.jsonl")),
        claude_bin=os.environ.get("CLAUDE_BIN", "claude"),
        timeout_s=int(os.environ.get("AGENT_TIMEOUT_S", "300")),
    )
