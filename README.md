# FX Fair-Value Dashboard

Interactive web dashboard for computing fair-value models of currency pairs.

Users pick:
- A currency pair
- Independent variables (rates, inflation, equities, commodities, vol)
- Frequency, fit window, forecast horizon
- A model family (OLS → GAM → LightGBM → GP → Markov-switching)

Output: central fair-value estimate, uncertainty bands, and an AI-generated explanation of what the chosen model is doing on this data.

## Quick start

You'll want two free Supabase projects: one for dev, one for prod. Develop against the dev one; only CI and Vercel touch prod.

```bash
git clone <this repo>
cd finance-dashboard
cp .env.example .env
# In .env, set DATABASE_URL to your dev Supabase connection string,
# plus ANTHROPIC_API_KEY and any data-source API keys.

# Apply the schema to the dev database
psql "$DATABASE_URL" -f db/migrations/0001_init.sql
psql "$DATABASE_URL" -f db/seed.sql

# Python side — scrapers + ML + FastAPI
cd python
uv sync
uv run python -m scrapers.fred                       # populate USD macros + cross-currency series
uv run uvicorn api.main:app --reload --port 8000      # /fit endpoint

# Web side — Next.js dashboard
cd ../web
pnpm install
pnpm dev
```

Visit `http://localhost:3000/EURUSD`.

## Repo layout

```
db/         schema as numbered SQL migrations (single source of truth)
python/     scrapers + ML pipeline + FastAPI for on-demand fits
web/        Next.js dashboard
docs/       architectural rationale and the build plan
CLAUDE.md   the entry point if you're using Claude Code on this repo
```

## Stack

- **Frontend:** Next.js 14+ App Router, TypeScript, Tailwind, shadcn/ui, Recharts
- **Database:** PostgreSQL on Supabase
- **ML pipeline:** Python — statsmodels, pygam, lightgbm, sklearn, mapie
- **Scrapers:** Python, scheduled via GitHub Actions every 8h
- **LLM explainer:** Anthropic Claude or OpenAI, grounded in fit diagnostics

## Documentation

| If you want... | Read... |
|---|---|
| The entry point for AI coding tools | `CLAUDE.md` |
| Why every choice was made | `docs/ARCHITECTURE.md` |
| The phased build plan | `docs/BUILD_PLAN.md` |
| Schema and caching | `docs/DATA_MODEL.md` |
| Model menu and tradeoffs | `docs/ML_MODELS.md` |
| LLM explainer spec | `docs/LLM_EXPLAINER.md` |

## Status

Pre-alpha. See `docs/BUILD_PLAN.md` for the phase ladder.

## License

TBD.
