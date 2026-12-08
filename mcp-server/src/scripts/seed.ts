/**
 * Reset the database: run db/schema.sql (drops + recreates tables) then db/seed.sql.
 *
 *   npm run seed          (compiled, used inside Docker)
 *   npm run seed:dev      (from source, via tsx)
 *
 * DESTRUCTIVE: wipes the SupportDesk tables in $DATABASE_URL.
 */
import pg from "pg";
import { readSqlFiles } from "../sqlFiles.js";

async function main() {
  const url = process.env.DATABASE_URL;
  if (!url) {
    throw new Error("DATABASE_URL is not set. See .env.example.");
  }
  const { schema, seed } = await readSqlFiles();
  const client = new pg.Client({ connectionString: url });
  await client.connect();
  try {
    // One transaction: either the whole reset succeeds or nothing changes.
    await client.query("BEGIN");
    await client.query(schema);
    await client.query(seed);
    await client.query("COMMIT");
    const { rows } = await client.query<{ table: string; n: string }>(
      `SELECT 'schools' AS table, count(*) AS n FROM schools
       UNION ALL SELECT 'help_articles', count(*) FROM help_articles
       UNION ALL SELECT 'tickets', count(*) FROM tickets
       UNION ALL SELECT 'staff_users', count(*) FROM staff_users`,
    );
    console.log("Seeded:", rows.map((r) => `${r.table}=${r.n}`).join(", "));
  } catch (err) {
    await client.query("ROLLBACK").catch(() => undefined);
    throw err;
  } finally {
    await client.end();
  }
}

main().catch((err: unknown) => {
  console.error("Seed failed:", err instanceof Error ? err.message : err);
  process.exit(1);
});
