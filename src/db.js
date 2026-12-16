/**
 * The database, and the tenancy boundary.
 *
 * One pool, small on purpose: a 512 MB instance cannot afford twenty idle
 * Postgres connections, and the work here is a handful of queries per
 * request, not a traffic spike.
 *
 * EVERY query that touches college data runs inside `tenant()`, which opens a
 * transaction and sets `app.college_id` for it. The Row Level Security
 * policies in db/schema.sql read that setting, so a query that forgets its
 * `WHERE college_id = ...` returns nothing rather than another college's
 * students. Service-layer filtering is still written as well - defence in
 * depth, because the two mistakes are independent.
 */
import postgres from "postgres";

import { config } from "./config.js";

export const sql = postgres(config.databaseUrl, {
  max: Number(process.env.DB_POOL_SIZE ?? 4),
  idle_timeout: 30,
  connect_timeout: 15,
  prepare: false, // Supabase's pooler does not support named prepared statements.
  transform: { undefined: null },
  onnotice: () => {},
});

/**
 * Run `fn` as this college, inside one transaction.
 *
 * `set_config(..., true)` is transaction-local, so the setting cannot leak
 * to the next request that borrows the same pooled connection.
 */
export function tenant(collegeId, fn) {
  return sql.begin(async (tx) => {
    await tx`select set_config('app.college_id', ${collegeId ?? ""}, true)`;
    return fn(tx);
  });
}

/** Sign-in happens before a tenant is known: one lookup, by email, no writes. */
export const anonymous = (fn) => fn(sql);

export const one = (rows) => rows[0] ?? null;

export async function close() {
  await sql.end({ timeout: 5 });
}
