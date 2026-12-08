import { describe, expect, it } from "vitest";
import { loadConfig, parseRoleTokens } from "../src/config.js";

const base = { DATABASE_URL: "postgres://x" };

describe("config", () => {
  it("parses role-bound tokens", () => {
    expect(parseRoleTokens("support:abc, finance:def")).toEqual(
      new Map([
        ["abc", "support"],
        ["def", "finance"],
      ]),
    );
  });

  it("rejects an unknown role in MCP_ROLE_TOKENS", () => {
    expect(() => parseRoleTokens("admin:abc")).toThrow('unknown role "admin"');
  });

  it("does not echo the token in error messages", () => {
    expect(() => parseRoleTokens("supportsecret123")).not.toThrow(/secret123/);
  });

  it("adds MCP_AUTH_TOKEN as an unbound token", () => {
    const config = loadConfig({ ...base, MCP_AUTH_TOKEN: "t" }, []);
    expect(config.tokens.get("t")).toBeNull();
  });

  it("reads the stdio session role and validates it", () => {
    expect(loadConfig({ ...base, MCP_SESSION_ROLE: "support" }, []).sessionRole).toBe("support");
    expect(() => loadConfig({ ...base, MCP_SESSION_ROLE: "root" }, [])).toThrow("MCP_SESSION_ROLE");
  });

  it("requires DATABASE_URL", () => {
    expect(() => loadConfig({}, [])).toThrow("DATABASE_URL");
  });

  it("selects HTTP with --http", () => {
    expect(loadConfig(base, ["node", "index.js", "--http"]).transport).toBe("http");
  });
});
