-- ============================================================================
-- seed.sql
-- Sample data for local dev. Apply AFTER 0001_init.sql.
-- Not for production: every row is synthetic and tagged with source = 'seed'.
-- ============================================================================

-- ~100 monthly EURUSD closes spanning 2017-12 .. 2026-03.
-- Deterministic synthetic walk: a slow trend plus two sinusoidal components.
INSERT INTO prices (pair, trade_date, close_px, source)
SELECT
  'EURUSD',
  (date '2017-12-31' + (n * interval '1 month'))::date,
  (1.10 + 0.05 * sin(n * 0.30) + 0.02 * sin(n * 0.07))::numeric(14, 6),
  'seed'
FROM generate_series(0, 99) AS n
ON CONFLICT (pair, trade_date) DO NOTHING;

-- Three macro indicators with matching monthly cadence.
-- Values are illustrative only.
INSERT INTO macro_indicators (indicator_id, observation_date, value, source)
SELECT
  'us_policy_rate',
  (date '2017-12-31' + (n * interval '1 month'))::date,
  (2.00 + 1.50 * sin(n * 0.05))::numeric(20, 8),
  'seed'
FROM generate_series(0, 99) AS n
ON CONFLICT (indicator_id, observation_date) DO NOTHING;

INSERT INTO macro_indicators (indicator_id, observation_date, value, source)
SELECT
  'eu_policy_rate',
  (date '2017-12-31' + (n * interval '1 month'))::date,
  (1.50 + 1.20 * sin(n * 0.05 + 0.4))::numeric(20, 8),
  'seed'
FROM generate_series(0, 99) AS n
ON CONFLICT (indicator_id, observation_date) DO NOTHING;

INSERT INTO macro_indicators (indicator_id, observation_date, value, source)
SELECT
  'us_cpi_yoy',
  (date '2017-12-31' + (n * interval '1 month'))::date,
  (3.00 + 1.80 * sin(n * 0.04))::numeric(20, 8),
  'seed'
FROM generate_series(0, 99) AS n
ON CONFLICT (indicator_id, observation_date) DO NOTHING;
