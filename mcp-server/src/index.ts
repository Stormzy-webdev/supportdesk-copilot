#!/usr/bin/env node
/**
 * Entry point.
 *
 *   node dist/index.js          -> stdio transport (the agent launches us as a subprocess)
 *   node dist/index.js --http   -> Streamable HTTP on $PORT (Docker / cloud)
 *
 * IMPORTANT for stdio: stdout carries the MCP protocol, so all logging must go
 * to stderr (console.error), never console.log.
 */
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { loadConfig } from "./config.js";
import { createPool, dbFromPool } from "./db.js";
import { createHttpApp } from "./http.js";
import { buildServer } from "./server.js";

async function main() {
  const config = loadConfig();
  const pool = createPool(config.databaseUrl);
  const db = dbFromPool(pool);

  const shutdown = async () => {
    await pool.end().catch(() => undefined);
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);

  if (config.transport === "stdio") {
    // The launcher (e.g. the agent) can pin the role with MCP_SESSION_ROLE, so
    // the model can't claim a different caller_role. See getSchoolAccount.ts.
    const server = buildServer(db, { sessionRole: config.sessionRole });
    await server.connect(new StdioServerTransport());
    console.error(`[supportdesk-mcp] running on stdio (session role: ${config.sessionRole ?? "none"})`);
    return;
  }

  if (config.tokens.size === 0) {
    console.error("[supportdesk-mcp] WARNING: no MCP_ROLE_TOKENS / MCP_AUTH_TOKEN set; /mcp is unauthenticated.");
  }
  const app = createHttpApp(db, { tokens: config.tokens });
  app.listen(config.port, () => {
    console.error(`[supportdesk-mcp] HTTP listening on :${config.port} (POST /mcp, GET /healthz)`);
  });
}

main().catch((err: unknown) => {
  console.error("[supportdesk-mcp] failed to start:", err instanceof Error ? err.message : err);
  process.exit(1);
});
