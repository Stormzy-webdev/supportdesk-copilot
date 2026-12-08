/**
 * Streamable HTTP transport: the deployed mode. Starts the Express app on a
 * random local port and talks to it with the SDK's HTTP client.
 */
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { createHttpApp } from "../src/http.js";
import { createTestDb, type TestDb } from "./testDb.js";

const TOKEN = "test-token-123";
const SUPPORT_TOKEN = "support-token-456";

let testDb: TestDb;
let httpServer: Server;
let baseUrl: string;

beforeAll(async () => {
  testDb = await createTestDb();
  const app = createHttpApp(testDb.db, {
    tokens: new Map([
      [TOKEN, null],
      [SUPPORT_TOKEN, "support"],
    ]),
  });
  httpServer = await new Promise<Server>((resolve) => {
    const s = app.listen(0, "127.0.0.1", () => resolve(s));
  });
  baseUrl = `http://127.0.0.1:${(httpServer.address() as AddressInfo).port}`;
});

afterAll(async () => {
  await new Promise((resolve) => httpServer.close(resolve));
  await testDb.close();
});

function clientTransport(token?: string) {
  return new StreamableHTTPClientTransport(new URL(`${baseUrl}/mcp`), {
    requestInit: token ? { headers: { Authorization: `Bearer ${token}` } } : undefined,
  });
}

describe("HTTP transport", () => {
  it("serves MCP tool calls with a valid bearer token", async () => {
    const client = new Client({ name: "http-test", version: "0.0.0" });
    await client.connect(clientTransport(TOKEN));

    const { tools } = await client.listTools();
    expect(tools).toHaveLength(4);

    const result = (await client.callTool({ name: "get_ticket", arguments: { ticket_id: 1 } })) as {
      content: { text: string }[];
    };
    expect(JSON.parse(result.content[0]!.text).ticket.id).toBe(1);
    await client.close();
  });

  it("rejects requests without the bearer token", async () => {
    const client = new Client({ name: "http-test", version: "0.0.0" });
    await expect(client.connect(clientTransport())).rejects.toThrow();
  });

  it("rejects a wrong bearer token", async () => {
    const res = await fetch(`${baseUrl}/mcp`, {
      method: "POST",
      headers: { Authorization: "Bearer wrong", "Content-Type": "application/json" },
      body: "{}",
    });
    expect(res.status).toBe(401);
  });

  it("a role-bound token cannot claim a different role", async () => {
    const client = new Client({ name: "http-test", version: "0.0.0" });
    await client.connect(clientTransport(SUPPORT_TOKEN));
    const result = (await client.callTool({
      name: "get_school_account",
      arguments: { school_id: 4, caller_role: "finance" },
    })) as { content: { text: string }[]; isError?: boolean };
    expect(result.isError).toBe(true);
    expect(result.content[0]!.text).toContain("Permission denied");
    expect(result.content[0]!.text).not.toContain("overdue");
    await client.close();
  });

  it("exposes an unauthenticated health check that pings the database", async () => {
    const res = await fetch(`${baseUrl}/healthz`);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ status: "ok" });
  });
});
