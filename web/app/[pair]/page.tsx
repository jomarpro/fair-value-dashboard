import { notFound } from "next/navigation";
import { pool } from "@/lib/db";
import {
  type FitState,
  type ProjectedPrice,
  projectPath,
} from "@/lib/fairValue";
import { FairValueChart } from "@/components/FairValueChart";

type FitRow = {
  inputs_hash: string;
  pair: string;
  regressors: string[];
  frequency: string;
  fit_window_y: number;
  model_kind: string;
  model_version: string;
  data_asof: string;
  fit_state: FitState;
  diagnostics: Record<string, number | null>;
};

type PriceRow = { trade_date: string; close_px: string };
type IndicatorRow = {
  indicator_id: string;
  observation_date: string;
  value: string;
};

async function loadActivePairs(): Promise<Set<string>> {
  const { rows } = await pool.query<{ pair: string }>(
    "SELECT pair FROM fx_pairs WHERE is_active = true",
  );
  return new Set(rows.map((r) => r.pair));
}

async function loadCanonicalFit(pair: string): Promise<FitRow | null> {
  const { rows } = await pool.query<FitRow>(
    `SELECT inputs_hash, pair, regressors, frequency, fit_window_y, model_kind,
            model_version, data_asof, fit_state, diagnostics
     FROM fx_fair_value_fits
     WHERE pair = $1 AND is_canonical = true
     ORDER BY data_asof DESC
     LIMIT 1`,
    [pair],
  );
  return rows[0] ?? null;
}

async function loadPrices(
  pair: string,
): Promise<Array<{ date: string; price: number }>> {
  const { rows } = await pool.query<PriceRow>(
    "SELECT trade_date, close_px FROM prices WHERE pair = $1 ORDER BY trade_date",
    [pair],
  );
  return rows.map((r) => ({
    date: r.trade_date,
    price: Number(r.close_px),
  }));
}

async function loadRegressorMap(
  indicatorIds: string[],
): Promise<Map<string, Record<string, number>>> {
  const { rows } = await pool.query<IndicatorRow>(
    `SELECT indicator_id, observation_date, value
     FROM macro_indicators
     WHERE indicator_id = ANY($1::text[])
     ORDER BY observation_date`,
    [indicatorIds],
  );
  const map = new Map<string, Record<string, number>>();
  for (const r of rows) {
    let entry = map.get(r.observation_date);
    if (!entry) {
      entry = {};
      map.set(r.observation_date, entry);
    }
    entry[r.indicator_id] = Number(r.value);
  }
  // Drop dates that don't have every regressor — projectPath would skip them anyway.
  for (const [date, regs] of map) {
    if (indicatorIds.some((id) => regs[id] === undefined)) {
      map.delete(date);
    }
  }
  return map;
}

function fmtNumber(n: number | null | undefined, digits = 4): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(digits);
}

export default async function PairPage(props: PageProps<"/[pair]">) {
  const { pair: rawPair } = await props.params;
  const pair = rawPair.toUpperCase();

  const active = await loadActivePairs();
  if (!active.has(pair)) notFound();

  const fit = await loadCanonicalFit(pair);
  if (!fit) {
    return (
      <main className="mx-auto max-w-5xl px-6 py-12">
        <h1 className="text-2xl font-semibold">{pair}</h1>
        <p className="mt-4 text-zinc-600">
          No canonical fit yet. Run{" "}
          <code className="rounded bg-zinc-100 px-1 py-0.5 text-sm">
            uv run python -m ml.run_canonical
          </code>{" "}
          to populate.
        </p>
      </main>
    );
  }

  const [prices, regressorMap] = await Promise.all([
    loadPrices(pair),
    loadRegressorMap(fit.regressors),
  ]);

  const projected: ProjectedPrice[] = projectPath(
    fit.fit_state,
    prices,
    regressorMap,
  );

  const r2 = fit.diagnostics.r_squared;
  const r2Adj = fit.diagnostics.r_squared_adj;
  const rmse = fit.diagnostics.walk_forward_rmse;
  const dataAsof = fit.data_asof;

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">{pair}</h1>
        <p className="mt-1 text-sm text-zinc-600">
          {fit.model_kind.toUpperCase()} · {fit.model_version} ·{" "}
          {fit.fit_window_y}y window · data as of {dataAsof}
        </p>
        <p className="mt-1 text-sm text-zinc-600">
          Regressors: {fit.regressors.join(", ")}
        </p>
        <dl className="mt-3 grid grid-cols-3 gap-4 text-sm">
          <div>
            <dt className="text-zinc-500">R²</dt>
            <dd className="font-mono">{fmtNumber(r2)}</dd>
          </div>
          <div>
            <dt className="text-zinc-500">Adj. R²</dt>
            <dd className="font-mono">{fmtNumber(r2Adj)}</dd>
          </div>
          <div>
            <dt className="text-zinc-500">Walk-forward RMSE</dt>
            <dd className="font-mono">{fmtNumber(rmse, 6)}</dd>
          </div>
        </dl>
      </header>
      <FairValueChart data={projected} pair={pair} />
    </main>
  );
}
