# SupportDesk Copilot

> **Status: Phase 1 of 3.** Database, MCP server, tests and Docker are done. The agent, evals, CI and cloud deployment are coming next. Sections marked _(Phase 2/3)_ are placeholders.

An internal AI copilot for the support team at **Brightpath Learning**, a fictional school-software company. It reads a support ticket from a school admin, looks up the relevant help articles and the school's account, and drafts a reply that cites its sources. **A human always approves the draft; the tool never sends anything itself.** Company knowledge sits behind an MCP server, so other internal tools (sales, finance) can reuse the same data layer and the same access rules. Billing data, for example, is only ever returned to the finance role.

All data is made up. No real schools, people or learners.

## Architecture

```mermaid
flowchart LR
    human["Support agent (human)"] -->|"python -m agent draft --ticket 12"| agent
    subgraph agent["agent/ (Python, Phase 2)"]
        claude["Claude + tool calling<br/>guardrails, run logging"]
    end
    agent -->|"MCP (stdio or Streamable HTTP)"| mcp
    subgraph mcp["mcp-server/ (TypeScript)"]
        tools["search_help_articles<br/>get_school_account<br/>list_open_tickets<br/>get_ticket"]
        perms["permissions.ts<br/>billing = finance only"]
        tools --- perms
    end
    mcp -->|SQL, read-only| db[("Postgres<br/>schools · help_articles<br/>tickets · staff_users")]
    agent -->|draft + cited article IDs| human
    agent -.->|one JSON line per run| logs[["logs/runs.jsonl<br/>tokens · cost · latency"]]
    evals["evals/ (Phase 2)<br/>rule checks + LLM-as-judge"] -.-> agent
```

| Folder | What it is |
|---|---|
| [`db/`](db/) | Postgres schema and fictional seed data: 15 schools, 25 help articles, 30 tickets, 5 staff users |
| [`mcp-server/`](mcp-server/) | TypeScript MCP server (`@modelcontextprotocol/sdk`, zod, vitest) |
| `agent/` | _(Phase 2)_ Python agent using the Anthropic SDK |
| `evals/` | _(Phase 2)_ 20-case test set, rule-based checks, LLM-as-judge |
| `.github/workflows/` | _(Phase 2)_ CI |

## MCP tools

| Tool | Input | Returns |
|---|---|---|
| `search_help_articles` | `query` | Top 5 articles (id, title, product area, body), ranked by Postgres full-text search |
| `get_school_account` | `school_id`, `caller_role` (`support` \| `finance`) | Name, plan, account manager; billing fields **only for finance** |
| `list_open_tickets` | `limit` (1–50, default 10) | Open and pending tickets, oldest first |
| `get_ticket` | `ticket_id` | The full ticket and its school |

All tools are read-only and validate their input with zod. Errors come back as short messages (`Ticket 999 not found.`). An unexpected failure such as the database being down returns a generic message, and the details go to the server log, so stack traces and hostnames never reach the model.

## Run it locally

**With Docker:**

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec mcp-server npm run seed   # creates tables + fake data
curl localhost:3000/healthz                    # {"status":"ok"}
```

The MCP endpoint is `POST http://localhost:3000/mcp` (Streamable HTTP). If `MCP_AUTH_TOKEN` is set, clients must send `Authorization: Bearer <token>`.

**MCP server tests (no Docker or database needed):**

```bash
cd mcp-server
npm ci
npm test          # vitest, runs against PGlite (Postgres compiled to WASM, in-process)
npm run lint && npm run typecheck
```

Set `TEST_DATABASE_URL` to run the same tests against a real Postgres. CI does this. **That database gets wiped.**

**Use the server over stdio** (e.g. from an MCP client or the agent): `npm run build`, then run `node mcp-server/dist/index.js` with `DATABASE_URL` set.

## Example output

_(Phase 2)_

## Eval results

_(Phase 2)_

## Guardrails and permissions

**Permissions (done):** `billing_status`, `renewal_date` and `annual_fee_usd` are visible to the `finance` role only. The rule is enforced in two layers in [`mcp-server/src/permissions.ts`](mcp-server/src/permissions.ts) and [`getSchoolAccount.ts`](mcp-server/src/tools/getSchoolAccount.ts):

1. For any other role, the SQL query doesn't select the billing columns, so the values never leave Postgres.
2. Every result is redacted again before it is returned, in case the query changes later.

Both layers deny by default: any role other than exactly `finance` gets the redacted view. A test runs over the real MCP protocol for every school and checks that a support caller receives neither the billing keys nor any of the billing values.

**Agent guardrails:** _(Phase 2)_ grounded answers only, article citations, no billing info for support, refusing out-of-scope requests, never claiming a reply was sent.

## Known limitations

- `caller_role` is passed in by the caller and trusted. In a real deployment the role should come from the authenticated user (e.g. SSO, then a lookup in `staff_users`), not from a tool argument. HTTP mode currently has one shared bearer token.
- Search is Postgres full-text search with no embeddings. It works well for this knowledge base (the correct article ranks first for every in-scope seed ticket), but it won't match synonyms that share no words.

## What I'd do next

_(Phase 3)_
