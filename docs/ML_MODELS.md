# ML Models

> The menu of model families offered to users, ranked for an FX fair-value dashboard. Each entry includes what it captures, what it can't, and the Python library to use.

## Decision context

- **Sample size:** monthly data over 15–20 years ≈ 180–240 points. Small. The model menu is sized for this regime.
- **Time series, not iid:** standard k-fold CV will leak future info. Use `sklearn.TimeSeriesSplit`.
- **"Fair value" semantics:** users expect a mean-reverting equilibrium estimate, not pure forecasting. Tree models don't encode mean reversion; ECM does explicitly.
- **Explainability matters more than raw accuracy.** This is a research dashboard, not a black-box trader.

The small-sample regime tightens the model menu significantly: aggressive ensembles (deep trees, large LightGBM) overfit; structured models (ECM, GAM, GP) shine. Treat this as a constraint, not a limitation.

## The five tiers

### Tier 1 — Linear / econometric

| Model | Strength | Library |
|---|---|---|
| OLS | Baseline, fully interpretable | `statsmodels.OLS` with HAC covariance |
| Ridge / ElasticNet | Handles multicollinearity when user picks many regressors | `sklearn.linear_model` |
| ECM (cointegration) | Encodes long-run equilibrium explicitly — the only "true" fair value semantics | `statsmodels.tsa.vecm.VECM` |
| Quantile regression | Asymmetric bands without Gaussian assumption | `statsmodels.QuantReg` |

Use HAC (Newey-West) standard errors on OLS by default — FX residuals are serially correlated.

### Tier 2 — Smooth additive (recommended sweet spot)

| Model | Strength | Library |
|---|---|---|
| GAM | y = f₁(x₁) + f₂(x₂) + … with smooth splines per regressor | `pygam` (preferred) or `statsmodels.gam` |

Why GAM is special for this dashboard: the per-variable curves `fᵢ(xᵢ)` are directly chartable. The dashboard can show "here's the shape the model learned for IR-differential → FX." That's exactly what users want to understand.

### Tier 3 — Tree ensembles

| Model | Strength | Library |
|---|---|---|
| LightGBM | Best raw predictive accuracy on tabular data, captures interactions | `lightgbm` |
| Random Forest | Less hyperparameter-sensitive, more forgiving | `sklearn.ensemble.RandomForestRegressor` |

Explainability via `shap` (per-prediction Shapley values). On ~200 monthly points, be aggressive with regularization: shallow trees (`max_depth=3`), strict early stopping, large `min_data_in_leaf`. Fewer than ~150 observations: prefer GAM or GP.

**Important caveat:** tree models predict "best fit given current macros," not "long-run equilibrium." For a dashboard whose explicit purpose is "fair value," this matters. Consider hybrid: ECM for long-run, LightGBM for short-run residual.

### Tier 4 — Bayesian / kernel

| Model | Strength | Library |
|---|---|---|
| Gaussian Process | Native predictive distribution → bands come free | `sklearn.GaussianProcessRegressor` or `GPy` |
| BART | Bayesian non-linear with proper posterior | `bartpy` |

GPs scale O(N³). At our scope (N≈180–240 monthly points) the cubic cost is negligible — fits land in well under a second. This is arguably the model best matched to the sample size we have.

### Tier 5 — Regime-aware

| Model | Strength | Library |
|---|---|---|
| Threshold regression | Different coefficients above/below a regressor threshold | `statsmodels.tsa` (custom) |
| Markov-switching | Hidden states with their own coefficients; chartable state probabilities | `statsmodels.tsa.regime_switching` |

These feel most "like finance" — they explicitly model the idea that the relationship shifts in crises, rate-cut cycles, etc. Bonus: state probabilities are chartable, which makes for a great "here's when the model thinks the regime changed" visual.

## Universal uncertainty: conformal prediction

Library: `mapie` (`pip install mapie`).

Wrap any model. On a held-out calibration set, compute residuals. The 95th percentile of |residual| becomes the band width. Coverage guarantee holds regardless of the model's distributional assumptions.

For time series: use `MapieTimeSeriesRegressor` (block-aware). This avoids the iid assumption that breaks vanilla conformal on temporal data.

This is the answer to "how do I get bands on a LightGBM or GAM model?" — same machinery as OLS, no Gaussian assumption needed.

## Recommended progression for the user

1. Start: **OLS with HAC** — the baseline everything else is compared to.
2. First upgrade: **GAM** — interpretable non-linearity, per-variable curves visible in the dashboard.
3. Power user: **LightGBM + SHAP** — best raw fit, explained via Shapley values.
4. Researcher: **Gaussian Process** — natural uncertainty, smooth response surfaces.
5. Specialist: **Markov-switching** — when "the relationship changes during regimes" is the user's hypothesis.

All five wrapped in the same MAPIE conformal-prediction layer for consistent bands.

## Diagnostics every fit returns

Stored in `diagnostics` JSONB on every `fx_fair_value_fits` row:

- `r_squared`, `adj_r_squared`
- `in_sample_rmse`
- `walk_forward_rmse` — held-out via `TimeSeriesSplit`
- `walk_forward_rmse_vs_ols_baseline` — relative number, easier to interpret
- `n_observations`
- `durbin_watson` — serial correlation of residuals
- `adf_residuals_pvalue` — stationarity check
- `p_values` (where applicable)
- `fit_duration_ms`
- `warnings[]`

These feed two consumers:
1. The diagnostic strip in the UI (one line of numbers under the model selector).
2. The LLM explainer (so its commentary is grounded in actual fit numbers, not vague claims).

## Things explicitly out of scope for v1

- Deep neural networks (MLP, LSTM, Transformer) — sample is too small to benefit.
- AutoML / automatic model selection — we want the user to choose with informed help, not abdicate.
- Online learning / streaming updates — full re-fits on an 8h cadence are fine.
- Multi-target models (e.g. one model fitting all pairs jointly) — pair-by-pair is simpler and explainable.
