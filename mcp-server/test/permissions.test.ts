import { describe, expect, it } from "vitest";
import { BILLING_FIELDS, canSeeBilling, redactSchoolForRole } from "../src/permissions.js";

const school = {
  id: 4,
  name: "Kestrel Bay College",
  plan: "premium",
  account_manager: "Dana Whitlock",
  billing_status: "overdue",
  renewal_date: "2026-11-01",
  annual_fee_usd: 22000,
};

describe("permissions", () => {
  it("only finance can see billing", () => {
    expect(canSeeBilling("finance")).toBe(true);
    expect(canSeeBilling("support")).toBe(false);
  });

  it("strips every billing field for support", () => {
    const result = redactSchoolForRole(school, "support");
    for (const field of BILLING_FIELDS) {
      expect(result).not.toHaveProperty(field);
    }
    expect(result).toEqual({
      id: 4,
      name: "Kestrel Bay College",
      plan: "premium",
      account_manager: "Dana Whitlock",
    });
  });

  it("keeps billing fields for finance", () => {
    expect(redactSchoolForRole(school, "finance")).toEqual(school);
  });

  it("does not mutate the input object", () => {
    const input = { ...school };
    redactSchoolForRole(input, "support");
    expect(input).toEqual(school);
  });

  it("denies by default for an unexpected role value", () => {
    // TypeScript prevents this, but data can arrive from outside (e.g. JSON).
    const result = redactSchoolForRole(school, "admin" as never);
    expect(result).not.toHaveProperty("billing_status");
  });
});
