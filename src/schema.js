/**
 * Apply the SQL in db/ to the configured database. `npm run schema`.
 *
 * They are re-runnable, so this is safe to repeat: it creates what is
 * missing and leaves what is there. Run it as a role that may create tables
 * (the Supabase connection string from the dashboard), not as the restricted
 * role the application itself uses.
 */
import { readFile } from "node:fs/promises";

import { sql } from "./db.js";

// In order: the tables and policies, then the functions that depend on them.
const FILES = ["schema.sql", "signup.sql"];

try {
  for (const name of FILES) {
    const text = await readFile(new URL(`../db/${name}`, import.meta.url), "utf8");
    await sql.unsafe(text);
    console.log(`Applied db/${name}`);
  }
  console.log("Schema applied.");
} catch (error) {
  console.error("Could not apply the schema:", error.message);
  process.exitCode = 1;
} finally {
  await sql.end();
}
