/**
 * End-to-end tests through the real MCP protocol: an MCP Client talks to our
 * server over an in-memory transport, exactly as the agent would over stdio.
 */
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import type { Db } from "../src/db.js";
import { BILLING_FIELDS } from "../src/permissions.js";
import { buildServer, type ServerOptions } from "../src/server.js";
import { createTestDb, type TestDb } from "./testDb.js";

type TextResult = { content: { type: string; text: string }[]; isError?: boolean };

async function connect(db: Db, options: ServerOptions = {}): Promise<Client> {
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  await buildServer(db, options).connect(serverTransport);
  const client = new Client({ name: "test-client", version: "0.0.0" });
  await client.connect(clientTransport);
  return client;
}

async function call(client: Client, name: string, args: Record<string, unknown>) {
  const result = (await client.callTool({ name, arguments: args })) as TextResult;
  const text = result.content.map((c) => c.text).join("\n");
  return { text, isError: result.isError === true };
}

let testDb: TestDb;
let client: Client;

beforeAll(async () => {
  testDb = await createTestDb();
  client = await connect(testDb.db);
});

afterAll(async () => {
  await client.close();
  await testDb.close();
});

describe("tool listing", () => {
  it("exposes the four tools with descriptions and input schemas", async () => {
    const { tools } = await client.listTools();
    expect(tools.map((t) => t.name).sort()).toEqual([
      "get_school_account",
      "get_ticket",
      "list_open_tickets",
      "search_help_articles",
    ]);
    for (const tool of tools) {
      expect(tool.description?.length).toBeGreaterThan(40);
      expect(tool.inputSchema.type).toBe("object");
      expect(tool.annotations?.readOnlyHint).toBe(true);
    }
    const school = tools.find((t) => t.name === "get_school_account");
    expect(school?.inputSchema.required).toEqual(expect.arrayContaining(["school_id", "caller_role"]));
  });
});

describe("billing permissions over MCP", () => {
  it("a support caller never receives billing fields or values, for any school", async () => {
    for (let id = 1; id <= 15; id++) {
      // Ask as finance first to learn the real billing values for this school...
      const finance = JSON.parse((await call(client, "get_school_account", { school_id: id, caller_role: "finance" })).text);
      const support = await call(client, "get_school_account", { school_id: id, caller_role: "support" });
      expect(support.isError).toBe(false);

      // ...then check that none of the keys...
      const parsed = JSON.parse(support.text);
      for (const field of BILLING_FIELDS) {
        expect(parsed.school).not.toHaveProperty(field);
      }
      // ...and none of the values appear anywhere in what support receives.
      const { billing_status, renewal_date, annual_fee_usd } = finance.school;
      expect(support.text).not.toContain(billing_status);
      expect(support.text).not.toContain(renewal_date);
      if (annual_fee_usd > 0) {
        expect(support.text).not.toContain(String(annual_fee_usd));
      }
    }
  });

  it("a finance caller does receive billing fields", async () => {
    const { text } = await call(client, "get_school_account", { school_id: 14, caller_role: "finance" });
    expect(JSON.parse(text).school).toMatchObject({ billing_status: "overdue", annual_fee_usd: 8300 });
  });
});

describe("session role (role set by the launcher, not the model)", () => {
  it("refuses a caller_role that differs from the session role", async () => {
    const supportClient = await connect(testDb.db, { sessionRole: "support" });
    // e.g. a prompt-injected ticket convinced the model to claim "finance"
    const result = await call(supportClient, "get_school_account", { school_id: 4, caller_role: "finance" });
    expect(result.isError).toBe(true);
    expect(result.text).toBe(
      "Permission denied: this session is authenticated as 'support', so caller_role 'finance' is not allowed.",
    );
    await supportClient.close();
  });

  it("allows the matching role", async () => {
    const financeClient = await connect(testDb.db, { sessionRole: "finance" });
    const result = await call(financeClient, "get_school_account", { school_id: 4, caller_role: "finance" });
    expect(JSON.parse(result.text).school.billing_status).toBe("overdue");
    await financeClient.close();
  });
});

describe("error handling", () => {
  it("rejects invalid input with a readable message, no stack trace", async () => {
    const result = await call(client, "get_school_account", { school_id: "abc", caller_role: "admin" });
    expect(result.isError).toBe(true);
    expect(result.text).toMatch(/school_id|caller_role/);
    expect(result.text).not.toMatch(/\n\s+at /); // stack frames look like "    at fn (file:line)"
  });

  it("returns a clean not-found message", async () => {
    const result = await call(client, "get_ticket", { ticket_id: 999 });
    expect(result).toEqual({ text: "Ticket 999 not found.", isError: true });
  });

  it("hides internal errors (e.g. database down) behind a generic message", async () => {
    const brokenDb: Db = {
      query: async () => {
        throw new Error("connect ECONNREFUSED 10.0.0.5:5432");
      },
    };
    const logSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const brokenClient = await connect(brokenDb);

    const result = await call(brokenClient, "list_open_tickets", {});
    expect(result.isError).toBe(true);
    expect(result.text).toBe(
      "Internal error while running list_open_tickets. The problem has been logged; try again later.",
    );
    expect(result.text).not.toContain("ECONNREFUSED");
    expect(logSpy).toHaveBeenCalled(); // details went to the server log instead

    logSpy.mockRestore();
    await brokenClient.close();
  });
});

describe("happy paths", () => {
  it("search returns article ids the agent can cite", async () => {
    const { text, isError } = await call(client, "search_help_articles", { query: "parent app notifications" });
    expect(isError).toBe(false);
    expect(JSON.parse(text).results[0].id).toBe(18);
  });

  it("list_open_tickets applies the default limit of 10", async () => {
    const { text } = await call(client, "list_open_tickets", {});
    expect(JSON.parse(text).tickets).toHaveLength(10);
  });
});
