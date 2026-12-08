import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { Db } from "./db.js";
import { toErrorResult } from "./errors.js";
import { getSchoolAccount } from "./tools/getSchoolAccount.js";
import { searchHelpArticles } from "./tools/searchHelpArticles.js";
import { getTicket, listOpenTickets } from "./tools/tickets.js";
import type { ToolDefinition } from "./tools/types.js";

export const SERVER_NAME = "supportdesk-mcp";
export const SERVER_VERSION = "0.1.0";

/**
 * Register one tool. Every tool:
 *  - has its input validated by zod (the SDK does this before calling us and
 *    turns validation failures into a readable error result),
 *  - is read-only (this server never writes or sends anything),
 *  - returns JSON text on success,
 *  - returns a clean error message on failure, never a stack trace.
 */
function registerTool(server: McpServer, db: Db, tool: ToolDefinition) {
  server.registerTool(
    tool.name,
    {
      title: tool.title,
      description: tool.description,
      inputSchema: tool.inputSchema,
      annotations: { readOnlyHint: true, openWorldHint: false },
    },
    async (args) => {
      try {
        // The SDK has already validated `args` against tool.inputSchema.
        const data = await tool.run(db, args);
        return { content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] };
      } catch (err) {
        return toErrorResult(tool.name, err);
      }
    },
  );
}

export const TOOLS = [searchHelpArticles, getSchoolAccount, listOpenTickets, getTicket] as const;

/** Build an MCP server with all SupportDesk tools, backed by `db`. */
export function buildServer(db: Db): McpServer {
  const server = new McpServer(
    { name: SERVER_NAME, version: SERVER_VERSION },
    {
      instructions:
        "Read-only access to Brightpath Learning support data: help articles, tickets and school accounts. " +
        "Billing fields are only returned to the finance role.",
    },
  );
  for (const tool of TOOLS) {
    registerTool(server, db, tool);
  }
  return server;
}
