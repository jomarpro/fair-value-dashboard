# Architecture

> The "why" behind every design choice. CLAUDE.md is the rulebook; this is the rationale.

## 1. Goal

An interactive web dashboard for computing fair-value models of currency pairs. The user controls:

- **Currency pair** (~30 majors)
- **Regressors** (subset of macro indicators stored in the DB)
- **Frequency** (monthly only in v1; schema accommodates daily/weekly/quarterly for future)
- **Window** (fit length) and **horizon** (forecast length)
- **Model family** (linear → non-linear → Bayesian → regime-switching)

Output: chart of central fair-value estimate + uncertainty bands, plus an LLM-generated explanation of what *this* model is doing on *this* data.

The dashboard is a research tool, not a trading system. It exists to help users understand the structural drivers of FX, not to call the next month's move.

## 2. Three components, one repo

The system has three logical components grouped in a single monorepo:

```
       Browser
          ↓
   Next.js (Vercel)
          ↓
   Postgres (Supabase)
          ↑
   Python (scrapers + ML + FastAPI)
          ↑
   External data sources
```

| Folder | Language | Role |
|---|---|---|
| `db/` | SQL | Schema source of truth — numbered migrations |
| `python/` | Python 3.11+ | Scrapers, ML fitting, FastAPI for on-demand fits |
| `web/` | TypeScript | Next.js dashboard |

**Why monorepo over two repos:** the database schema is a contract that both halves depend on. Splitting them would mean schema drift between Python's view of the DB and TypeScript's view. With a monorepo, one PR can update the migration AND both consumers atomically.

**Why language-based folders, not feature-based:** scrapers and ML toolkit share Python dependencies, testing infrastructure, and deploy lifecycle. The dashboard shares none of that. Grouping by language matches the natural seams.

## 3. Stack rationale

### Why Postgres on Supabase (not MySQL)

We start fresh on Postgres. Three reasons that matter for this dashboard specifically:

1. **Materialized views.** A pre-computed query result that refreshes on a schedule. Exactly the right primitive for "show the dashboard the result of an expensive aggregation, instantly." MySQL doesn't have these.

2. **Window functions are mature.** Critical for finance: rolling means, lags, percentile bands. MySQL 8 has them, but the query planner is weaker.

3. **Extensions:** `pg_cron` (in-database scheduling), `pgvector` (embeddings if we ever add one), `TimescaleDB` (time-series at scale). MySQL has nothing comparable.

Supabase specifically: free tier, managed Postgres, built-in auth, optional realtime, easy connection pooling. We use the platform's auth and pooling, but treat it as "Postgres with batteries" — never lock into Supabase-specific APIs we couldn't swap out later.

### Why Next.js (App Router)

Mostly authenticated, data-heavy, interactive — exactly the workload App Router was redesigned for. Server Components let us run a Postgres query directly on the server and stream the result without shipping a pile of JS to the client.

Watch out for: caching defaults. For data routes that need to reflect the current state of the DB, set `export const dynamic = 'force-dynamic'` or `revalidate = 0` until you've explicitly decided what to cache.

### Why a separate Python service for ML

Two reasons one can't do it inside Next.js:

1. **Library ecosystem.** statsmodels, pygam, lightgbm, GP libraries — all Python. Re-implementing in TypeScript is not happening.
2. **Compute profile.** A user-driven LightGBM fit takes 300ms–2s. We don't want a Vercel route handler tying up a serverless slot for that long.

The Python side is FastAPI. Endpoints:
- `POST /fit` — given inputs, return (or look up) a fit
- `POST /forecast` — given a `fit_state`, return central + bands at a horizon
- `GET /healthz`

Hosting: a tiny Fly Machine or Railway container. Wakes on demand, sleeps when idle.

## 4. Data model (summary)

Detailed in `docs/DATA_MODEL.md`. The high-level shape:

```
prices                      ← raw FX rates (scrapers write)
macro_indicators            ← rates, CPI, equities, commodities, etc.
fx_pairs                    ← reference: which pairs we cover
fx_fair_value_fits          ← cached fits (one row per inputs_hash)
model_explanations          ← LLM commentary (1:1 with fits)
analysis_cache              ← user-specific results with TTL
```

Key design decisions:

- **`inputs_hash` as primary key.** Computed from a canonical-JSON of `{pair, regressors, frequency, window, model, data_asof}`. Two users requesting the same spec hit the same row. New data → new `data_asof` → old rows naturally age out.

- **Store fitted model state, not forecasts.** A LightGBM fit serialized to JSONB is ~5KB. The forecast at every horizon would be 10× that. Re-deriving forecasts from state is cheap (<50ms).

- **`model_version` on every fit row.** When you improve the model next month, old predictions remain comparable.

## 5. Caching strategy

The user-input space is theoretically huge (10 pairs × subsets of ~15 regressors × ~5 fit windows × 5 models — easily into the hundreds of thousands of combinations) but practically sparse: most users land on a small set of "natural" specs. Hybrid pattern:

- **Canonical specs**, ~100 textbook combinations across the 10 pairs (UIP, PPP, BEER, monetary models, etc.), precomputed monthly via a GitHub Actions or cron-triggered Python job. `is_canonical = TRUE` on the row.
- **User-driven specs**, computed on demand by FastAPI when the dashboard requests a missing hash. Stored with `is_canonical = FALSE`.
- **TTL via `data_asof`**, not via explicit expiry. The cache key changes when new data lands, so stale rows are simply never queried again. A nightly job deletes rows older than 30 days.

Reading flow:
```
Dashboard → Next.js route → Postgres SELECT by inputs_hash
                          ↓ (miss)
                          → call FastAPI /fit
                          → FastAPI inserts new row → returns
```

## 6. ML models

Detailed in `docs/ML_MODELS.md`. Five tiers offered to the user:

1. **Linear / econometric:** OLS, Ridge, ECM (cointegration), Quantile regression
2. **Smooth additive:** GAM — sweet spot for non-linearity + interpretability
3. **Tree ensembles:** LightGBM (with SHAP explanations), Random Forest
4. **Bayesian / kernel:** Gaussian Process Regression — native uncertainty
5. **Regime-aware:** Markov-switching, Threshold regression

Universal uncertainty: conformal prediction (`MAPIE`) wraps any model with calibrated bands. Same band machinery across all tiers.

The dashboard surfaces walk-forward RMSE alongside each fit so users can compare predictive accuracy without re-running everything themselves.

## 7. The LLM explainer

Detailed in `docs/LLM_EXPLAINER.md`. Summary:

- **Flavor: grounded explainer.** Single LLM call per unique `(model, inputs)` hash. Cached in `model_explanations`.
- **Input payload:** user selection + actual fit diagnostics + curated `model_facts` (from a code-controlled file, not the LLM's memory) + brief market context.
- **Output:** strict JSON `{strengths, risks, when_this_breaks, verdict_sentence}`.
- **UX:** streamed on first generation, instant from cache on reload. Small disclaimer + "regenerate" button.

Hallucination guards:
- Constrained schema
- Every claim referencing a payload number
- Curated facts (not LLM memory)
- Visible disclaimer

## 8. Deployment & data flow

```
                    ┌─────────────────────┐
                    │  GitHub Actions     │
                    │  (cron, every 8h)   │
                    └──────────┬──────────┘
                               │ runs scrapers
                               ▼
┌──────────┐               ┌─────────────────┐
│ External │ ────────────▶ │   Supabase      │ ◀───── Python FastAPI
│ data     │               │   Postgres      │        (on-demand fits)
└──────────┘               └────────┬────────┘
                                    │ reads
                                    ▼
                           ┌─────────────────┐
                           │  Next.js        │
                           │  (Vercel)       │
                           └────────┬────────┘
                                    │
                                    ▼
                                  User
```

### Phase 1 deployment (cheapest)
- Supabase free tier
- Vercel free tier
- GitHub Actions for scrapers (free 2,000 min/month)
- Fly Machines for FastAPI (~$0–3/mo at low traffic)

Total: roughly $0–5/month until traffic picks up.

## 9. Testing strategy

- **Python:** unit tests for each scraper (mocked HTTP), unit tests per fit function, end-to-end test that hits a local Postgres with seed data.
- **TypeScript:** component tests with Vitest + Testing Library, integration tests against a local Supabase via `supabase start`.
- **Schema:** every migration runs against a fresh DB in CI to prove forward-compatibility.

## 10. Things we deliberately defer

- Authentication beyond a single shared key (until users actually exist)
- Row-level security / multi-tenant data isolation
- Real-time WebSocket streaming
- Mobile-optimized layout
- A/B testing or feature flags
- Anything that pushes us past Supabase + Vercel free tiers prematurely

## 11. Things we deliberately commit to from day one

- Numbered SQL migrations (no "drop and recreate")
- `pyproject.toml` with `mypy --strict`
- `.env.example` with every secret name documented
- A `finance-dashboard-dev` Supabase project for local development; `finance-dashboard-prod` for deployed environments only
- Conventional commits + a single `main` branch (this is a solo project)
- `model_version` recorded on every fit row
- `fitted_at` and `data_asof` timestamps everywhere
