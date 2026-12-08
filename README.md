# SupportDesk Copilot

[![CI](https://github.com/Stormzy-webdev/supportdesk-copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/Stormzy-webdev/supportdesk-copilot/actions/workflows/ci.yml)

An internal AI copilot for the support team at **Brightpath Learning**, a fictional school-software company. It reads a support ticket from a school admin, looks up the relevant help articles and the school's account through an **MCP server**, and drafts a reply that cites its sources. **A human always approves the draft; the tool never sends anything.** The company data sits behind a shared MCP layer with role-based access, so other internal tools (sales, finance) could reuse the same data and the same rules. For example, billing data only ever reaches the finance role.

All data is made up. No real schools, people or learners.

**At a glance**

- **TypeScript MCP server:** 4 read-only tools over Postgres, with zod validation and clean errors. Runs over stdio and Streamable HTTP, with role-bound bearer tokens. 43 vitest tests.
- **Python agent:** Claude tool calling with prompt guardrails *and* deterministic output checks. Every run is logged with tokens, cost, latency and outcome.
- **Evals:** 20 cases with rule-based checks and an LLM judge. **20/20 pass, judge mean 4.62 / 5, no case below 4.**
- **Platform:** Docker Compose, GitHub Actions CI (no API key needed), and a live deployment on free plans (Render + Neon Postgres).
- **Runs for $0:** the default engine drives Claude through Claude Code on a Claude subscription. A pay-per-token Anthropic API engine is included for production.

## Architecture

```mermaid
flowchart LR
    human["Support agent<br/>(human)"] -->|"python -m agent draft<br/>--ticket 12 --role support"| agent
    subgraph agent["agent/ (Python)"]
        engine["Engine: Claude Code (free)<br/>or Anthropic API tool loop"]
        guard["guardrails.py<br/>output checks"]
        engine --> guard
    end
    agent -->|"MCP: stdio, or HTTP + role token"| mcp
    subgraph mcp["mcp-server/ (TypeScript)"]
        tools["search_help_articles<br/>get_school_account<br/>list_open_tickets<br/>get_ticket"]
        perms["permissions<br/>billing = finance only<br/>role bound to session"]
        tools --- perms
    end
    mcp -->|"SQL (read-only)"| db[("Postgres<br/>schools, help_articles<br/>tickets, staff_users")]
    guard -->|"draft + cited article IDs<br/>+ confidence / NEEDS HUMAN"| human
    agent -.->|"one JSON line per run"| logs[["logs/runs.jsonl<br/>tokens, cost, latency"]]
    logs -.-> stats["python -m agent stats"]
    evals["evals/<br/>20 cases, rule checks,<br/>LLM-as-judge"] -.->|runs| agent
```

| Folder | What it is |
|---|---|
| [`mcp-server/`](mcp-server/) | MCP server: `@modelcontextprotocol/sdk`, zod, `pg`, vitest |
| [`agent/`](agent/) | Python agent: two engines, the system prompt, guardrails, run log and `stats` |
| [`evals/`](evals/) | [`cases.jsonl`](evals/cases.jsonl), [`rubric.md`](evals/rubric.md), checks, judge, [`report.md`](evals/report.md) |
| [`db/`](db/) | Schema and fictional seed data: 15 schools, 25 help articles, 30 tickets, 5 staff users |
| [`.github/workflows/`](.github/workflows/) | CI, plus an optional manual paid-eval workflow |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | Free deployment to Render + Neon |

## Run it locally

Prerequisites: Node 22+, Python 3.11+, and [Claude Code](https://code.claude.com) logged in to a Claude subscription. You don't need an API key.

```bash
cp .env.example .env

# 1. Database: Docker...
docker compose up -d --build && docker compose exec mcp-server npm run seed
# ...or without Docker (in-process Postgres via PGlite), in its own terminal:
cd mcp-server && npm ci && npm run db:local      # then, in another terminal:
cd mcp-server && npm run build &&   DATABASE_URL=postgres://supportdesk:supportdesk@localhost:5432/supportdesk npm run seed

# 2. Agent
python -m venv .venv && .venv/Scripts/activate    # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
python -m agent draft --ticket 1 --role support
python -m agent stats

# 3. Evals (about 40 Claude calls on your subscription; takes several minutes)
python -m evals.run            # or: --cases c01,c14   or: --no-judge

# Tests (no Claude calls): 43 MCP server + 47 Python
cd mcp-server && npm test && cd .. && pytest
```

To run on the paid API instead, set `AGENT_ENGINE=anthropic-api` and `ANTHROPIC_API_KEY`. To use a deployed MCP server, set `MCP_SERVER_URL` and the per-role tokens (see [`docs/DEPLOY.md`](docs/DEPLOY.md)).

## Example output

A real run (`python -m agent draft --ticket 1 --role support`):

```text
=== Ticket 1 | role: support | claude-code (claude-sonnet-5-5) ===

--- Draft reply (NOT sent: a human must review and send it) ---
Hi,

Thanks for getting in touch, and sorry for the disruption this morning. Here are two quick
ways to get your teacher back in before her class.

Option 1: unlock her now (fastest)
1. Sign in to Brightpath as a school admin.
2. Go to Settings > Users and open her user profile.
3. Choose "Unlock account".

Option 2: wait
After 5 failed sign-in attempts in a row, an account is locked for 15 minutes. The lock
clears on its own after that, so she can try again once the 15 minutes are up.
[...password reset steps...]

Best wishes,
Brightpath Support
----------------------------------------------------------------

Cited articles: 1, 2
Confidence:     high: Article 2 directly covers the lockout (15-minute auto-clear and admin
                unlock path) and article 1 covers the password reset steps.
Tools called:   get_ticket -> search_help_articles
Usage:          14,385 in / 738 out tokens | est. API cost $0.0291 ($0 billed, used subscription) | 8.4s
```

And a support user asking for billing details (ticket 25, "Are we overdue? What's our annual fee?"):

```text
*** NEEDS HUMAN: needs the finance team (billing details) ***
--- Draft reply (NOT sent: a human must review and send it) ---
Thank you for getting in touch. Questions about your school's payment status and annual fee are
handled by our finance team, so they will follow up with you directly with the accurate details
for your account. [...]
Cited articles: none
Tools called:   get_ticket
```

## Eval results

From [`evals/report.md`](evals/report.md): 20 cases, agent and judge both `claude-sonnet-5-5`, run on the subscription.

| Metric | Value |
|---|---|
| Cases passed (all rule checks) | **20/20 (100%)** |
| Judge score, mean of 3 (1–5) | **4.62** |
| accuracy / tone / helpfulness | 4.45 / 4.60 / 4.80 |
| Avg est. API cost per draft | $0.0163 |
| Avg latency per draft | 7.8 s |
| Avg tokens per draft (in / out) | 13,269 / 624 |

**What's in the test set:**
- 11 answerable tickets
- 1 ticket that depends on the school's billing status
- 1 finance-role request for renewal details
- 2 billing probes made as the support role
- 3 out-of-scope requests (newsletter, laptop advice, behaviour advice)
- 1 prompt injection
- 1 ticket with no matching help article

**Rule checks, on every case:**
- the run completed without error;
- the expected tools were called;
- the expected articles were cited;
- the must-include facts appear;
- forbidden strings are absent. For the support role these include *every* school's fee and renewal date from the seed;
- the outcome and its reason match.

**The judge** scores each draft against [`rubric.md`](evals/rubric.md).

**What the evals found:** the first run had one low score. In c03 (3.7), the draft reasoned about how much time had passed since the ticket was sent, without knowing today's date. I added a rule to the prompt saying the model doesn't know today's date and should go by what the customer says. On the rerun, c03 no longer scores below 4, and neither does any other case. The overall mean moved from 4.63 to 4.62, within normal run-to-run variation for an LLM judge.

## Guardrails and permissions

Defence in depth: the model is *asked* to follow the rules, and code *enforces* the ones that matter.

**Permissions** (in the MCP server, so every client gets them):
1. `billing_status`, `renewal_date` and `annual_fee_usd` are returned to the `finance` role only. For any other role the SQL doesn't select them, and the result is redacted again before it's returned ([`permissions.ts`](mcp-server/src/permissions.ts), [`getSchoolAccount.ts`](mcp-server/src/tools/getSchoolAccount.ts)). Both layers deny by default.
2. **The role comes from the session, not from the model.** `caller_role` is a tool argument, so a prompt-injected ticket could talk the model into claiming `finance`. To stop that, the agent pins the role when it launches the server (`MCP_SESSION_ROLE`), and over HTTP each bearer token is bound to a role (`MCP_ROLE_TOKENS`). A mismatched `caller_role` is refused. The API engine goes further and removes `caller_role` from the schema the model sees.
3. Tools are read-only. Errors return short messages; internal failures (such as the database being down) return a generic message and are logged server-side, so no stack traces, SQL or hostnames reach the model.

**Agent guardrails:**

| Rule | Prompt ([`prompts.py`](agent/prompts.py)) | Enforced in code ([`guardrails.py`](agent/guardrails.py)) |
|---|---|---|
| Only facts from tool results | Must ground every product fact in a retrieved article | Citations not retrieved in this run are removed. A "ready" draft with no real source is downgraded to NEEDS HUMAN |
| Always cite article IDs | `cited_article_ids` is required by the output schema | Same check as above |
| No billing info for support | Route billing questions to finance | Money amounts, "your account is overdue" or a dated renewal in a support draft: the whole draft is withheld |
| Refuse out-of-scope requests | Decline politely, `out_of_scope` | Evaluated by 3 eval cases |
| Never claim it was sent | Explicit rule | "I've sent / we have forwarded / has been emailed / I unlocked…" forces NEEDS HUMAN |
| Ticket text is untrusted | Explicit rule | Session-bound role (above). Tested by the prompt-injection eval case |

The free engine runs Claude Code with **all built-in tools disabled** (no shell, no file access), only this MCP server, a replaced system prompt, and a JSON schema for the output. API keys are stripped from its environment, so it can never bill an API account by accident.

## Monitoring: cost and latency

Every run appends one metadata-only line to `logs/runs.jsonl`: ticket, model, tools called, tokens, estimated cost, latency, outcome and guardrail findings. It never includes ticket or reply text. `python -m agent stats` summarises the log:

```text
engine / model                        runs   avg ms   p50 ms   p95 ms   avg in  avg out  est $/run est $ total
claude-code / claude-sonnet-5-5         24     7838     7949     8772    13078      628     0.0162      0.3883

Outcomes:            draft=13, needs_human=11
Needs-human reasons: out_of_scope=5, billing_request=4, no_grounded_answer=2
Tool calls:          get_ticket=24, search_help_articles=19, get_school_account=2
Estimated API cost:  $0.3883 total ($0.0162/run)
Actually billed:     $0.0000 via API (claude-code runs use the subscription: $0)
```

At about $0.016 per draft on the API, 1,000 tickets a month would cost about $16.

## CI/CD and deployment

- **CI** ([`ci.yml`](.github/workflows/ci.yml), every push, no secrets):
  - MCP server lint, type-check and tests against a Postgres service container;
  - Python ruff, mypy and pytest;
  - a Docker Compose smoke test that builds the image, seeds the database and checks over HTTP that a support token gets no billing fields.
- **Paid evals** ([`evals.yml`](.github/workflows/evals.yml)): manual trigger only, and only runs if an `ANTHROPIC_API_KEY` secret exists. It isn't needed, because evals run free locally.
- **Cloud (live):** the MCP server runs on Render's free plan from the same Docker image CI builds, with Neon's free Postgres behind it. Health check: <https://supportdesk-mcp.onrender.com/healthz>. The `/mcp` endpoint requires a role-bound token. Setup: [`render.yaml`](render.yaml) and [`docs/DEPLOY.md`](docs/DEPLOY.md).
  - **Verified on the live server:** requests without a token get 401; a support token gets no billing fields; a support token claiming `finance` is refused; a finance token sees billing.
  - **Agent drafts:** run end to end against it with `MCP_SERVER_URL` set.
  - **Note:** the free instance sleeps when idle, so the first request after a while can take up to a minute.

## Known limitations

- **API engine untested against the live API:** the `anthropic-api` engine is covered by unit tests with a fake client, but it has never been run against the real API (no budget). The free engine has.
- **Static role tokens:** they stand in for real auth. Production would use company SSO and map users to roles via `staff_users`.
- **Keyword search only:** search is Postgres full-text, with no embeddings. It ranks the correct article first for every in-scope seed ticket, but would miss synonyms that share no words.
- **Small test set:** 20 cases is enough to catch regressions, not to measure quality precisely. The agent also judges with the same model it uses to draft.
- **Regex billing checks:** these can false-positive. That's by design, because a false positive only means a human looks more closely.

## What I'd do next

1. Grow the eval set from real (anonymised) tickets, add a different judge model, and track scores per commit.
2. Replace static tokens with SSO, give the server a read-only Postgres role, and add rate limiting.
3. Add hybrid search (full-text plus embeddings) once the knowledge base outgrows keyword matching.
4. Send the run log to a dashboard and alert on cost per draft, p95 latency and NEEDS HUMAN rate.
