import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Locate the repo's db/ folder. This file lives in mcp-server/src (or
 * mcp-server/dist once compiled), so `../../db` from its folder works for
 * `tsx src/...`, `node dist/...`, and the Docker image layout (/app/mcp-server + /app/db).
 * Override with SQL_DIR if needed.
 */
export function sqlDir(): string {
  if (process.env.SQL_DIR) return process.env.SQL_DIR;
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.resolve(here, "..", "..", "db");
}

export async function readSqlFiles(): Promise<{ schema: string; seed: string }> {
  const dir = sqlDir();
  const [schema, seed] = await Promise.all([
    readFile(path.join(dir, "schema.sql"), "utf8"),
    readFile(path.join(dir, "seed.sql"), "utf8"),
  ]);
  return { schema, seed };
}
