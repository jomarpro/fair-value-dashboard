-- 0002_defer_chf_v1.sql
--
-- Temporarily drop CHF from the v1 currency universe.
--
-- Why: Switzerland has a data-availability hole we couldn't close cleanly
-- in v1. SECO publishes monthly unemployment but only via a non-API portal,
-- BFS publishes industrial production quarterly with an 18-month FRED
-- lag, and the SNB data portal blocked the verification probes for the
-- bond-yield and policy-rate cubes (snboffzisa, rendeiduebd, snbmonagg).
-- Rather than ship a CHF model with stale or missing regressors, we defer.
--
-- Scope after this migration: 4 currencies (USD, EUR, CAD, SEK) → 6 pairs.
--
-- To restore CHF later:
--   1. Confirm the SNB cube IDs by running `python -m scrapers.snb` once
--      data.snb.ch is reachable; verify the policy-rate / M2 / yield rows.
--   2. Find a clean source for ch_unemployment and ch_indprod (or accept
--      them as permanent gaps — CHF can model with 5 regressors).
--   3. Write 0003_restore_chf.sql that re-INSERTs the rows deleted below.
--   4. Re-enable the [snb.*] block and [fred.reer_chf] in series_catalog.toml.

begin;

-- Children of fx_pairs first (no ON DELETE CASCADE in 0001).
delete from prices              where pair in ('USDCHF', 'EURCHF', 'CHFCAD', 'CHFSEK');
delete from fx_fair_value_fits  where pair in ('USDCHF', 'EURCHF', 'CHFCAD', 'CHFSEK');
delete from live_fx_quotes      where pair in ('USDCHF', 'EURCHF', 'CHFCAD', 'CHFSEK');
delete from fx_pairs            where pair in ('USDCHF', 'EURCHF', 'CHFCAD', 'CHFSEK');

-- Children of indicators next.
delete from macro_indicators where indicator_id in (
  'ch_policy_rate', 'ch_cpi_yoy', 'ch_unemployment', 'ch_indprod',
  'ch_m2', 'ch_2y', 'ch_5y', 'ch_10y', 'reer_chf'
);
delete from indicators where indicator_id in (
  'ch_policy_rate', 'ch_cpi_yoy', 'ch_unemployment', 'ch_indprod',
  'ch_m2', 'ch_2y', 'ch_5y', 'ch_10y', 'reer_chf'
);

commit;
