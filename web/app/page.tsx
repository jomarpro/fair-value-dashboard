import Link from "next/link";
import { pool } from "@/lib/db";

// Reflect new fits as soon as scrapers + run_canonical land them, instead of
// freezing whatever was in the DB at build time.
export const dynamic = "force-dynamic";

type PairRow = {
  pair: string;
  display_name: string;
  has_fit: boolean;
  data_asof: string | null;
};

async function loadPairs(): Promise<PairRow[]> {
  // Left-join the latest canonical fit so the index can show which pairs
  // are wired up vs. still missing data.
  const { rows } = await pool.query<PairRow>(
    `SELECT
       p.pair,
       p.display_name,
       f.inputs_hash IS NOT NULL AS has_fit,
       f.data_asof
     FROM fx_pairs p
     LEFT JOIN LATERAL (
       SELECT inputs_hash, data_asof
       FROM fx_fair_value_fits
       WHERE pair = p.pair AND is_canonical = true
       ORDER BY data_asof DESC
       LIMIT 1
     ) f ON true
     WHERE p.is_active = true
     ORDER BY p.pair`,
  );
  return rows;
}

function isoDate(d: string | null): string {
  return d ?? "—";
}

export default async function Home() {
  const pairs = await loadPairs();

  return (
    <main className="mx-auto w-full max-w-3xl px-6 py-12">
      <h1 className="text-2xl font-semibold tracking-tight">FX Fair Value</h1>
      <p className="mt-2 text-sm text-zinc-600">
        Canonical OLS fits per pair. Click through for the full chart.
      </p>
      <ul className="mt-6 divide-y divide-zinc-200 rounded-md border border-zinc-200">
        {pairs.map((p) => (
          <li key={p.pair}>
            <Link
              href={`/${p.pair}`}
              className="flex items-center justify-between px-4 py-3 hover:bg-zinc-50"
            >
              <div>
                <div className="font-mono text-sm font-medium">{p.pair}</div>
                <div className="text-xs text-zinc-500">{p.display_name}</div>
              </div>
              <div className="text-right text-xs">
                {p.has_fit ? (
                  <>
                    <div className="text-zinc-700">fit ready</div>
                    <div className="font-mono text-zinc-500">
                      {isoDate(p.data_asof)}
                    </div>
                  </>
                ) : (
                  <div className="text-zinc-400">no fit yet</div>
                )}
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
