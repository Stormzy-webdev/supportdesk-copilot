# Deploying the MCP server for free (Render + Neon)

This puts the MCP server on the internet as a Streamable HTTP endpoint, backed by a managed Postgres. The agent can then use it from anywhere with `MCP_SERVER_URL`.

**Cost: $0.** Both services are used on their free plans:

| Piece | Service | Free plan (check before you start; free tiers change) |
|---|---|---|
| Postgres | [Neon](https://neon.com/docs/introduction/plans) | No card needed. Storage is capped per project; compute scales to zero after 5 idle minutes. |
| MCP server (Docker) | [Render](https://render.com/docs/free) | Free web service. Spins down after 15 idle minutes, and the next request takes up to about a minute to wake it. |

Google Cloud Run and Fly.io were considered and rejected for this project. Cloud Run needs a billing account with a payment method, and Fly.io has no real free tier for new accounts. To stay at $0, **don't add a payment method to Render or upgrade the plan**.

## 1. Create the database (Neon)

1. Sign up at neon.com and create a project (any region close to you).
2. On the project dashboard, open **Connect**, tick **Connection pooling**, and copy the connection string. It looks like:
   `postgres://user:password@ep-xxx-pooler.region.aws.neon.tech/neondb?sslmode=require`
3. Seed it from your machine. This creates the tables and the fictional data, and it **wipes those tables if they exist**:

   ```bash
   cd mcp-server
   npm ci && npm run build
   DATABASE_URL='postgres://…neon.tech/neondb?sslmode=require' npm run seed
   # Seeded: schools=15, help_articles=25, tickets=30, staff_users=5
   ```

## 2. Make the access tokens

Generate one random token per role. Each token decides the role server-side, so the model can never claim `finance` with a support token.

```bash
node -e "console.log(require('crypto').randomBytes(24).toString('base64url'))"   # run twice
```

Build the server value from them: `MCP_ROLE_TOKENS=support:<token1>,finance:<token2>`. Keep the tokens out of git and treat them like passwords.

## 3. Deploy the server (Render)

1. Sign up at render.com and connect your GitHub account (private repos work).
2. **New, then Blueprint**: pick this repository. Render reads [`render.yaml`](../render.yaml) and proposes one free web service, `supportdesk-mcp`.
3. Fill in the two secret env vars it asks for: `DATABASE_URL` (the Neon string) and `MCP_ROLE_TOKENS`.
4. Deploy. Render builds `mcp-server/Dockerfile` and sets `PORT` itself.
5. Check it:

   ```bash
   curl https://<your-service>.onrender.com/healthz          # {"status":"ok"}
   curl -X POST https://<your-service>.onrender.com/mcp      # 401 without a token
   ```

## 4. Point the agent at it

In your local `.env`:

```bash
MCP_SERVER_URL=https://<your-service>.onrender.com/mcp
MCP_TOKEN_SUPPORT=<token1>
MCP_TOKEN_FINANCE=<token2>
```

Then `python -m agent draft --ticket 1 --role support` runs as before, but the tools come from the deployed server. Leave `MCP_SERVER_URL` empty to go back to launching the server locally.

## Production notes (what I'd change with a budget)

- **Auth.** Static bearer tokens per role are a stand-in. In a real deployment, staff would sign in with the company SSO (OAuth), and the server would look up their role in `staff_users`.
- **Cold starts.** The free plan sleeps when idle. A paid instance, or Cloud Run with min-instances=1, removes the wake-up delay.
- **Database access.** The server connects as the Neon owner role. It should use a read-only Postgres role, since every tool is read-only.
- **Secrets.** Move the tokens to a secret manager and rotate them. The server already compares tokens in constant time and never logs them.
