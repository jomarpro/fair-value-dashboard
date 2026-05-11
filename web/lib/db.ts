import { Pool, types } from "pg";

// pg returns DATE (oid 1082) as a JS Date in local time — toISOString() then
// drifts by a day on UTC-negative offsets. Keep DATE as the raw 'YYYY-MM-DD'
// string the database sends so date-keyed joins and labels stay exact.
types.setTypeParser(1082, (val) => val);

declare global {
  // eslint-disable-next-line no-var
  var __pgPool: Pool | undefined;
}

// Reuse the pool across hot-reload cycles in dev so we don't exhaust the
// Supabase connection limit.
const pool =
  globalThis.__pgPool ??
  new Pool({
    connectionString: process.env.DATABASE_URL,
    max: 5,
    idleTimeoutMillis: 30_000,
  });

if (process.env.NODE_ENV !== "production") {
  globalThis.__pgPool = pool;
}

export { pool };
