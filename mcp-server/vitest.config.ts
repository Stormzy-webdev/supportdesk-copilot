import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts"],
    // PGlite (in-process Postgres) takes a couple of seconds to boot.
    hookTimeout: 60_000,
    testTimeout: 30_000,
    // Each test file re-seeds the database. With a shared Postgres (CI) files
    // must not run at the same time or they would drop each other's tables.
    fileParallelism: false,
  },
});
