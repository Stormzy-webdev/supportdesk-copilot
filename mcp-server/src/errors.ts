/**
 * An error whose message is safe to show to the MCP client (and so to the LLM).
 * Use it for expected problems: "ticket not found", "query is empty", etc.
 *
 * Any other error (database down, bug) is treated as internal: the client gets
 * a generic message and the details go to the server log only. That way we never
 * leak stack traces, SQL, hostnames or connection strings through a tool result.
 */
export class ToolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ToolError";
  }
}

export interface ToolErrorResult {
  [key: string]: unknown;
  content: { type: "text"; text: string }[];
  isError: true;
}

export function toErrorResult(toolName: string, err: unknown): ToolErrorResult {
  if (err instanceof ToolError) {
    return { content: [{ type: "text", text: err.message }], isError: true };
  }
  // Log the full error server-side (stderr: stdout is reserved for the stdio transport).
  console.error(`[tool:${toolName}] internal error:`, err);
  return {
    content: [
      {
        type: "text",
        text: `Internal error while running ${toolName}. The problem has been logged; try again later.`,
      },
    ],
    isError: true,
  };
}
