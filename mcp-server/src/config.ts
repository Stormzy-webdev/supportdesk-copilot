import { ROLES, type Role } from "./permissions.js";

export type Transport = "stdio" | "http";

/**
 * Bearer token -> role it authenticates as.
 * `null` means "authenticated, but not bound to a role" (MCP_AUTH_TOKEN):
 * the caller_role argument is then trusted as given.
 */
export type TokenRoles = Map<string, Role | null>;

export interface Config {
  databaseUrl: string;
  transport: Transport;
  port: number;
  /** stdio only: the trusted role for this process (MCP_SESSION_ROLE). */
  sessionRole?: Role;
  /** http only: accepted bearer tokens. Empty = no auth. */
  tokens: TokenRoles;
}

function parseRole(value: string, source: string): Role {
  if (!(ROLES as readonly string[]).includes(value)) {
    throw new Error(`${source}: unknown role "${value}". Expected one of: ${ROLES.join(", ")}.`);
  }
  return value as Role;
}

/** Parse MCP_ROLE_TOKENS, e.g. "support:abc123,finance:def456". */
export function parseRoleTokens(raw: string | undefined): TokenRoles {
  const tokens: TokenRoles = new Map();
  if (!raw) return tokens;
  for (const pair of raw.split(",").map((p) => p.trim()).filter(Boolean)) {
    const sep = pair.indexOf(":");
    if (sep <= 0 || sep === pair.length - 1) {
      throw new Error(`MCP_ROLE_TOKENS: expected "role:token", got "${pair.slice(0, sep + 1)}…".`);
    }
    tokens.set(pair.slice(sep + 1), parseRole(pair.slice(0, sep), "MCP_ROLE_TOKENS"));
  }
  return tokens;
}

/**
 * Read configuration from environment variables (and the --http CLI flag).
 * Throws a readable error instead of starting half-configured.
 */
export function loadConfig(env: NodeJS.ProcessEnv = process.env, argv: string[] = process.argv): Config {
  const databaseUrl = env.DATABASE_URL;
  if (!databaseUrl) {
    throw new Error("DATABASE_URL is not set. See .env.example.");
  }

  const transportRaw = argv.includes("--http") ? "http" : (env.MCP_TRANSPORT ?? "stdio");
  if (transportRaw !== "stdio" && transportRaw !== "http") {
    throw new Error(`MCP_TRANSPORT must be "stdio" or "http", got "${transportRaw}".`);
  }

  const port = Number(env.PORT ?? 3000);
  if (!Number.isInteger(port) || port <= 0) {
    throw new Error(`PORT must be a positive integer, got "${env.PORT}".`);
  }

  const tokens = parseRoleTokens(env.MCP_ROLE_TOKENS);
  if (env.MCP_AUTH_TOKEN) {
    tokens.set(env.MCP_AUTH_TOKEN, null);
  }

  return {
    databaseUrl,
    transport: transportRaw,
    port,
    sessionRole: env.MCP_SESSION_ROLE ? parseRole(env.MCP_SESSION_ROLE, "MCP_SESSION_ROLE") : undefined,
    tokens,
  };
}
