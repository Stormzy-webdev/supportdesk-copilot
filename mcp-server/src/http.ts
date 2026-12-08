import { timingSafeEqual } from "node:crypto";
import { createMcpExpressApp } from "@modelcontextprotocol/sdk/server/express.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import type { Express, NextFunction, Request, Response } from "express";
import type { TokenRoles } from "./config.js";
import type { Db } from "./db.js";
import type { Role } from "./permissions.js";
import { buildServer } from "./server.js";

export interface HttpOptions {
  /**
   * Accepted bearer tokens and the role each one authenticates as.
   * If empty or omitted, /mcp is open (fine on localhost, not in the cloud).
   */
  tokens?: TokenRoles;
  host?: string;
}

function tokensMatch(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  // timingSafeEqual avoids leaking how many characters matched via response time.
  return a.length === b.length && timingSafeEqual(a, b);
}

/**
 * Check the bearer token. On success, store the role the token is bound to
 * (if any) in res.locals.sessionRole, so the MCP server can enforce it.
 */
function requireBearer(tokens: TokenRoles) {
  return (req: Request, res: Response, next: NextFunction) => {
    const header = req.header("authorization") ?? "";
    const given = header.startsWith("Bearer ") ? header.slice("Bearer ".length) : "";
    for (const [token, role] of tokens) {
      if (tokensMatch(given, token)) {
        res.locals.sessionRole = role ?? undefined;
        next();
        return;
      }
    }
    res.status(401).json({ jsonrpc: "2.0", error: { code: -32001, message: "Unauthorized" }, id: null });
  };
}

/**
 * Express app serving MCP over Streamable HTTP at POST /mcp.
 *
 * Runs in *stateless* mode: each request gets a fresh McpServer + transport.
 * That fits Cloud Run / Fly.io, where any instance may receive any request and
 * instances scale to zero. Our tools are simple request/response lookups, so we
 * don't need server-side sessions.
 */
export function createHttpApp(db: Db, options: HttpOptions = {}): Express {
  const app = createMcpExpressApp({ host: options.host ?? "0.0.0.0" });

  // Health check for Docker / the cloud platform. Also confirms the DB is reachable.
  app.get("/healthz", async (_req, res) => {
    try {
      await db.query("SELECT 1");
      res.json({ status: "ok" });
    } catch {
      res.status(503).json({ status: "db_unavailable" });
    }
  });

  if (options.tokens && options.tokens.size > 0) {
    app.use("/mcp", requireBearer(options.tokens));
  }

  app.post("/mcp", async (req, res) => {
    const server = buildServer(db, { sessionRole: res.locals.sessionRole as Role | undefined });
    const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined });
    res.on("close", () => {
      void transport.close();
      void server.close();
    });
    try {
      await server.connect(transport);
      await transport.handleRequest(req, res, req.body);
    } catch (err) {
      console.error("[http] error handling MCP request:", err);
      if (!res.headersSent) {
        res.status(500).json({ jsonrpc: "2.0", error: { code: -32603, message: "Internal server error" }, id: null });
      }
    }
  });

  // Stateless mode has no long-lived SSE stream or session to delete.
  const methodNotAllowed = (_req: Request, res: Response) => {
    res.status(405).json({ jsonrpc: "2.0", error: { code: -32000, message: "Method not allowed." }, id: null });
  };
  app.get("/mcp", methodNotAllowed);
  app.delete("/mcp", methodNotAllowed);

  return app;
}
