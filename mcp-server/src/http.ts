import { timingSafeEqual } from "node:crypto";
import { createMcpExpressApp } from "@modelcontextprotocol/sdk/server/express.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import type { Express, NextFunction, Request, Response } from "express";
import type { Db } from "./db.js";
import { buildServer } from "./server.js";

export interface HttpOptions {
  /** If set, every /mcp request must send `Authorization: Bearer <authToken>`. */
  authToken?: string;
  host?: string;
}

function tokensMatch(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  // timingSafeEqual avoids leaking how many characters matched via response time.
  return a.length === b.length && timingSafeEqual(a, b);
}

function requireBearer(token: string) {
  return (req: Request, res: Response, next: NextFunction) => {
    const header = req.header("authorization") ?? "";
    const given = header.startsWith("Bearer ") ? header.slice("Bearer ".length) : "";
    if (!tokensMatch(given, token)) {
      res.status(401).json({ jsonrpc: "2.0", error: { code: -32001, message: "Unauthorized" }, id: null });
      return;
    }
    next();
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

  if (options.authToken) {
    app.use("/mcp", requireBearer(options.authToken));
  }

  app.post("/mcp", async (req, res) => {
    const server = buildServer(db);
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
