# CLAUDE.md

> Read this first. It's the canonical entry point for any work on this project.

## Project

**FX Fair-Value Dashboard** — an interactive web dashboard that computes fair-value models for major currency pairs.

Users select:
- Currency pair (one of the 6 pairs over the {USD, EUR, CAD, SEK} universe — CHF deferred for v1, see `docs/DATA_SOURCES.md`)
- Independent variables / regressors (interest-rate differentials, CPI, equity returns, oil, vol indices, ...)
- Time frequency (monthly only in v1; the schema is forward-compatible with daily/weekly/quarterly)
- Fit window length and forecast horizon
- Model family (OLS, GAM, LightGBM, Gaussian Process, Markov-switching)

The dashboard renders a central fair-value estimate with uncertainty bands, plus an AI-generated explanation of what the chosen model is doing on this specific fit.

Audience: small (≤10 users initially), but the design is meant to scale to a public research tool.

## Scope (locked in)

- **Currencies:** USD, EUR, CAD, SEK only (4 currencies → 6 pairs). CHF was in scope but is deferred for v1 — Switzerland's macro stack (SECO unemployment, BFS industrial production) doesn't expose clean APIs and FRED's mirrors lag 12–18 months. The catalog and seed are forward-compatible: re-adding CHF is mechanical (see `db/migrations/0002_defer_chf_v1.sql` for the restoration recipe).
- **Modeling frequency:** monthly. Daily series are aggregated to month-end before insert.
- **Variables ingested per currency:** policy rate, headline CPI YoY, unemployment, industrial production, M2 (or equivalent broad money), 2Y/5Y/10Y bond yields.
- **Cross-currency series:** WTI oil, VIX, BCPI (Bank of Canada Commodity Price Index), BIS REER per currency.
- **No core CPI, no equities, no quarterly variables in v1.**
- **Live FX:** stored separately in `live_fx_quotes` for dashboard freshness — never an input to model fitting.

The full source-to-variable mapping with series IDs is in `docs/DATA_SOURCES.md`.

## Stack (locked in)

| Layer | Choice | Why |
|---|---|---|
| Frontend | Next.js 14+ App Router, TypeScript, Tailwind, shadcn/ui | Server components, mature ecosystem, Vercel-native |
| Charts | Recharts (default) or ECharts (if more interactivity needed) | TS-native, declarative |
| Backend | Next.js route handlers + a Python FastAPI service for fitting | Most reads from Next; heavy ML in Python |
| Database | **PostgreSQL on Supabase** (not MySQL) | Materialized views, JSONB, pg_cron, extensions |
| ML pipeline | Python — statsmodels, pygam, lightgbm, sklearn, mapie | Right ecosystem for time-series + uncertainty |
| Scrapers | Python, scheduled every 8h | Reuse existing scraping code from PythonAnywhere |
| Scheduler | GitHub Actions (free) or Fly Machines | No need for always-on infra for batch jobs |
| Hosting | Vercel for `web/`, Supabase for DB, separate host for FastAPI | Cheap, simple, predictable |

## Repo structure

```
finance-dashboard/
├── CLAUDE.md                    # this file — Claude Code reads it first
├── README.md                    # human-facing overview
├── .env.example                 # documents every secret (DATABASE_URL, ANTHROPIC_API_KEY, ...)
│
├── docs/
│   ├── ARCHITECTURE.md          # full design + rationale
│   ├── BUILD_PLAN.md            # phased roadmap with concrete next steps
│   ├── DATA_MODEL.md            # schema + caching strategy
│   ├── ML_MODELS.md             # model menu + tradeoffs
│   └── LLM_EXPLAINER.md         # the agentic feature spec
│
├── db/                          # SCHEMA IS THE CONTRACT
│   ├── migrations/              # numbered, append-only SQL
│   │   └── 0001_init.sql
│   ├── seed.sql                 # sample data for local dev
│   └── README.md
│
├── python/                      # all Python in one project
│   ├── pyproject.toml
│   ├── scrapers/                # one module per data source
│   ├── ml/                      # fit functions, one per model family
│   ├── api/                     # FastAPI service exposing fit endpoints
│   ├── shared/                  # db connection, config, logging
│   └── tests/
│
└── web/                         # Next.js dashboard
    ├── package.json
    ├── app/
    ├── components/
    └── lib/db.ts                # postgres client + types generated from schema
```

## Architectural rules (non-negotiable)

1. **Schema is the contract.** All schema changes go in `db/migrations/` as numbered, append-only SQL files. Both Python (SQLAlchemy or psycopg) and TypeScript (Drizzle/Kysely or `supabase gen types`) generate their types FROM these files. Never define tables in two places.

2. **Cache the fitted model, not the forecast.** Store coefficients, covariance matrix, residual variance, and diagnostics as JSONB in the `fx_fair_value_fits` table. Forecasts and bands are derived on demand from this state. This is ~1KB per fit instead of 10KB+, and it lets the user change horizon/confidence-level sliders without re-fitting.

3. **Cache key includes `data_asof`.** The hash that identifies a fit includes the date of the most recent data row used. When new data lands, old cache rows naturally become unreachable — no explicit invalidation needed. Sweep stale rows nightly with `pg_cron`.

4. **Canonical specs precomputed nightly; user specs cached on first compute.** Hybrid pattern. ~100 textbook FX fair-value specs (UIP, PPP, BEER, monetary models) fit overnight for the 10 pairs. User-driven configs are fit on demand and stored with the same `inputs_hash` key.

5. **The LLM explainer is grounded, structured, cached.** One LLM call per unique `(model, inputs)` combo. Strict JSON output. Reads from `model_explanations` table on subsequent loads. Pass curated `model_facts` to the LLM — never trust its training memory about ML libraries.

6. **Time-series CV only.** Never random k-fold on this data. Use walk-forward (`sklearn.TimeSeriesSplit`) or blocked CV. Any reported R² from non-temporal CV is wrong.

7. **Postgres-first.** Use materialized views, JSONB, GIN indexes, `pg_cron`, the `numeric` type for money. Don't write code that would also run on MySQL.

8. **Python writes; TypeScript reads.** The two halves communicate via Postgres tables, not direct API calls. The dashboard never calls Python in the hot path for canonical specs (they're precomputed). For on-demand user fits, the FastAPI service is called server-side from a Next.js route handler, never from the browser directly.

9. **Every fit persists.** Including `fitted_at`, `model_version`, `data_asof`. This gives you a free forecast-accuracy log for backtesting later.

10. **Local central bank first, FRED as fallback.** Use the local CB API where it publishes the variable cleanly (policy rate, monetary aggregates, FX, bond yields are usually local). Where the local CB doesn't redistribute a national-statistics-office variable (CPI, unemployment, IP for CHF/SEK), use FRED. No yfinance, no paid sources, no scraping. The full per-variable mapping is in `docs/DATA_SOURCES.md`.

## Coding conventions

- **Python:** `ruff` for lint/format, `mypy --strict`, `pytest`. Type-hint everything. No `from x import *`.
- **TypeScript:** strict mode in `tsconfig`, `eslint`, `prettier`. Prefer server components; reach for `'use client'` only when needed.
- **SQL:** lowercase keywords are fine; snake_case identifiers; explicit column lists in INSERT (no `INSERT INTO t VALUES (...)`).
- **Secrets:** `.env` (gitignored). Never commit. `.env.example` shows shape.
- **Commits:** conventional-commits style (`feat:`, `fix:`, `chore:`, `docs:`).

## Local development

There's no local Postgres, no Docker. Two Supabase projects instead:

- **`finance-dashboard-dev`** — connection string in your local `.env`. Use it freely; reset the schema whenever you want.
- **`finance-dashboard-prod`** — connection string in Vercel + GitHub Actions secrets only. Never connect to it from `localhost`.

Local startup:
```bash
cd python && uv run python -m scrapers.fred                     # populate dev DB
cd ../web && pnpm dev                                            # http://localhost:3000
cd ../python && uv run uvicorn api.main:app --reload --port 8000  # FastAPI
```

Three terminals, no containers, no daemons. Apply schema changes by running a new migration against `DATABASE_URL` (the dev one).

## How to approach a new task

When asked to implement something:
1. Read `docs/ARCHITECTURE.md` if the task touches data flow, model design, or caching.
2. Check `db/migrations/` for the current schema state — never assume.
3. Confirm the task fits the phase in `docs/BUILD_PLAN.md` — if not, ask before deviating.
4. For any cross-component change, update the migration AND the consumer code in the same commit.

## Where to find context

| If you need... | Read... |
|---|---|
| The why behind a design choice | `docs/ARCHITECTURE.md` |
| Concrete next steps | `docs/BUILD_PLAN.md` |
| Schema and caching | `docs/DATA_MODEL.md` |
| Model menu and tradeoffs | `docs/ML_MODELS.md` |
| LLM explainer spec | `docs/LLM_EXPLAINER.md` |
| Data sources, series IDs, currency universe | `docs/DATA_SOURCES.md` |
| The current schema | `db/migrations/` |

## What this project is *not*

- Not a real-time tick-streaming app (no WebSockets needed; 8-hour data refresh is fine).
- Not a trading system (no order routing, no broker integrations).
- Not a multi-tenant SaaS (no row-level security beyond basic auth for v1).
- Not a forecasting horse-race (we offer multiple models for *understanding*, not for picking the best forecaster).
