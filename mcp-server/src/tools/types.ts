import type { z } from "zod";
import type { Db } from "../db.js";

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
  run(db: Db, input: z.infer<S>): Promise<unknown>;
}
