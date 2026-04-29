# Data Model

> The schema and caching strategy. The actual SQL lives in `db/migrations/`. This doc explains the *intent*.

## Tables overview

```
                       ┌───────────────────┐
                       │     fx_pairs      │  reference: 10 pairs over {USD, EUR, CHF, CAD, SEK}
                       └─────────┬─────────┘
                                 │
       ┌───────────────┬─────────┴────────┬──────────────────┐
       ▼               ▼                  ▼                  ▼
┌──────────────┐ ┌──────────────┐ ┌─────────────────┐ ┌─────────────────────┐
│   prices     │ │ live_fx_     │ │ macro_indicators│ │ fx_fair_value_fits  │
│ (monthly,    │ │ quotes       │ │ (regressors,    │ │ (cached models)     │
│ for modeling)│ │ (UI freshness│ │ all monthly)    │ └──────────┬──────────┘
└──────────────┘ │ only)        │ └─────────────────┘            │ 1:1
                 └──────────────┘                                ▼
                                                       ┌──────────────────────┐
                                                       │ model_explanations   │
                                                       │ (LLM commentary)     │
                                                       └──────────────────────┘

      ┌──────────────────────────┐
      │     analysis_cache       │  user-specific results, TTL'd
      └──────────────────────────┘
```

## Reference & raw data

### `fx_pairs`
Static reference table. Pre-seeded in `0001_init.sql` with the 10 pairs over the {USD, EUR, CHF, CAD, SEK} universe.

### `prices`
**Monthly** FX closes for modeling. The scrapers aggregate daily source data to month-end before insert.
- PK: `(pair, trade_date)` where `trade_date` is the last trading day of the month
- Append-only. Idempotent inserts via `ON CONFLICT (pair, trade_date) DO UPDATE`.
- **Not** the source of live FX for the dashboard — see `live_fx_quotes`.

### `live_fx_quotes`
Latest FX reference rates for dashboard freshness. Sourced from Frankfurter API (which wraps ECB reference rates). Updated on every dashboard load, or via a frequent scrape (e.g. hourly).
- PK: `(pair, quoted_at)`
- **Never read by the model fitting code.** Strict separation from `prices`.

### `macro_indicators`
All regressors users can choose from: policy rates, CPI, unemployment, industrial production, M2, bond yields, plus cross-currency series (oil, VIX, BCPI, REER). One unified table keyed by `(indicator_id, observation_date)`. The `indicators` reference table describes each one (display name, source, unit, currency, etc.).

All values are stored at **monthly cadence**. Sources that publish daily (FX, yields) are aggregated to month-end before insert. Sources that publish quarterly (a few REER series) are stored at their native cadence and forward-filled at consumption time.

Wide-and-shallow design (not one table per indicator type) — adding a new indicator is a row insert into `indicators`, not a migration.

## Cached fits

### `fx_fair_value_fits`

The core caching table. One row per unique `(pair, regressors, frequency, window, model, data_asof)` combination.

```sql
CREATE TABLE fx_fair_value_fits (
  inputs_hash    TEXT         PRIMARY KEY,    -- SHA256 of canonical-JSON inputs
  pair           TEXT         NOT NULL,
  regressors     TEXT[]       NOT NULL,        -- sorted, deduped indicator ids
  frequency      TEXT         NOT NULL,        -- 'daily' | 'weekly' | 'monthly' | 'quarterly'
  fit_window_y   SMALLINT     NOT NULL,
  model_kind     TEXT         NOT NULL,        -- 'ols' | 'ecm' | 'gam' | 'lightgbm' | 'gp' | 'markov'
  model_version  TEXT         NOT NULL,        -- bump when you improve a model
  data_asof      DATE         NOT NULL,
  fit_state      JSONB        NOT NULL,        -- everything needed to derive forecasts
  diagnostics    JSONB        NOT NULL,        -- R², RMSE, walk_forward_rmse, etc.
  is_canonical   BOOLEAN      NOT NULL DEFAULT FALSE,
  fitted_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
  last_used_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX ON fx_fair_value_fits (pair, data_asof DESC);
CREATE INDEX ON fx_fair_value_fits USING GIN (regressors);
CREATE INDEX ON fx_fair_value_fits (last_used_at) WHERE is_canonical = FALSE;
```

#### `fit_state` (JSONB) — what's inside

Varies by model. Common shape:
```json
{
  "coefficients": [...],          // β vector
  "covariance": [[...], ...],     // Σ matrix
  "residual_std": 0.0042,
  "residual_ar": 0.31,            // AR(1) coefficient on residuals (HAC inputs)
  "intercept": 1.0823,
  "regressor_names": ["ir_diff_2y", "cpi_diff", "brent"],
  "feature_means": [...],         // for centering
  "feature_stds": [...]
}
```

For non-linear models (GAM, LightGBM, GP), this includes the serialized model object (booster bytes, GAM smoothers, GP kernel hyperparameters) — typically as base64 in the JSONB.

#### `diagnostics` (JSONB)
```json
{
  "r_squared": 0.71,
  "adj_r_squared": 0.69,
  "in_sample_rmse": 0.0067,
  "walk_forward_rmse": 0.0082,
  "walk_forward_rmse_vs_ols_baseline": -0.12,   // -12% = better
  "n_observations": 216,
  "durbin_watson": 1.78,
  "adf_residuals_pvalue": 0.04,
  "p_values": {...},
  "fit_duration_ms": 312,
  "warnings": []
}
```

### `model_explanations`

LLM-generated commentary, 1:1 with fits.

```sql
CREATE TABLE model_explanations (
  inputs_hash      TEXT PRIMARY KEY REFERENCES fx_fair_value_fits(inputs_hash) ON DELETE CASCADE,
  llm_model        TEXT NOT NULL,             -- e.g. 'claude-sonnet-4-6'
  prompt_version   TEXT NOT NULL,             -- bump when you change the prompt template
  facts_version    TEXT NOT NULL,             -- bump when you update curated model_facts
  payload          JSONB NOT NULL,            -- exact prompt inputs (for reproducibility)
  output           JSONB NOT NULL,            -- strict-schema response
  generated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

`output` shape:
```json
{
  "strengths": ["..."],
  "risks": ["..."],
  "when_this_breaks": ["..."],
  "verdict_sentence": "..."
}
```

Regenerate any time `prompt_version` or `facts_version` changes.

## User-specific cache

### `analysis_cache`

For results that depend on user-specific inputs that don't fit the canonical fit shape (custom what-if portfolios, ad-hoc parameter sweeps).

```sql
CREATE TABLE analysis_cache (
  user_id      UUID         NOT NULL,
  inputs_hash  TEXT         NOT NULL,
  result       JSONB        NOT NULL,
  created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ  NOT NULL DEFAULT now() + interval '24 hours',
  PRIMARY KEY (user_id, inputs_hash)
);

-- The PK on (user_id, inputs_hash) already covers point lookups.
-- A `WHERE expires_at > now()` partial index is rejected by Postgres
-- because now() is STABLE, not IMMUTABLE — sweep stale rows instead.
```

Sweep nightly via `pg_cron`:
```sql
SELECT cron.schedule(
  'cache-sweep',
  '0 3 * * *',
  $$ DELETE FROM analysis_cache WHERE expires_at < now() $$
);
```

## Caching flow (recap)

1. Browser calls Next.js route with `(pair, regressors, frequency, window, model)`.
2. Next.js computes `data_asof` (latest available data date), then `inputs_hash`.
3. `SELECT * FROM fx_fair_value_fits WHERE inputs_hash = $1` plus `model_explanations`.
4. If hit: derive forecast from `fit_state`, return everything to the browser. ~20–100ms.
5. If miss: call FastAPI `/fit` endpoint. Python fits the model, inserts the row, returns `fit_state`. Async kick-off LLM explainer call which inserts to `model_explanations`. ~300ms–2s.
6. Update `last_used_at` on every read so we know what to keep.

## What the dashboard reads

For a given user query, the dashboard pulls:
- One row from `fx_fair_value_fits` (the fit)
- One row from `model_explanations` (the AI commentary)
- A slice of `prices` for the chart's actual line
- Diagnostics from the fit row's JSONB

That's it. No joins beyond the obvious ones.

## Migration discipline

- New migrations are append-only, numbered, never edited after merge.
- Down-migrations are rare; we generally roll forward.
- For destructive changes (column drop), do a two-step: ship code that doesn't use the column, then in a later migration drop it.
- Migrations run in CI against a fresh Postgres to prove they apply cleanly from zero.
