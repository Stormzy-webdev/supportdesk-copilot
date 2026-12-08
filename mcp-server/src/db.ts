import pg from "pg";

/**
 * The only database capability the tools need: run a parameterised query and
 * get rows back.
 *
 * Keeping it this small means the same tool code runs against:
 *   - a real Postgres pool (production, CI), and
 *   - PGlite, an in-process Postgres used by the local test suite.
 */
export interface Db {
  query<T>(sql: string, params?: unknown[]): Promise<{ rows: T[] }>;
}

/** Wrap a node-postgres Pool so it satisfies the Db interface. */
export function dbFromPool(pool: pg.Pool): Db {
  return {
    async query<T>(sql: string, params: unknown[] = []) {
      const result = await pool.query(sql, params);
      return { rows: result.rows as T[] };
    },
  };
}

export function createPool(databaseUrl: string): pg.Pool {
  const pool = new pg.Pool({
    connectionString: databaseUrl,
    max: 5,
    // Fail fast instead of hanging a tool call if the DB is unreachable.
    connectionTimeoutMillis: 5_000,
  });
  // Without this, an idle client error (e.g. DB restart) would crash the process.
  pool.on("error", (err) => {
    console.error("[db] idle client error:", err.message);
  });
  return pool;
}
