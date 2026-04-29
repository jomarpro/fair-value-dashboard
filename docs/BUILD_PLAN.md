# Build Plan

> Phased roadmap. Each phase is independently shippable and ends in a working demo. When in doubt, finish the current phase before starting the next.

## Phase 0 — Repo skeleton + Supabase projects (½ day)

**Goal:** clone-able repo, two Supabase projects ready, no local DB to manage.

- `git init`, `pnpm` for `web/`, `uv` for `python/`
- Top-level files: `CLAUDE.md`, `README.md`, `.env.example`, `.gitignore`
- Empty folders: `db/migrations/`, `python/`, `web/`, `docs/`
- Create two free Supabase projects: `finance-dashboard-dev` and `finance-dashboard-prod`
- Put the dev project's connection string in your local `.env`. The prod one stays in Vercel + GitHub Actions secrets only.
- `.env.example` documents every secret (`DATABASE_URL`, `ANTHROPIC_API_KEY`, source API keys) without their values.

**Done when:** a fresh `git clone && cp .env.example .env` and filling in the dev `DATABASE_URL` is enough to run `psql "$DATABASE_URL" -c "SELECT 1"` successfully.

## Phase 1 — Schema applied (½ day)

**Goal:** `db/migrations/0001_init.sql` applied to the dev Supabase project.

- Write `0001_init.sql` per `docs/DATA_MODEL.md`:
  - `fx_pairs`, `prices`, `indicators`, `macro_indicators`
  - `fx_fair_value_fits`, `model_explanations`, `analysis_cache`, `scraper_runs`
  - All indexes
- Apply with `psql "$DATABASE_URL" -f db/migrations/0001_init.sql` (or paste into Supabase SQL editor)
- Add `db/seed.sql` with one pair (EURUSD), ~100 fake prices, 2–3 indicator rows
- Document the migration workflow in `db/README.md`: every new migration is a new file; apply it explicitly to the dev DB; never edit a merged migration

**Done when:** `SELECT * FROM prices LIMIT 5` returns seed data on the dev Supabase project.

## Phase 2 — First scrapers, real data lands (2–3 days)

**Goal:** real monthly data populates the `prices`, `macro_indicators`, and `live_fx_quotes` tables on a schedule.

Six scraper modules in priority order — see `docs/DATA_SOURCES.md` for the full source-to-variable matrix and starter series IDs:

1. **`fred.py`** — USD everything; CHF/SEK macros where local CB doesn't cover; cross-currency (oil, VIX, REER); FX cross-check. Requires `FRED_API_KEY` in env.
2. **`ecb.py`** — EUR everything via SDMX (HICP, refi rate, deposit rate, M3, yield curve, FX reference rates).
3. **`boc.py`** — CAD everything via Valet (policy rate, CPI, M2, bond yields, BCPI).
4. **`snb.py`** — CHF policy rate, M2, bond yields (only what SNB publishes; CPI/unemployment/IP fall back to FRED).
5. **`riksbank.py`** — SEK policy rate, M2, bond yields via SWEA (other macros fall back to FRED).
6. **`live_fx.py`** — Frankfurter API for live spot FX into `live_fx_quotes` only. Never used for modeling.

Shared infrastructure first:

- `python/pyproject.toml` with: `httpx`, `psycopg[binary]`, `pydantic`, `python-dotenv`, `pandas`, `pytest`, `ruff`, `mypy`, `fredapi`.
- `python/shared/db.py` — connection helper reading `DATABASE_URL`.
- `python/shared/aggregate.py` — daily-to-monthly aggregator (month-end close for FX, monthly average for yields).
- `python/scrapers/series_catalog.toml` — every series ID, with `# VERIFY` flagged at first run.
- Each scraper logs to `scraper_runs` (started/finished, rows written, error).

Build sequence:
1. Ship `fred.py` first — it covers the most ground and unblocks USD modeling.
2. Add `ecb.py` next — unblocks EUR.
3. Add `boc.py`, `snb.py`, `riksbank.py` in any order.
4. Add `live_fx.py` last (it's a UI-only concern).

Wire to GitHub Actions `.github/workflows/scrape.yml`. Monthly cadence is enough for modeling data; the live FX scraper runs more often (e.g. hourly) since it's the freshness feed.

**Done when:** GitHub Actions run successfully, every Phase-2 indicator listed in `docs/DATA_SOURCES.md` has at least 5 years of monthly history, and `scraper_runs` shows green.

## Phase 3 — First fit, end to end (1–2 days)

**Goal:** OLS fit lands in `fx_fair_value_fits`, end to end.

- `python/ml/fit_ols.py` — fit an OLS regression of EURUSD log-return on a couple of macro regressors
- Compute walk-forward RMSE via `TimeSeriesSplit`
- Serialize `fit_state` (coefficients, covariance, residual std) and `diagnostics` to JSONB
- Hash inputs to produce `inputs_hash` (canonical-JSON SHA256 helper in `python/shared/hashing.py`)
- Insert into `fx_fair_value_fits`
- One canonical spec, run via a CLI command: `python -m python.ml.run_canonical`

**Done when:** a single row lands in `fx_fair_value_fits` for a known canonical EURUSD spec, and you can re-run the script idempotently (no duplicate rows).

## Phase 4 — Dashboard MVP (2–3 days)

**Goal:** Next.js app reads from Supabase and renders a chart.

- `web/` initialized with `npx create-next-app@latest` (App Router, TS, Tailwind)
- `web/lib/db.ts` — connection via `@supabase/supabase-js` or direct `pg`
- One server component page: `app/[pair]/page.tsx`
- Pulls latest `fx_fair_value_fits` row + price history
- Derives forecast on the server from `fit_state` (port the math from Python — for OLS it's a few lines)
- Renders central + bands with Recharts

**Done when:** visiting `/EURUSD` shows a chart with price history and the fitted central + bands. No interaction yet.

## Phase 5 — User selects regressors + model (3–4 days)

**Goal:** The dashboard becomes interactive.

- Sidebar UI: pair dropdown, regressor multiselect, frequency, fit window, model
- On change: compute `inputs_hash` client-side, ask Next.js route handler for the fit
- Route handler: `SELECT ... WHERE inputs_hash = $1`
- If hit: return the fit + derive forecast
- If miss: call FastAPI `/fit` endpoint — implement minimal version in `python/api/main.py`
- Add GAM as a second model option (`python/ml/fit_gam.py` using `pygam`)

**Done when:** user can flip between OLS and GAM, change regressors, and see the chart update — first time slow (fit) then instant (cache).

## Phase 6 — LLM explainer (2 days)

**Goal:** the agentic feature lands.

- `python/ml/model_facts.json` (curated)
- `python/ml/explain.py` — wraps Anthropic / OpenAI client with strict output schema
- Insert into `model_explanations` after every new fit
- `web/components/AiCommentary.tsx` — reads from cache, shows skeleton while generating
- Streaming version of the endpoint (server-sent events) for first-paint feel
- Disclaimer + regenerate button

**Done when:** picking a new (model, inputs) combo shows streamed AI commentary tied to the actual diagnostics.

## Phase 7 — Polish (ongoing)

In rough priority order:

- LightGBM as a third model option, with SHAP feature contributions in `top_shap`
- Walk-forward RMSE strip in the UI ("vs OLS baseline: -12%")
- Per-variable response curves for GAM (chartable `f₁(x₁), f₂(x₂), …`)
- Markov-switching model with chartable state probabilities
- Conformal prediction (`mapie`) wrapper applied uniformly across models
- `pg_cron` job to sweep `analysis_cache` and very old non-canonical fits
- Nightly batch job that fits the ~200 canonical specs (`python -m python.ml.run_canonical_all`)
- Auth (Supabase Auth) when there's more than one user
- Backtest dashboard: join `forecasts` to actual `prices` for accuracy tracking

## Concrete first three commits

```
chore: initial repo skeleton, Supabase dev project wired up
feat(db): 0001_init.sql with prices and fits tables
feat(scraper): FRED scraper covering USD policy rate, CPI, unemployment, bond yields
```

## Anti-goals (don't build these in v1)

- User accounts beyond a single shared session
- Mobile-first responsive layout
- WebSocket streaming
- Real-time price ticks
- Trading / order routing
- Multiple model comparison side-by-side (defer to Phase 8+)

## Decision triggers

If the answer is "yes" to one of these, pause the current phase and re-plan:

- "Do I need to add a new column to a table that's already in production?" → migration discipline matters now.
- "Is a single Python service tying up the FastAPI worker for >5s?" → split into a queue (Celery/RQ) + worker.
- "Are LLM costs running away?" → audit the `model_explanations` table for excessive regenerations.
- "Is anyone else going to commit to this repo?" → revisit the monorepo / branch strategy / CODEOWNERS.

## When you're stuck

Read in this order:
1. `CLAUDE.md` (the rules)
2. `docs/ARCHITECTURE.md` (the why)
3. `docs/DATA_MODEL.md` (the schema)
4. `docs/ML_MODELS.md` (model menu)
5. `docs/LLM_EXPLAINER.md` (LLM spec)

If still stuck: open a GitHub issue describing the conflict between the docs and the task. Update the docs as part of the resolution.
