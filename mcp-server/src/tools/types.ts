import type { z } from "zod";
import type { Db } from "../db.js";
import type { Role } from "../permissions.js";

/**
 * Who is calling, as established OUTSIDE the model: by the process that launched
 * the server (stdio) or by the bearer token (HTTP). Undefined = not bound to a role.
 */
export interface ToolContext {
  sessionRole?: Role;
}

/**
 * Everything needed to expose one MCP tool.
 *
 * `description` is written for the LLM: it is how Claude decides when to call
 * the tool and what to pass, so it should say what the tool returns and any
 * rules (like the billing permission) that affect the result.
 */
export interface ToolDefinition<S extends z.ZodObject = z.ZodObject> {
  name: string;
  title: string;
  description: string;
  inputSchema: S;
  run(db: Db, input: z.infer<S>, ctx: ToolContext): Promise<unknown>;
}
