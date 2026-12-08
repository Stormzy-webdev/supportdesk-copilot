import { z } from "zod";
import { ToolError } from "../errors.js";
import { canSeeBilling, redactSchoolForRole, ROLES } from "../permissions.js";
import type { ToolDefinition } from "./types.js";

const inputSchema = z.object({
  school_id: z.number().int().positive().describe("The school's numeric id (tickets include it)."),
  caller_role: z
    .enum(ROLES)
    .describe("Role of the Brightpath staff member using the copilot: 'support' or 'finance'."),
});

// Non-billing columns: safe for every role.
const BASE_COLUMNS = `id, name, plan, account_manager`;

// Billing columns: finance only (see permissions.ts).
// Dates/numerics are cast so every driver returns the same JSON-friendly types.
const BILLING_COLUMNS = `billing_status,
       to_char(renewal_date, 'YYYY-MM-DD') AS renewal_date,
       annual_fee_usd::float8 AS annual_fee_usd`;

export const getSchoolAccount = {
  name: "get_school_account",
  title: "Get school account",
  description:
    "Look up a customer school's account: name, plan (starter/standard/premium) and account manager. " +
    "Billing fields (billing_status, renewal_date, annual_fee_usd) are ONLY returned when caller_role " +
    "is 'finance'. For 'support' they are removed and billing_visible is false: in that case do not " +
    "guess or imply billing details; refer billing questions to the finance team.",
  inputSchema,
  async run(db, { school_id, caller_role }, ctx) {
    // PERMISSION CHECK, layer 0: caller_role is a tool argument, so the model
    // chooses it, and a prompt-injected ticket could talk it into "finance".
    // When the session has a trusted role (set by whoever launched or
    // authenticated this connection), the argument must match it.
    if (ctx.sessionRole && caller_role !== ctx.sessionRole) {
      throw new ToolError(
        `Permission denied: this session is authenticated as '${ctx.sessionRole}', ` +
          `so caller_role '${caller_role}' is not allowed.`,
      );
    }

    // PERMISSION CHECK, layer 1: only ask the database for billing columns when
    // the caller is allowed to see them. For support, the values never leave Postgres.
    const billingVisible = canSeeBilling(caller_role);
    const columns = billingVisible ? `${BASE_COLUMNS}, ${BILLING_COLUMNS}` : BASE_COLUMNS;

    const { rows } = await db.query<Record<string, unknown>>(
      `SELECT ${columns} FROM schools WHERE id = $1`,
      [school_id],
    );
    const school = rows[0];
    if (!school) {
      throw new ToolError(`School ${school_id} not found.`);
    }

    // PERMISSION CHECK, layer 2: strip billing fields again before returning,
    // in case the query above is ever changed to select them by mistake.
    return {
      school: redactSchoolForRole(school, caller_role),
      billing_visible: billingVisible,
      ...(billingVisible
        ? {}
        : { note: "Billing fields are hidden for the support role. Refer billing questions to finance." }),
    };
  },
} satisfies ToolDefinition<typeof inputSchema>;
