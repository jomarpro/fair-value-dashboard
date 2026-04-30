-- 0003_defer_se_m2_v1.sql
--
-- Drop se_m2 from the v1 indicator universe.
--
-- Why: SEK lacks a clean monthly M2 source under our keyless-API constraint.
-- The Riksbank SWEA API (which carries policy rate, FX, and yields cleanly)
-- has no monetary aggregates group — confirmed via /Groups: groups 1-12, 96-100,
-- 130-138, 151, 155 are all rates/FX/SDR/index, none cover money supply.
-- SCB's FM5001 has fresh M3 via the PXWeb API, but adding a separate SCB
-- scraper exceeds v1 scope. FRED's OECD-MEI mirror (MABMM301SEM189N) lags
-- ~2 years — same staleness profile that disqualified the CHF series.
--
-- Scope after this migration: SEK keeps 7 indicators (policy rate, CPI YoY,
-- unemployment, IP, 2Y/5Y/10Y yields). Mirrors the ca_indprod gap pattern.
--
-- To restore se_m2 later:
--   1. Build a small SCB PXWeb scraper hitting the FM5001 cube.
--   2. Write 0004_restore_se_m2.sql that re-INSERTs the row deleted below
--      (with `default_source = 'scb'`).
--   3. Add the SCB section to series_catalog.toml.

begin;

delete from macro_indicators where indicator_id = 'se_m2';
delete from indicators       where indicator_id = 'se_m2';

commit;
