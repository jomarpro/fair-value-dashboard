// Curated regressor catalog the sidebar offers per pair. Each entry maps an
// indicator_id (matching macro_indicators.indicator_id) to a display label,
// the currency it belongs to (or "cross" for cross-currency series), and a
// short category tag for grouping within the sidebar.
//
// Only the regressors listed here are exposed to users. The DB may hold more
// — see python/scrapers/series_catalog.toml — but exposing every series
// invites garbage fits (e.g. very short overlapping windows). Curate first,
// add more as we validate.

export type Currency = "USD" | "EUR" | "CAD" | "SEK";
export type RegressorCategory = "rates" | "inflation" | "labor" | "activity" | "money" | "fx";

export type Regressor = {
  id: string;
  label: string;
  currency: Currency | "cross";
  category: RegressorCategory;
};

export const REGRESSORS: Regressor[] = [
  // USD
  { id: "us_policy_rate", label: "Fed funds rate", currency: "USD", category: "rates" },
  { id: "us_2y", label: "2Y Treasury yield", currency: "USD", category: "rates" },
  { id: "us_5y", label: "5Y Treasury yield", currency: "USD", category: "rates" },
  { id: "us_10y", label: "10Y Treasury yield", currency: "USD", category: "rates" },
  { id: "us_5y_2y", label: "5y2y yield spread", currency: "USD", category: "rates" },
  { id: "us_10y_2y", label: "10y2y yield spread", currency: "USD", category: "rates" },
  { id: "us_cpi_yoy", label: "CPI YoY", currency: "USD", category: "inflation" },
  { id: "us_unemployment", label: "Unemployment", currency: "USD", category: "labor" },
  { id: "us_indprod", label: "Industrial production", currency: "USD", category: "activity" },
  { id: "us_m2", label: "M2 money supply", currency: "USD", category: "money" },

  // EUR
  { id: "eu_policy_rate", label: "ECB deposit rate", currency: "EUR", category: "rates" },
  { id: "eu_2y", label: "2Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_5y", label: "5Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_10y", label: "10Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_5y_2y", label: "5y2y yield spread", currency: "EUR", category: "rates" },
  { id: "eu_10y_2y", label: "10y2y yield spread", currency: "EUR", category: "rates" },
  { id: "eu_cpi_yoy", label: "HICP YoY", currency: "EUR", category: "inflation" },
  { id: "eu_unemployment", label: "Unemployment", currency: "EUR", category: "labor" },
  { id: "eu_indprod", label: "Industrial production", currency: "EUR", category: "activity" },
  { id: "eu_m3", label: "M3 money supply", currency: "EUR", category: "money" },

  // CAD
  { id: "ca_policy_rate", label: "BoC overnight rate", currency: "CAD", category: "rates" },
  { id: "ca_2y", label: "2Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_5y", label: "5Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_10y", label: "10Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_5y_2y", label: "5y2y yield spread", currency: "CAD", category: "rates" },
  { id: "ca_10y_2y", label: "10y2y yield spread", currency: "CAD", category: "rates" },
  { id: "ca_cpi_yoy", label: "CPI YoY", currency: "CAD", category: "inflation" },
  { id: "ca_unemployment", label: "Unemployment", currency: "CAD", category: "labor" },
  { id: "ca_m2", label: "M2 money supply", currency: "CAD", category: "money" },

  // SEK
  { id: "se_policy_rate", label: "Riksbank repo rate", currency: "SEK", category: "rates" },
  { id: "se_2y", label: "2Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_5y", label: "5Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_10y", label: "10Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_5y_2y", label: "5y2y yield spread", currency: "SEK", category: "rates" },
  { id: "se_10y_2y", label: "10y2y yield spread", currency: "SEK", category: "rates" },
  { id: "se_cpi_yoy", label: "CPI YoY", currency: "SEK", category: "inflation" },
  { id: "se_unemployment", label: "Unemployment", currency: "SEK", category: "labor" },
  { id: "se_indprod", label: "Industrial production", currency: "SEK", category: "activity" },

  // Cross-currency / global
  { id: "wti_oil", label: "WTI crude oil", currency: "cross", category: "fx" },
  { id: "vix", label: "VIX", currency: "cross", category: "fx" },
  { id: "bcpi", label: "BoC commodity index", currency: "cross", category: "fx" },
  // REER series (reer_usd / _eur / _cad / _sek) remain in macro_indicators
  // but are intentionally not exposed as user-selectable regressors yet —
  // wire them back in once we've validated their behavior in the model.
];

const BY_ID = new Map(REGRESSORS.map((r) => [r.id, r]));

export function regressorById(id: string): Regressor | undefined {
  return BY_ID.get(id);
}

// Synthetic regressor IDs not present in macro_indicators — computed as
// (long_leg - short_leg). Mirrors _SPREAD_LEGS in python/ml/runner.py;
// both sides must agree on the definition.
export const SPREAD_LEGS: Record<string, readonly [string, string]> =
  Object.fromEntries(
    (["us", "eu", "ca", "se"] as const).flatMap((ccy) =>
      ([
        ["5y", "2y"],
        ["10y", "2y"],
      ] as const).map(([long, short]) => [
        `${ccy}_${long}_${short}`,
        [`${ccy}_${long}`, `${ccy}_${short}`] as readonly [string, string],
      ]),
    ),
  );

export function isSpread(id: string): boolean {
  return id in SPREAD_LEGS;
}

const BASE_AND_QUOTE_RE = /^([A-Z]{3})([A-Z]{3})$/;

/**
 * Return the regressor set relevant to a pair: indicators tagged with the
 * base currency, the quote currency, or `cross`. Sidebar uses this to scope
 * the multiselect — there's no value in offering CAD indicators when the
 * user is looking at EURUSD.
 */
export function regressorsForPair(pair: string): Regressor[] {
  const match = pair.toUpperCase().match(BASE_AND_QUOTE_RE);
  if (!match) return REGRESSORS.filter((r) => r.currency === "cross");
  const [, base, quote] = match;
  const wanted = new Set<string>([base, quote, "cross"]);
  return REGRESSORS.filter((r) => wanted.has(r.currency));
}

// Per-currency variables sort by this category order so rates come before
// labor stats etc within a single "{CCY} variables" block. The category is
// no longer rendered as a sub-heading — see groupRegressorsForPair.
const CATEGORY_ORDER: RegressorCategory[] = [
  "rates",
  "inflation",
  "labor",
  "activity",
  "money",
  "fx",
];

const CATEGORY_RANK: Record<RegressorCategory, number> = Object.fromEntries(
  CATEGORY_ORDER.map((c, i) => [c, i]),
) as Record<RegressorCategory, number>;

export type RegressorGroup = {
  heading: string;
  regressors: Regressor[];
};

/**
 * Group the pair's relevant regressors for sidebar display. Three groups
 * only: base currency, quote currency, then global (cross-currency).
 * Within each group, items are ordered by category (rates → inflation →
 * labor → ...); ties keep their REGRESSORS-array order so e.g. yields run
 * 2Y → 5Y → 10Y rather than alphabetical.
 */
export function groupRegressorsForPair(pair: string): RegressorGroup[] {
  const match = pair.toUpperCase().match(BASE_AND_QUOTE_RE);
  if (!match) return [];
  const [, base, quote] = match;
  const sortStable = (regs: Regressor[]) =>
    regs
      .map((r, i) => ({ r, i }))
      .sort((a, b) => {
        const d = CATEGORY_RANK[a.r.category] - CATEGORY_RANK[b.r.category];
        return d !== 0 ? d : a.i - b.i;
      })
      .map(({ r }) => r);
  const groups: RegressorGroup[] = [];
  for (const ccy of [base, quote] as Currency[]) {
    const regs = sortStable(REGRESSORS.filter((r) => r.currency === ccy));
    if (regs.length > 0) groups.push({ heading: `${ccy} variables`, regressors: regs });
  }
  const cross = sortStable(REGRESSORS.filter((r) => r.currency === "cross"));
  if (cross.length > 0) groups.push({ heading: "Global variables", regressors: cross });
  return groups;
}
