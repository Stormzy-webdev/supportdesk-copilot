import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { Db } from "../src/db.js";
import { ToolError } from "../src/errors.js";
import { BILLING_FIELDS } from "../src/permissions.js";
import { getSchoolAccount } from "../src/tools/getSchoolAccount.js";
import { searchHelpArticles, toOrTsQuery } from "../src/tools/searchHelpArticles.js";
import { getTicket, listOpenTickets } from "../src/tools/tickets.js";
import { createTestDb, type TestDb } from "./testDb.js";

let testDb: TestDb;
let db: Db;

beforeAll(async () => {
  testDb = await createTestDb();
  db = testDb.db;
});

afterAll(async () => {
  await testDb.close();
});

describe("toOrTsQuery", () => {
  it("ORs words together and drops tsquery operators", () => {
    expect(toOrTsQuery("SSO & login | !reset")).toBe("sso | login | reset");
  });

  it("deduplicates and ignores single characters", () => {
    expect(toOrTsQuery("a sync sync SYNC")).toBe("sync");
  });

  it("returns an empty string when there are no usable words", () => {
    expect(toOrTsQuery("!! ?")).toBe("");
  });
});

describe("search_help_articles", () => {
  it("finds the sync error article by error code", async () => {
    const result = await searchHelpArticles.run(db, { query: "SYNC-401" });
    expect(result.results[0]?.id).toBe(7);
  });

  it("matches natural-language questions", async () => {
    const result = await searchHelpArticles.run(db, {
      query: "teacher locked out after too many password attempts",
    });
    const ids = result.results.map((r) => r.id);
    expect(ids).toContain(2);
  });

  it("returns at most 5 results with id, title and body", async () => {
    const result = await searchHelpArticles.run(db, { query: "school admin settings data" });
    expect(result.results.length).toBeLessThanOrEqual(5);
    for (const article of result.results) {
      expect(article).toMatchObject({
        id: expect.any(Number),
        title: expect.any(String),
        body: expect.any(String),
        updated_at: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/),
      });
    }
  });

  it("returns no results (not an error) for unrelated words", async () => {
    const result = await searchHelpArticles.run(db, { query: "volcano spaceship" });
    expect(result.result_count).toBe(0);
  });

  it("rejects a query with no usable words", async () => {
    await expect(searchHelpArticles.run(db, { query: "!! ??" })).rejects.toBeInstanceOf(ToolError);
  });
});

describe("get_school_account", () => {
  it("never returns billing fields to the support role", async () => {
    for (let id = 1; id <= 15; id++) {
      const result = await getSchoolAccount.run(db, { school_id: id, caller_role: "support" }, {});
      expect(result.billing_visible).toBe(false);
      for (const field of BILLING_FIELDS) {
        expect(result.school).not.toHaveProperty(field);
      }
    }
  });

  it("returns billing fields to the finance role", async () => {
    const result = await getSchoolAccount.run(db, { school_id: 4, caller_role: "finance" }, {});
    expect(result.billing_visible).toBe(true);
    expect(result.school).toMatchObject({
      name: "Kestrel Bay College",
      billing_status: "overdue",
      renewal_date: "2026-11-01",
      annual_fee_usd: 22000,
    });
  });

  it("errors cleanly for an unknown school", async () => {
    await expect(getSchoolAccount.run(db, { school_id: 999, caller_role: "finance" }, {})).rejects.toThrow(
      "School 999 not found.",
    );
  });
});

describe("list_open_tickets", () => {
  it("excludes closed tickets and lists oldest first", async () => {
    const result = await listOpenTickets.run(db, { limit: 50 });
    const ids = result.tickets.map((t) => (t as { id: number }).id);
    expect(ids).not.toContain(19); // closed
    expect(ids).not.toContain(20); // closed
    expect(ids).toContain(15); // pending counts as needing action
    expect(ids[0]).toBe(1);
    expect(result.count).toBe(28);
  });

  it("respects the limit", async () => {
    const result = await listOpenTickets.run(db, { limit: 3 });
    expect(result.tickets).toHaveLength(3);
  });

  it("does not include ticket bodies", async () => {
    const result = await listOpenTickets.run(db, { limit: 1 });
    expect(result.tickets[0]).not.toHaveProperty("body");
  });
});

describe("get_ticket", () => {
  it("returns the full ticket with its school name", async () => {
    const result = await getTicket.run(db, { ticket_id: 12 });
    expect(result.ticket).toMatchObject({
      id: 12,
      school_id: 13,
      school_name: "Willowmere Middle School",
      subject: "Learner CSV import rejected some rows",
      status: "open",
      created_at: "2026-11-23T10:15:00Z",
    });
    expect(result.ticket).toHaveProperty("body");
  });

  it("errors cleanly for an unknown ticket", async () => {
    await expect(getTicket.run(db, { ticket_id: 999 })).rejects.toThrow("Ticket 999 not found.");
  });
});
