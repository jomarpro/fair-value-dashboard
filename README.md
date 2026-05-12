# FX Fair-Value Dashboard

Interactive web dashboard for computing and explaining fair-value models on major currency pairs. Built as a research tool — every fit references real diagnostics, no black boxes.

![Dashboard screenshot showing the EUR/USD pair page with sidebar controls, the fitted central + 95%-band chart, model diagnostics, and AI-generated commentary](docs/screenshots/dashboard.png)

## What it does

For each of the 6 active currency pairs (USD/EUR/CAD/SEK universe):

- **Picks a spec.** Sidebar lets the user choose regressors (per-currency macros, term-structure spreads, cross-currency differentials, global commodity / vol series), a 2/5/10/15-year fit window, and a 2Y/5Y/10Y/All chart history range.
- **Fits OLS on log-returns.** [statsmodels](https://www.statsmodels.org/) under the hood, with `TimeSeriesSplit` walk-forward cross-validation so the reported RMSE isn't leaking future data.
- **Caches the fit, not the forecast.** Coefficients, covariance matrix, residual variance, and diagnostics persist to Postgres keyed by an `inputs_hash` over the canonical spec. The chart re-derives bands on the fly from `fit_state`, so changing the display range is free.
- **Explains the fit.** On demand, an LLM (Anthropic Claude Sonnet) reads the fit's actual diagnostics + a curated `model_facts.json` cheat sheet and emits a structured `{verdict, strengths, risks, when_this_breaks}` block grounded in the numbers. Cached per fit so re-renders are instant.

## Architecture

```
                                    GitHub Actions (cron)
                                            │
                       ┌────── scrapers ────┴────── canonical fits ──────┐
                       │                                                 │
       FRED / ECB /    │                                                 │   Anthropic
       BoC / Riksbank ─┘                                                 │   Claude API
                                                                         │       ▲
                                          ┌──────────────────────────┐   │       │
                                          │  Supabase Postgres        │  │       │
                                          │   prices                  │  │       │
                                          │   macro_indicators        │  │       │
                                          │   fx_fair_value_fits      │◄─┘       │
                                          │   model_explanations      │◄─────────┤
                                          └──────────┬───────────────┘           │
                                                     │                           │
                          ┌──────────────────────────┼──────────────┐            │
                          │                          │              │            │
                  ┌───────▼──────┐         ┌─────────▼────────┐     │            │
                  │   Next.js    │ ────►   │  FastAPI         │ ────┘            │
                  │   (Vercel)   │         │  /fit            │                  │
                  │              │ ────────│  /explanation    │ ─────────────────┘
                  └──────────────┘         └──────────────────┘
                          ▲
                          │
                       browser
```

- **Python writes; TypeScript reads.** The two halves never call each other directly — they communicate via Postgres. The only exception is the Next.js route handler that proxies to FastAPI on cache miss.
- **Hash-keyed caching.** Every distinct spec produces an `inputs_hash` (canonical-JSON SHA256). Both halves agree on the normalization (sorted regressors, ISO dates, tight separators), so the same logical spec always lands the same row.

## Stack

| Layer | Choice |
|---|---|
| Frontend | Next.js 16, TypeScript, Tailwind, Recharts |
| API for fits + explanations | FastAPI, pydantic |
| ML | statsmodels OLS, scikit-learn time-series CV |
| Database | PostgreSQL on Supabase |
| LLM | Anthropic Claude Sonnet, tool-use for strict JSON output |
| Scrapers | Python, scheduled via GitHub Actions |
| Hosting | Vercel + Vercel Python Functions (in progress, see Phase 7) |

## Quick start

You need two free Supabase projects: one for dev, one for prod. Develop against the dev one; only CI and Vercel touch prod.

```bash
git clone https://github.com/jomarpro/fair-value-dashboard.git
cd fair-value-dashboard
cp .env.example .env
# Fill in DATABASE_URL (dev Supabase), ANTHROPIC_API_KEY,
# FRED_API_KEY, etc. Everything is documented in .env.example.

# Apply the schema
psql "$DATABASE_URL" -f db/migrations/0001_init.sql
psql "$DATABASE_URL" -f db/seed.sql

# Python side — scrapers, ML, FastAPI
cd python
uv sync
uv run python -m scrapers.fred                    # populate USD macros
uv run python -m ml.run_canonical                 # land canonical OLS fits
uv run uvicorn api.main:app --reload --port 8000  # /fit + /explanation

# Web side — Next.js dashboard
cd ../web
pnpm install
pnpm dev
```

Visit http://localhost:3000/EURUSD.

## Repo layout

```
db/         schema as numbered SQL migrations (single source of truth)
python/     scrapers, ml/, api/ (FastAPI), shared/
web/        Next.js dashboard (app router)
docs/       architectural rationale and the build plan
CLAUDE.md   entry point if you're using Claude Code on this repo
```

## Documentation

| If you want... | Read... |
|---|---|
| The entry point for AI coding tools | `CLAUDE.md` |
| Why every choice was made | `docs/ARCHITECTURE.md` |
| The phased build plan (we're on Phase 7) | `docs/BUILD_PLAN.md` |
| Schema and caching strategy | `docs/DATA_MODEL.md` |
| Model menu and tradeoffs | `docs/ML_MODELS.md` |
| LLM explainer spec | `docs/LLM_EXPLAINER.md` |
| Data sources and series IDs | `docs/DATA_SOURCES.md` |

## Status

Phases 0–6 done locally:

- 0–2: repo, schema, scrapers (running nightly to prod via GitHub Actions)
- 3: canonical OLS fits land in `fx_fair_value_fits`
- 4: dashboard MVP — chart with bands
- 5: interactive sidebar — regressors, window, history range
- 6: LLM commentary on demand, structured + cached

Phase 7 (hosting) is in progress. Phase 8 (polish — GAM, LightGBM, backtest, etc.) is the open backlog.

## License

TBD.
