export type Transport = "stdio" | "http";

export interface Config {
  databaseUrl: string;
  transport: Transport;
  port: number;
  authToken?: string;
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

  return {
    databaseUrl,
    transport: transportRaw,
    port,
    authToken: env.MCP_AUTH_TOKEN || undefined,
  };
}
