-- ============================================================================
-- 0001_init.sql
-- Initial schema for the FX fair-value dashboard.
-- ============================================================================

BEGIN;

-- Reference: which currency pairs we cover.
CREATE TABLE fx_pairs (
  pair         TEXT PRIMARY KEY,                  -- e.g. 'EURUSD'
  base         CHAR(3) NOT NULL,                  -- e.g. 'EUR'
  quote        CHAR(3) NOT NULL,                  -- e.g. 'USD'
  display_name TEXT NOT NULL,                     -- e.g. 'Euro / US Dollar'
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Reference: which macro indicators we expose as regressors.
CREATE TABLE indicators (
  indicator_id TEXT PRIMARY KEY,                  -- stable id, e.g. 'us_2y_yield'
  display_name TEXT NOT NULL,                     -- 'US 2Y Treasury Yield'
  category     TEXT NOT NULL,                     -- 'rate' | 'inflation' | 'equity' | ...
  source       TEXT NOT NULL,                     -- which scraper writes this
  unit         TEXT NOT NULL,                     -- 'pct', 'index', 'usd', ...
  frequency    TEXT NOT NULL,                     -- native cadence
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Raw FX rates from scrapers.
CREATE TABLE prices (
  pair       TEXT NOT NULL REFERENCES fx_pairs(pair),
  trade_date DATE NOT NULL,
  open_px    NUMERIC(14, 6),
  high_px    NUMERIC(14, 6),
  low_px     NUMERIC(14, 6),
  close_px   NUMERIC(14, 6) NOT NULL,
  source     TEXT NOT NULL,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (pair, trade_date)
);

CREATE INDEX idx_prices_date ON prices (trade_date DESC);

-- Macro indicator observations.
CREATE TABLE macro_indicators (
  indicator_id     TEXT NOT NULL REFERENCES indicators(indicator_id),
  observation_date DATE NOT NULL,
  value            NUMERIC(20, 8) NOT NULL,
  source           TEXT NOT NULL,
  ingested_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (indicator_id, observation_date)
);

CREATE INDEX idx_macro_indicators_date ON macro_indicators (observation_date DESC);

-- ----------------------------------------------------------------------------
-- Cached model fits
-- ----------------------------------------------------------------------------
CREATE TABLE fx_fair_value_fits (
  inputs_hash   TEXT        PRIMARY KEY,         -- SHA256 of canonical-JSON inputs
  pair          TEXT        NOT NULL REFERENCES fx_pairs(pair),
  regressors    TEXT[]      NOT NULL,            -- sorted, deduped indicator ids
  frequency     TEXT        NOT NULL,            -- 'daily' | 'weekly' | 'monthly' | 'quarterly'
  fit_window_y  SMALLINT    NOT NULL,
  model_kind    TEXT        NOT NULL,            -- 'ols' | 'ecm' | 'gam' | 'lightgbm' | 'gp' | 'markov'
  model_version TEXT        NOT NULL,            -- bump when you improve a model
  data_asof     DATE        NOT NULL,
  fit_state     JSONB       NOT NULL,            -- coefficients, covariance, residual std, ...
  diagnostics   JSONB       NOT NULL,            -- r_squared, walk_forward_rmse, ...
  is_canonical  BOOLEAN     NOT NULL DEFAULT FALSE,
  fitted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_used_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_fits_pair_asof ON fx_fair_value_fits (pair, data_asof DESC);
CREATE INDEX idx_fits_regressors_gin ON fx_fair_value_fits USING GIN (regressors);
-- Sweep target: old, non-canonical, untouched.
CREATE INDEX idx_fits_sweep ON fx_fair_value_fits (last_used_at) WHERE is_canonical = FALSE;

-- ----------------------------------------------------------------------------
-- LLM-generated explanations, 1:1 with fits
-- ----------------------------------------------------------------------------
CREATE TABLE model_explanations (
  inputs_hash    TEXT PRIMARY KEY REFERENCES fx_fair_value_fits(inputs_hash) ON DELETE CASCADE,
  llm_model      TEXT NOT NULL,                  -- e.g. 'claude-sonnet-4-6'
  prompt_version TEXT NOT NULL,
  facts_version  TEXT NOT NULL,
  payload        JSONB NOT NULL,                 -- exact prompt inputs, for reproducibility
  output         JSONB NOT NULL,                 -- {strengths, risks, when_this_breaks, verdict_sentence}
  generated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- User-specific cache (TTL'd)
-- ----------------------------------------------------------------------------
CREATE TABLE analysis_cache (
  user_id     UUID         NOT NULL,
  inputs_hash TEXT         NOT NULL,
  result      JSONB        NOT NULL,
  created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ  NOT NULL DEFAULT (now() + interval '24 hours'),
  PRIMARY KEY (user_id, inputs_hash)
);

-- The PK on (user_id, inputs_hash) already covers point lookups. A partial
-- index with `WHERE expires_at > now()` is rejected by Postgres because
-- `now()` is STABLE, not IMMUTABLE. Stale rows are swept by pg_cron instead.

-- ----------------------------------------------------------------------------
-- Live FX quotes for dashboard freshness (NEVER used as a model input)
-- ----------------------------------------------------------------------------
CREATE TABLE live_fx_quotes (
  pair      TEXT NOT NULL REFERENCES fx_pairs(pair),
  quoted_at TIMESTAMPTZ NOT NULL,
  rate      NUMERIC(14, 6) NOT NULL,
  source    TEXT NOT NULL,                       -- e.g. 'frankfurter', 'ecb'
  PRIMARY KEY (pair, quoted_at)
);

CREATE INDEX idx_live_fx_recent ON live_fx_quotes (pair, quoted_at DESC);

-- ----------------------------------------------------------------------------
-- Observability: did the scraper actually run?
-- ----------------------------------------------------------------------------
CREATE TABLE scraper_runs (
  run_id      BIGSERIAL PRIMARY KEY,
  scraper     TEXT NOT NULL,                     -- 'fred', 'ecb', 'boc', 'snb', 'riksbank', 'live_fx'
  started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ,
  rows_written INT,
  status      TEXT NOT NULL DEFAULT 'running',   -- 'running' | 'success' | 'failed'
  error       TEXT
);

CREATE INDEX idx_scraper_runs_recent ON scraper_runs (scraper, started_at DESC);

-- ============================================================================
-- Reference data: pre-seed fx_pairs and indicators for the v1 scope
-- ============================================================================

-- The 5-currency universe → 10 pairs.
INSERT INTO fx_pairs (pair, base, quote, display_name) VALUES
  ('EURUSD', 'EUR', 'USD', 'Euro / US Dollar'),
  ('USDCHF', 'USD', 'CHF', 'US Dollar / Swiss Franc'),
  ('USDCAD', 'USD', 'CAD', 'US Dollar / Canadian Dollar'),
  ('USDSEK', 'USD', 'SEK', 'US Dollar / Swedish Krona'),
  ('EURCHF', 'EUR', 'CHF', 'Euro / Swiss Franc'),
  ('EURCAD', 'EUR', 'CAD', 'Euro / Canadian Dollar'),
  ('EURSEK', 'EUR', 'SEK', 'Euro / Swedish Krona'),
  ('CHFCAD', 'CHF', 'CAD', 'Swiss Franc / Canadian Dollar'),
  ('CHFSEK', 'CHF', 'SEK', 'Swiss Franc / Swedish Krona'),
  ('CADSEK', 'CAD', 'SEK', 'Canadian Dollar / Swedish Krona');

-- Per-currency macro indicators. Series IDs are the canonical ones; verify on first scrape.
-- See docs/DATA_SOURCES.md for full mapping and source-priority rationale.
INSERT INTO indicators (indicator_id, display_name, category, source, unit, frequency) VALUES
  -- USD (FRED)
  ('us_policy_rate',  'US Effective Fed Funds Rate',         'rate',         'fred', 'pct',   'monthly'),
  ('us_cpi_yoy',      'US Headline CPI YoY',                 'inflation',    'fred', 'pct',   'monthly'),
  ('us_unemployment', 'US Unemployment Rate',                'employment',   'fred', 'pct',   'monthly'),
  ('us_indprod',      'US Industrial Production Index',      'activity',     'fred', 'index', 'monthly'),
  ('us_m2',           'US M2 Money Supply',                  'monetary',     'fred', 'usd',   'monthly'),
  ('us_2y',           'US 2Y Treasury Yield',                'rate_curve',   'fred', 'pct',   'monthly'),
  ('us_5y',           'US 5Y Treasury Yield',                'rate_curve',   'fred', 'pct',   'monthly'),
  ('us_10y',          'US 10Y Treasury Yield',               'rate_curve',   'fred', 'pct',   'monthly'),

  -- EUR (ECB)
  ('eu_policy_rate',  'ECB Main Refinancing Rate',           'rate',         'ecb',  'pct',   'monthly'),
  ('eu_cpi_yoy',      'Eurozone HICP YoY',                   'inflation',    'ecb',  'pct',   'monthly'),
  ('eu_unemployment', 'Eurozone Unemployment Rate',          'employment',   'ecb',  'pct',   'monthly'),
  ('eu_indprod',      'Eurozone Industrial Production',      'activity',     'ecb',  'index', 'monthly'),
  ('eu_m3',           'Eurozone M3 Money Supply',            'monetary',     'ecb',  'eur',   'monthly'),
  ('eu_2y',           'Euro Area AAA 2Y Yield',              'rate_curve',   'ecb',  'pct',   'monthly'),
  ('eu_5y',           'Euro Area AAA 5Y Yield',              'rate_curve',   'ecb',  'pct',   'monthly'),
  ('eu_10y',          'Euro Area AAA 10Y Yield',             'rate_curve',   'ecb',  'pct',   'monthly'),

  -- CHF (SNB + FRED)
  ('ch_policy_rate',  'SNB Policy Rate',                     'rate',         'snb',  'pct',   'monthly'),
  ('ch_cpi_yoy',      'Switzerland Headline CPI YoY',        'inflation',    'fred', 'pct',   'monthly'),
  ('ch_unemployment', 'Switzerland Unemployment Rate',       'employment',   'fred', 'pct',   'monthly'),
  ('ch_indprod',      'Switzerland Industrial Production',   'activity',     'fred', 'index', 'monthly'),
  ('ch_m2',           'Switzerland M2 Money Supply',         'monetary',     'snb',  'chf',   'monthly'),
  ('ch_2y',           'Swiss Confederation 2Y Yield',        'rate_curve',   'snb',  'pct',   'monthly'),
  ('ch_5y',           'Swiss Confederation 5Y Yield',        'rate_curve',   'snb',  'pct',   'monthly'),
  ('ch_10y',          'Swiss Confederation 10Y Yield',       'rate_curve',   'snb',  'pct',   'monthly'),

  -- CAD (BoC + FRED for fallback)
  ('ca_policy_rate',  'BoC Overnight Rate Target',           'rate',         'boc',  'pct',   'monthly'),
  ('ca_cpi_yoy',      'Canada Headline CPI YoY',             'inflation',    'boc',  'pct',   'monthly'),
  ('ca_unemployment', 'Canada Unemployment Rate',            'employment',   'fred', 'pct',   'monthly'),
  ('ca_indprod',      'Canada Industrial Production',        'activity',     'fred', 'index', 'monthly'),
  ('ca_m2',           'Canada M2 Money Supply',              'monetary',     'boc',  'cad',   'monthly'),
  ('ca_2y',           'Canada 2Y Government Bond Yield',     'rate_curve',   'boc',  'pct',   'monthly'),
  ('ca_5y',           'Canada 5Y Government Bond Yield',     'rate_curve',   'boc',  'pct',   'monthly'),
  ('ca_10y',          'Canada 10Y Government Bond Yield',    'rate_curve',   'boc',  'pct',   'monthly'),

  -- SEK (Riksbank + FRED for fallback)
  ('se_policy_rate',  'Riksbank Policy Rate',                'rate',         'riksbank', 'pct',   'monthly'),
  ('se_cpi_yoy',      'Sweden Headline CPI YoY',             'inflation',    'fred',     'pct',   'monthly'),
  ('se_unemployment', 'Sweden Unemployment Rate',            'employment',   'fred',     'pct',   'monthly'),
  ('se_indprod',      'Sweden Industrial Production',        'activity',     'fred',     'index', 'monthly'),
  ('se_m2',           'Sweden M2 Money Supply',              'monetary',     'riksbank', 'sek',   'monthly'),
  ('se_2y',           'Sweden 2Y Government Bond Yield',     'rate_curve',   'riksbank', 'pct',   'monthly'),
  ('se_5y',           'Sweden 5Y Government Bond Yield',     'rate_curve',   'riksbank', 'pct',   'monthly'),
  ('se_10y',          'Sweden 10Y Government Bond Yield',    'rate_curve',   'riksbank', 'pct',   'monthly'),

  -- Cross-currency series
  ('wti_oil',         'WTI Crude Oil (USD/bbl)',             'commodity',    'fred', 'usd',   'monthly'),
  ('vix',             'CBOE Volatility Index',               'risk',         'fred', 'index', 'monthly'),
  ('bcpi',            'BoC Commodity Price Index',           'commodity',    'boc',  'index', 'monthly'),
  ('reer_usd',        'BIS Real Effective Exchange Rate USD','reer',         'fred', 'index', 'monthly'),
  ('reer_eur',        'BIS Real Effective Exchange Rate EUR','reer',         'fred', 'index', 'monthly'),
  ('reer_chf',        'BIS Real Effective Exchange Rate CHF','reer',         'fred', 'index', 'monthly'),
  ('reer_cad',        'BIS Real Effective Exchange Rate CAD','reer',         'fred', 'index', 'monthly'),
  ('reer_sek',        'BIS Real Effective Exchange Rate SEK','reer',         'fred', 'index', 'monthly');

COMMIT;
