# Data Sources

> What we ingest, where it comes from, and the rules for picking sources. The starter `0001_init.sql` migration pre-seeds the `fx_pairs` and `indicators` reference tables to match this doc.

## Scope

### Currency universe

Four currencies in v1: **USD, EUR, CAD, SEK**.

Pairs: every unordered combination → 6 pairs.

```
EURUSD  USDCAD  USDSEK
EURCAD  EURSEK
CADSEK
```

**CHF deferred for v1.** Switzerland was originally in scope (5 currencies, 10 pairs) but its macro data is unusually hard to source cleanly: SECO publishes monthly unemployment only via a non-API portal, BFS industrial production is quarterly with an 18-month FRED lag, and the SNB data portal blocks burst probing. Rather than ship a CHF model with stale or missing regressors we removed CHF from the seed in `db/migrations/0002_defer_chf_v1.sql` — the SNB scraper (`python/scrapers/snb.py`) and the CHF row table below are kept as-is so reinstating CHF is purely mechanical when its data gaps are fixed.

Stored once per pair using the `base/quote` convention (e.g., `EURUSD`: base = EUR, quote = USD, so the value tells you "USD per EUR").

### Modeling frequency

**Monthly.** Daily data is too noisy for fair-value modeling at this scope.

Macro indicators that are natively daily (FX rates, bond yields) are aggregated to month-end before insertion into `prices` / `macro_indicators`. Indicators that are natively quarterly (some current-account series) are forward-filled into months at consumption time, not at storage time.

The dashboard shows live spot FX as a freshness indicator — but live FX is **not a model input**. It lives in a separate `live_fx_quotes` table.

### Source priority rule

1. **Local central bank first**, when available.
2. **FRED as fallback**, when the local CB doesn't publish that variable cleanly.
3. **No other sources** (no yfinance, no paid providers, no scraping).

The nuance: central banks publish what's central-bank-y (policy rate, monetary aggregates, FX, bond yields). National statistics offices publish CPI, unemployment, industrial production. Some central banks redistribute their statistics office's data via their own API; some don't. Where the local CB doesn't redistribute, FRED's mirror is the right answer — FRED itself sources that data from OECD / BIS / national stats anyway.

Every row written carries the `source` column so origin is queryable later.

## Variable × currency source matrix

| Variable | USD | EUR | CHF | CAD | SEK |
|---|---|---|---|---|---|
| Policy rate | FRED (Fed) | ECB | SNB | BoC Valet | Riksbank |
| CPI (headline, YoY) | FRED (BLS via Fed) | ECB | FRED ¹ | BoC Valet | FRED ² |
| Unemployment | FRED (BLS via Fed) | ECB | FRED ¹ | FRED ³ | FRED ² |
| Industrial production | FRED (Fed) | ECB | FRED ¹ | FRED / BoC ³ | FRED ² |
| M2 / broad money | FRED (Fed) | ECB | SNB | BoC Valet | — (deferred) |
| 2Y / 5Y / 10Y bond yields | FRED (Fed) | ECB yield curve | SNB | BoC Valet | Riksbank |

¹ SNB's data portal does not host these — they live at BFS / SECO without a clean API. FRED is the right primary source for non-monetary CHF macros.
² Riksbank's SWEA API focuses on monetary and FX statistics. SCB has the broader Swedish macros but the public API is limited; FRED's mirror is cleaner.
³ BoC Valet does mirror some Statistics Canada series. Verify which at integration time and prefer Valet where present; otherwise FRED.

Core CPI is **not** ingested. Headline only, for cross-currency uniformity.

## Cross-currency series

Single source per series (no "local" version):

| Variable | Source | Why |
|---|---|---|
| BIS Real Effective Exchange Rate (REER) | BIS via FRED | Canonical "is this currency over/undervalued?" benchmark |
| WTI crude oil (USD/bbl) | FRED `DCOILWTICO` | Major driver for CAD; smaller effect elsewhere |
| VIX | FRED `VIXCLS` | Risk-on/off; CHF reacts (safe haven), SEK reacts inversely |
| BoC Commodity Price Index (BCPI) | BoC Valet | Tailored to Canadian export composition; better than generic oil for CAD |

## Starter series codes

These are confident enough to commit to the scrapers. Mark as `# VERIFY` in code where the user should sanity-check the response shape on first run.

### USD (FRED)

| Variable | Series ID |
|---|---|
| Policy rate (effective) | `FEDFUNDS` |
| Policy rate (target upper bound) | `DFEDTARU` |
| CPI (level, monthly SA) | `CPIAUCSL` — compute YoY in code |
| Unemployment | `UNRATE` |
| Industrial production | `INDPRO` |
| M2 | `M2SL` |
| 2Y treasury | `DGS2` |
| 5Y treasury | `DGS5` |
| 10Y treasury | `DGS10` |

### EUR (ECB SDMX)

| Variable | Dataflow / series |
|---|---|
| Refinancing rate | `FM.B.U2.EUR.4F.KR.MRR_FR.LEV` |
| Deposit facility rate | `FM.B.U2.EUR.4F.KR.DFR.LEV` |
| HICP YoY | `ICP.M.U2.N.000000.4.ANR` |
| Unemployment | `STS.M.I9.S.UNEH.RTT000.4.000` (verify) |
| Industrial production | `STS.M.I9.Y.PROD.NS0010.4.000` (verify) |
| M3 (use as M2 proxy for EUR) | `BSI.M.U2.Y.V.M30.X.1.U2.2300.Z01.E` (verify) |
| Yield curve 2Y | `YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y` |
| Yield curve 5Y | `YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_5Y` |
| Yield curve 10Y | `YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y` |

ECB uses SDMX 2.1. Either use the `ecbdata` Python package or hit `https://data-api.ecb.europa.eu/service/data/{flow}/{key}?format=jsondata` directly with `httpx`. The "verify" tags are because ECB occasionally re-keys aggregate series — confirm in their browser before relying on the code.

### CHF (SNB + FRED)

| Variable | Source | Series |
|---|---|---|
| Policy rate | SNB | "SNB policy rate" series — verify at `data.snb.ch` |
| CPI | FRED | `CHECPIALLMINMEI` (level, compute YoY) |
| Unemployment | FRED | `LRHUTTTTCHM156S` |
| Industrial production | FRED | `CHEPROINDQISMEI` (verify monthly availability) |
| M2 | SNB | Swiss M2 series — verify at `data.snb.ch` |
| 2Y / 5Y / 10Y bonds | SNB | Confederation bond yields by maturity |

SNB's data portal API: `data.snb.ch/api/cube/{cube_id}/data/csv/en` — returns CSV. Cube IDs need to be looked up from the SNB browser. Plan for this in the scraper: log the first response, map column names explicitly.

### CAD (BoC Valet)

| Variable | Series |
|---|---|
| Policy rate (overnight target) | `V39079` |
| CPI (level) | `V41690973` (verify; BoC has multiple CPI variants) |
| Unemployment | StatCan series — fetch via FRED `LRUNTTTTCAM156S` if Valet doesn't expose cleanly |
| Industrial production | Verify availability on Valet; otherwise FRED `CANPROINDMISMEI` |
| M2 | `V41552796` (verify) |
| 2Y bond | `BD.CDN.2YR.DQ.YLD` |
| 5Y bond | `BD.CDN.5YR.DQ.YLD` |
| 10Y bond | `BD.CDN.10YR.DQ.YLD` |
| BCPI | `M.BCPI` (verify) |

BoC Valet returns clean JSON. Doc: `https://www.bankofcanada.ca/valet/docs`.

### SEK (Riksbank + FRED)

| Variable | Source | Series |
|---|---|---|
| Policy rate (repo) | Riksbank | `SECBREPOEFF` (effective repo) |
| CPI | FRED | `CPALTT01SEM657N` (YoY %) |
| Unemployment | FRED | `LRHUTTTTSEM156S` |
| Industrial production | FRED | `SWEPROINDMISMEI` |
| M2 | — | **Deferred for v1** (see note below) |
| 2Y / 5Y / 10Y bond yields | Riksbank | `SEGVB2YC`, `SEGVB5YC`, `SEGVB10YC` |

Riksbank SWEA API: `api.riksbank.se/swea/v1/`. JSON, no key required. Pattern:
`/Observations/{series_id}/{from}/{to}` returns `[{date, value}]` ascending.

> **se_m2 deferred for v1.** The SWEA `/Groups` endpoint confirms no monetary
> aggregates group exists (groups 1-12, 96-100, 130-138, 151, 155 cover only
> rates / FX / SDR / TCW). SCB's FM5001 has fresh M3 via the PXWeb API but a
> separate SCB scraper is out of v1 scope. FRED's OECD-MEI mirror
> (`MABMM301SEM189N`) lags ~2 years — same staleness profile that disqualified
> the CHF series. Restore by adding an SCB PXWeb scraper hitting FM5001;
> see `db/migrations/0003_defer_se_m2_v1.sql` for the inverse migration recipe.

> **Known issue: se_cpi_yoy and se_indprod are stale.** The OECD-MEI mirrors
> currently in use lag ~25-28 months as of 2026-04 (last obs 2024-03 and
> 2023-12 respectively). The Riksbank/repo/yields are fresh; only these two
> regressors are blocked. **Fix path**: switch both to ECB SDMX. The HICP
> dataflow has `M.SE.N.000000.4D0.ANR` for Swedish HICP YoY %, and the STBS
> dataflow has `M.SE.Y.PROD.NS0010.4D0.N.IX` for Swedish IP — both Eurostat
> mirrors published with a ~1-2 month lag. ecb.py already handles these
> dataflow shapes; only catalog edits required.

### Cross-currency

| Variable | Source | Series |
|---|---|---|
| WTI crude oil | FRED | `DCOILWTICO` |
| VIX | FRED | `VIXCLS` |
| BCPI | BoC Valet | `M.BCPI` |
| REER USD | FRED | `RBUSBIS` |
| REER EUR | FRED | `RBXMBIS` (verify) |
| REER CHF | FRED | `RBCHBIS` |
| REER CAD | FRED | `RBCABIS` |
| REER SEK | FRED | `RBSEBIS` |

### FX rates (monthly close)

For modeling. Sourced from FRED H.10 + ECB reference rates as a cross-check.

| Pair | FRED series | ECB series |
|---|---|---|
| EURUSD | `DEXUSEU` | `EXR.D.USD.EUR.SP00.A` |
| USDCHF | `DEXSZUS` (inverted: CHF per USD) | n/a — derive from EUR cross |
| USDCAD | `DEXCAUS` (CAD per USD) | n/a |
| USDSEK | `DEXSDUS` (SEK per USD) | n/a |
| EURCHF | derive | `EXR.D.CHF.EUR.SP00.A` |
| EURCAD | derive | `EXR.D.CAD.EUR.SP00.A` |
| EURSEK | derive | `EXR.D.SEK.EUR.SP00.A` |
| CHF/CAD/SEK crosses | derive from EUR or USD pairs | — |

Convention reminder: FRED `DEXSZUS` is **CHF per USD**, so for USDCHF it's already correct; for `DEXUSEU` it's USD per EUR, correct for EURUSD. Always normalize to "quote per base" in the scraper.

## Live FX (dashboard freshness only)

Source: **Frankfurter API** (`https://www.frankfurter.app`). Free, no key. Wraps ECB reference rates, updates each ECB business day at ~16:00 CET.

Stored in `live_fx_quotes` (separate from `prices`). The dashboard reads it for the "as of HH:MM today" freshness line; the model fitting code never touches it.

If "intraday live" becomes important later, swap Frankfurter for a paid feed without changing the schema.

## Scraper modules

```
python/scrapers/
├── fred.py          # USD everything; CHF/SEK macros; cross-currency (oil, VIX, REER); FX cross-check
├── ecb.py           # EUR everything; FX reference rates
├── boc.py           # CAD everything via Valet; BCPI
├── snb.py           # CHF policy rate, M2, bond yields (only what SNB publishes)
├── riksbank.py      # SEK policy rate + bond yields via SWEA (M2 deferred — no SWEA group)
└── live_fx.py       # Frankfurter, into live_fx_quotes, dashboard freshness only
```

Each scraper:
1. Reads its API/series list from a config (don't hardcode in fetch logic).
2. Hits the source, normalizes to monthly close where applicable.
3. Idempotent UPSERT into `prices` / `macro_indicators` / `live_fx_quotes` with `source` populated.
4. Logs to `scraper_runs` (started_at, finished_at, rows_written, status, error).

## Series-ID hygiene

For any series marked `# VERIFY` in code, on first run:
- Log the response shape to stdout.
- Confirm column names and units against the source's documentation.
- Update the canonical series-ID file (`python/scrapers/series_catalog.toml`) if anything is off.

Don't write code that confidently parses a series whose ID hasn't been verified once against the live API.

## API keys

Add to `.env.example`:

```
FRED_API_KEY=
# ECB, BoC Valet, SNB, Riksbank, Frankfurter — all keyless
```

Get a FRED API key for free at `https://fred.stlouisfed.org/docs/api/api_key.html`.

## What's intentionally out of scope

- Core CPI (headline only, for uniformity)
- Real-time/intraday FX ticks (live spot via Frankfurter is "today's reference rate", not tick)
- Equity indices (not core to FX fair-value at this scope)
- GBP, JPY, AUD, NZD — pair universe is fixed at 5 currencies
- Quarterly variables (current account, GDP) — defer to v2 if/when monthly modeling is solid

## Decision triggers — when to revisit

- A user asks for a pair we don't cover → consider expanding the universe.
- The model's predictive accuracy plateaus → consider adding quarterly fundamentals (current account, GDP).
- Live FX reference rate isn't fresh enough for users → consider a paid intraday feed.
- The project goes commercial → revisit yfinance ToS (already not used) and consider Alpha Vantage / Twelve Data for redundancy.
