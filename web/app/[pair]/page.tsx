import Link from "next/link";
import { notFound } from "next/navigation";
import { pool } from "@/lib/db";
import {
  type FitRow,
  type NormalizedSpec,
  SpecError,
  getOrFitSpec,
  normalizeSpec,
} from "@/lib/fit";
import { type ProjectedPrice, projectPath } from "@/lib/fairValue";
import { AiCommentary } from "@/components/AiCommentary";
import { FairValueChart } from "@/components/FairValueChart";
import { PairSwitcher } from "@/components/PairSwitcher";
import { Sidebar } from "@/components/Sidebar";
import { RangeSelector } from "@/components/RangeSelector";
import { loadExplanation } from "@/lib/explanation";
import { DEFAULT_RANGE, RANGE_CHOICES, type Range } from "@/lib/range";
import { SPREAD_LEGS, regressorById } from "@/lib/regressors";

export const dynamic = "force-dynamic";

type PriceRow = { trade_date: string; close_px: string };
type IndicatorRow = {
  indicator_id: string;
  observation_date: string;
  value: string;
};

async function loadActivePairs(): Promise<string[]> {
  const { rows } = await pool.query<{ pair: string }>(
    "SELECT pair FROM fx_pairs WHERE is_active = true ORDER BY pair",
  );
  return rows.map((r) => r.pair);
}

async function loadCanonicalFit(pair: string): Promise<FitRow | null> {
  const { rows } = await pool.query<FitRow>(
    `SELECT inputs_hash, pair, regressors, frequency, fit_window_y, model_kind,
            model_version, data_asof, fit_state, diagnostics, is_canonical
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
  // Resolve synthetic spread IDs to their underlying legs before querying,
  // then derive the spread columns per date. Matches load_indicators in
  // python/ml/runner.py.
  const directIds = new Set<string>();
  const spreadIds: string[] = [];
  for (const id of indicatorIds) {
    if (id in SPREAD_LEGS) {
      spreadIds.push(id);
      const [long, short] = SPREAD_LEGS[id];
      directIds.add(long);
      directIds.add(short);
    } else {
      directIds.add(id);
    }
  }

  const { rows } = await pool.query<IndicatorRow>(
    `SELECT indicator_id, observation_date, value
     FROM macro_indicators
     WHERE indicator_id = ANY($1::text[])
     ORDER BY observation_date`,
    [Array.from(directIds)],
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
  // Compute each requested spread from its two legs.
  for (const [date, regs] of map) {
    for (const sid of spreadIds) {
      const [long, short] = SPREAD_LEGS[sid];
      if (regs[long] !== undefined && regs[short] !== undefined) {
        regs[sid] = regs[long] - regs[short];
      }
    }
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

function parseRegressorsParam(value: string | string[] | undefined): string[] {
  if (typeof value !== "string" || value.length === 0) return [];
  return value
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

function parseWindowParam(value: string | string[] | undefined): number | null {
  if (typeof value !== "string") return null;
  const n = Number.parseInt(value, 10);
  return Number.isInteger(n) ? n : null;
}

const SUPPORTED_MODEL_KINDS_UI = ["ols", "gam"] as const;
type ModelKindUI = (typeof SUPPORTED_MODEL_KINDS_UI)[number];

function parseModelParam(value: string | string[] | undefined): ModelKindUI | null {
  if (typeof value !== "string") return null;
  return (SUPPORTED_MODEL_KINDS_UI as readonly string[]).includes(value)
    ? (value as ModelKindUI)
    : null;
}

function parseRangeParam(value: string | string[] | undefined): Range {
  if (typeof value !== "string") return DEFAULT_RANGE;
  return (RANGE_CHOICES as readonly string[]).includes(value)
    ? (value as Range)
    : DEFAULT_RANGE;
}

function trimByRange<T extends { date: string }>(rows: T[], range: Range): T[] {
  if (range === "all" || rows.length === 0) return rows;
  const years = Number.parseInt(range, 10);
  // 'YYYY-MM-DD' is lexicographically sortable, so compute the cutoff with
  // string arithmetic instead of Date — avoids invalid-Date pitfalls when
  // a row's date isn't strictly ISO (timezones, partial dates, etc).
  const latestDate = rows[rows.length - 1].date;
  if (!/^\d{4}-\d{2}-\d{2}/.test(latestDate)) return rows;
  const latestYear = Number.parseInt(latestDate.slice(0, 4), 10);
  const cutoff = `${latestYear - years}${latestDate.slice(4, 10)}`;
  return rows.filter((r) => r.date >= cutoff);
}

type Resolved =
  | { kind: "canonical"; fit: FitRow }
  | { kind: "spec"; fit: FitRow; cache: "hit" | "miss" }
  | { kind: "error"; message: string };

/**
 * Resolve the fit to display. If searchParams specify regressors, fit the
 * spec via the shared cache-or-FastAPI path. Otherwise fall back to the
 * latest canonical row so /EURUSD with no params keeps its original view.
 */
async function resolveFit(
  pair: string,
  regressorsParam: string[],
  windowParam: number | null,
  modelParam: ModelKindUI | null,
): Promise<Resolved> {
  if (regressorsParam.length === 0 && modelParam === null) {
    const fit = await loadCanonicalFit(pair);
    if (!fit) return { kind: "error", message: "no canonical fit yet" };
    return { kind: "canonical", fit };
  }
  let spec: NormalizedSpec;
  try {
    spec = normalizeSpec({
      pair,
      regressors: regressorsParam,
      fit_window_y: windowParam ?? undefined,
      model_kind: modelParam ?? undefined,
    });
  } catch (e) {
    return {
      kind: "error",
      message: e instanceof SpecError ? e.message : "invalid spec",
    };
  }
  try {
    const fit = await getOrFitSpec(spec);
    return { kind: "spec", fit, cache: fit.cache };
  } catch (e) {
    return {
      kind: "error",
      message: e instanceof SpecError ? e.message : "fit failed",
    };
  }
}

export default async function PairPage(props: PageProps<"/[pair]">) {
  const { pair: rawPair } = await props.params;
  const sp = await props.searchParams;
  const pair = rawPair.toUpperCase();

  const activePairs = await loadActivePairs();
  if (!activePairs.includes(pair)) notFound();

  const regressorsParam = parseRegressorsParam(sp.regressors);
  const windowParam = parseWindowParam(sp.window);
  const modelParam = parseModelParam(sp.model);
  const range = parseRangeParam(sp.range);

  const resolved = await resolveFit(pair, regressorsParam, windowParam, modelParam);

  if (resolved.kind === "error") {
    return (
      <main className="mx-auto max-w-5xl px-6 py-12">
        <h1 className="text-2xl font-semibold">{pair}</h1>
        <p className="mt-4 text-sm text-zinc-600">{resolved.message}</p>
        <p className="mt-2 text-sm text-zinc-500">
          Try the{" "}
          <Link href={`/${pair}`} className="underline">
            canonical view
          </Link>
          .
        </p>
      </main>
    );
  }

  const fit = resolved.fit;
  const [prices, regressorMap, explanation] = await Promise.all([
    loadPrices(pair),
    loadRegressorMap(fit.regressors),
    loadExplanation(fit.inputs_hash),
  ]);

  const projectedAll: ProjectedPrice[] = projectPath(
    fit.fit_state,
    prices,
    regressorMap,
  );
  const projected = trimByRange(projectedAll, range);

  const r2 = fit.diagnostics.r_squared;
  const r2Adj = fit.diagnostics.r_squared_adj;
  const rmse = fit.diagnostics.walk_forward_rmse;
  const dataAsof = fit.data_asof;
  const cacheLabel =
    resolved.kind === "canonical"
      ? "canonical"
      : resolved.cache === "hit"
        ? "cached"
        : "freshly fit";

  const regressorLabels = fit.regressors.map(
    (id) => regressorById(id)?.label ?? id,
  );

  return (
    <main className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-8 sm:py-10">
      <header className="mb-6 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
        <h1 className="flex flex-wrap items-baseline gap-x-2 text-2xl font-semibold tracking-tight">
          <Link
            href="/"
            className="text-zinc-400 hover:text-zinc-600"
            aria-label="Back to index"
          >
            ←
          </Link>
          <PairSwitcher current={pair} pairs={activePairs} />
          <span>Fair Value Model</span>
        </h1>
        <span className="text-xs uppercase tracking-wide text-zinc-400">
          {cacheLabel}
        </span>
      </header>
      <div className="flex flex-col gap-6 md:flex-row md:gap-10">
        <Sidebar
          pair={pair}
          selectedRegressors={fit.regressors}
          fitWindowY={fit.fit_window_y}
          modelKind={fit.model_kind}
        />
        <div className="min-w-0 flex-1">
          <div className="mb-3 flex justify-end">
            <RangeSelector range={range} />
          </div>
          <FairValueChart data={projected} pair={pair} />
          <section className="mt-6 space-y-3 border-t border-zinc-200 pt-4">
            <p className="text-sm text-zinc-600">
              {fit.model_kind.toUpperCase()} · {fit.model_version} ·{" "}
              {fit.fit_window_y}y window · data as of {dataAsof}
            </p>
            <p className="text-sm text-zinc-600">
              <span className="text-zinc-500">Regressors:</span>{" "}
              {regressorLabels.join(", ")}
            </p>
            <dl className="grid grid-cols-3 gap-4 text-sm">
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
            <AiCommentary
              explanation={explanation}
              inputs_hash={fit.inputs_hash}
            />
          </section>
        </div>
      </div>
    </main>
  );
}
