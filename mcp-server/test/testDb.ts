import { PGlite } from "@electric-sql/pglite";
import { createPool, dbFromPool, type Db } from "../src/db.js";
import { readSqlFiles } from "../src/sqlFiles.js";

export interface TestDb {
  db: Db;
  close(): Promise<void>;
}

/**
 * A freshly seeded database for tests.
 *
 * - If TEST_DATABASE_URL is set (CI uses a Postgres service container), use real
 *   Postgres. The tables there are DROPPED and re-seeded, so never point this at
 *   a database you care about.
 * - Otherwise use PGlite: real Postgres compiled to WebAssembly, running in this
 *   process. No Docker or local install needed, and full-text search works.
 */
export async function createTestDb(): Promise<TestDb> {
  const { schema, seed } = await readSqlFiles();
  const url = process.env.TEST_DATABASE_URL;

  if (url) {
    const pool = createPool(url);
    await pool.query(schema);
    await pool.query(seed);
    return { db: dbFromPool(pool), close: () => pool.end() };
  }

  const pglite = new PGlite();
  await pglite.exec(schema);
  await pglite.exec(seed);
  return {
    db: {
      async query<T>(sql: string, params: unknown[] = []) {
        const result = await pglite.query<T>(sql, params);
        return { rows: result.rows };
      },
    },
    close: () => pglite.close(),
  };
}
