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
  { id: "us_cpi_yoy", label: "CPI YoY", currency: "USD", category: "inflation" },
  { id: "us_unemployment", label: "Unemployment", currency: "USD", category: "labor" },
  { id: "us_indprod", label: "Industrial production", currency: "USD", category: "activity" },
  { id: "us_m2", label: "M2 money supply", currency: "USD", category: "money" },

  // EUR
  { id: "eu_policy_rate", label: "ECB deposit rate", currency: "EUR", category: "rates" },
  { id: "eu_2y", label: "2Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_5y", label: "5Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_10y", label: "10Y bund yield", currency: "EUR", category: "rates" },
  { id: "eu_cpi_yoy", label: "HICP YoY", currency: "EUR", category: "inflation" },
  { id: "eu_unemployment", label: "Unemployment", currency: "EUR", category: "labor" },
  { id: "eu_indprod", label: "Industrial production", currency: "EUR", category: "activity" },
  { id: "eu_m3", label: "M3 money supply", currency: "EUR", category: "money" },

  // CAD
  { id: "ca_policy_rate", label: "BoC overnight rate", currency: "CAD", category: "rates" },
  { id: "ca_2y", label: "2Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_5y", label: "5Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_10y", label: "10Y GoC yield", currency: "CAD", category: "rates" },
  { id: "ca_cpi_yoy", label: "CPI YoY", currency: "CAD", category: "inflation" },
  { id: "ca_unemployment", label: "Unemployment", currency: "CAD", category: "labor" },
  { id: "ca_m2", label: "M2 money supply", currency: "CAD", category: "money" },

  // SEK
  { id: "se_policy_rate", label: "Riksbank repo rate", currency: "SEK", category: "rates" },
  { id: "se_2y", label: "2Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_5y", label: "5Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_10y", label: "10Y SGB yield", currency: "SEK", category: "rates" },
  { id: "se_cpi_yoy", label: "CPI YoY", currency: "SEK", category: "inflation" },
  { id: "se_unemployment", label: "Unemployment", currency: "SEK", category: "labor" },
  { id: "se_indprod", label: "Industrial production", currency: "SEK", category: "activity" },

  // Cross-currency / global
  { id: "wti_oil", label: "WTI crude oil", currency: "cross", category: "fx" },
  { id: "vix", label: "VIX", currency: "cross", category: "fx" },
  { id: "bcpi", label: "BoC commodity index", currency: "cross", category: "fx" },
  { id: "reer_usd", label: "REER USD", currency: "cross", category: "fx" },
  { id: "reer_eur", label: "REER EUR", currency: "cross", category: "fx" },
  { id: "reer_cad", label: "REER CAD", currency: "cross", category: "fx" },
  { id: "reer_sek", label: "REER SEK", currency: "cross", category: "fx" },
];

const BY_ID = new Map(REGRESSORS.map((r) => [r.id, r]));

export function regressorById(id: string): Regressor | undefined {
  return BY_ID.get(id);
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

const CATEGORY_ORDER: RegressorCategory[] = [
  "rates",
  "inflation",
  "labor",
  "activity",
  "money",
  "fx",
];

const CATEGORY_LABEL: Record<RegressorCategory, string> = {
  rates: "Rates",
  inflation: "Inflation",
  labor: "Labor",
  activity: "Activity",
  money: "Money",
  fx: "Cross-currency",
};

export type RegressorGroup = {
  heading: string;
  regressors: Regressor[];
};

/**
 * Group the pair's relevant regressors for sidebar display. Per-currency
 * first (base then quote), each split by category; cross-currency last.
 */
export function groupRegressorsForPair(pair: string): RegressorGroup[] {
  const match = pair.toUpperCase().match(BASE_AND_QUOTE_RE);
  if (!match) return [];
  const [, base, quote] = match;
  const groups: RegressorGroup[] = [];
  for (const ccy of [base, quote] as Currency[]) {
    for (const cat of CATEGORY_ORDER) {
      const regs = REGRESSORS.filter((r) => r.currency === ccy && r.category === cat);
      if (regs.length > 0) {
        groups.push({ heading: `${ccy} ${CATEGORY_LABEL[cat].toLowerCase()}`, regressors: regs });
      }
    }
  }
  const cross = REGRESSORS.filter((r) => r.currency === "cross");
  if (cross.length > 0) groups.push({ heading: "Cross-currency", regressors: cross });
  return groups;
}
