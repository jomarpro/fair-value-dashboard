# LLM Explainer

> The agentic feature: an LLM that explains what *this* model is doing on *this* data. Grounded in numbers. Cached. Structured output.

## Goal

When a user picks a model and sees the chart, the dashboard shows a short, contextual paragraph explaining:
- What this model is doing well
- What its risks are on this fit
- When it would break

The commentary references actual diagnostics (R², walk-forward RMSE, residual autocorrelation, top SHAP features). It doesn't recite generic "LightGBM is a gradient boosting library" boilerplate — it talks about *this fit*.

## Design choice: grounded explainer (not chat, not advisor)

Four flavors were considered. We chose the second:

| Flavor | What it does | Verdict |
|---|---|---|
| ① Static card | Hand-written copy per model | Not really agentic; static text |
| **② Grounded explainer** | One LLM call per fit, sees real diagnostics | **v1 — this** |
| ③ Advisor | Sees diagnostics for ALL models, recommends one | v2; needs all models fit per request |
| ④ Tool-calling agent | Can re-fit on user's behalf via tools | v3+; UX complexity, latency, cost |

Reasons for v1 = ②:
- Adds genuine value (commentary reflects actual data) without UX risk.
- Cleanly cacheable (one row per `inputs_hash` in `model_explanations`).
- Cheap (≤$0.01 per unique fit).
- Easy to upgrade to ③ later by changing the payload.

## Prompt structure

The LLM receives a structured payload, not free-form text:

```json
{
  "user_selection": {
    "pair": "EURUSD",
    "model": "lightgbm",
    "regressors": ["ir_diff_2y", "cpi_diff", "brent"],
    "frequency": "monthly",
    "fit_window_years": 10
  },
  "fit_diagnostics": {
    "r_squared": 0.71,
    "walk_forward_rmse": 0.0082,
    "walk_forward_rmse_vs_ols_baseline": -0.12,
    "n_observations": 216,
    "residual_autocorr": 0.31,
    "top_shap": [
      {"feature": "ir_diff_2y", "contribution": 0.52},
      {"feature": "brent", "contribution": 0.31},
      {"feature": "cpi_diff", "contribution": 0.17}
    ]
  },
  "model_facts": {
    "name": "LightGBM",
    "family": "gradient_boosted_trees",
    "captures": ["non_linearity", "interactions", "feature_thresholds"],
    "limitations": ["no_mean_reversion_prior", "overfits_small_samples"],
    "min_sample_suggested": 300,
    "native_uncertainty": false,
    "uncertainty_method": "conformal_via_mapie"
  },
  "context": {
    "current_residual_vs_fair": 0.024,
    "regime_note": "post-hike-cycle"
  }
}
```

Output schema (strict):
```json
{
  "strengths": ["..."],
  "risks": ["..."],
  "when_this_breaks": ["..."],
  "verdict_sentence": "..."
}
```

## System prompt principles

- "You are an explainer for a quant FX dashboard."
- "Make claims only when supported by the payload. If a diagnostic is missing, say so."
- "Always reference numbers (e.g., 'R² of 0.71') rather than vague qualifiers."
- "Output strictly the JSON schema. No prose outside it."
- "Use the `model_facts` block as ground truth for what the model can and can't do."

## Curated `model_facts` (NOT from the LLM's training memory)

Stored in `python/ml/model_facts.json`, version-controlled. One entry per model:

```json
{
  "facts_version": "1",
  "models": {
    "ols": { ... },
    "ecm": { ... },
    "gam": { ... },
    "lightgbm": { ... },
    "gp": { ... },
    "markov": { ... }
  }
}
```

Why curated: LLM training knowledge of ML libraries is patchy and goes stale. We want explanations that match *our* understanding, not the LLM's recollection of a 2022 blog post.

When you update facts, bump `facts_version`. The next call regenerates explanations (old ones are still readable but flagged as stale).

## Storage

```sql
CREATE TABLE model_explanations (
  inputs_hash      TEXT PRIMARY KEY REFERENCES fx_fair_value_fits(inputs_hash) ON DELETE CASCADE,
  llm_model        TEXT NOT NULL,           -- e.g. 'claude-sonnet-4-6'
  prompt_version   TEXT NOT NULL,
  facts_version    TEXT NOT NULL,
  payload          JSONB NOT NULL,          -- exact prompt for reproducibility
  output           JSONB NOT NULL,          -- strict-schema response
  generated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

Cascade delete: when a fit is purged, its explanation goes with it.

## Generation lifecycle

1. New fit lands in `fx_fair_value_fits`.
2. Async kick-off: Python worker picks up new rows lacking an explanation, calls the LLM, writes to `model_explanations`.
3. Dashboard reads both tables for any view.
4. If `model_explanations` row missing on read: dashboard shows a "generating…" placeholder and polls (or uses Supabase realtime).

## Hallucination guardrails

1. **Constrained output schema.** Strict JSON. The LLM can't escape into rambling.
2. **Number-grounded claims.** Every risk and strength references a payload number.
3. **Curated facts.** Don't trust LLM memory; pass it our cheat sheet.
4. **Visible disclaimer.** "Auto-generated · facts v1 · regenerate" line in the UI.
5. **Regenerate button.** If a user disagrees, they can trigger a re-run. (Audit-log it.)

## UX

- **First generation:** stream the response (1–2s of arriving tokens makes it feel "alive").
- **Subsequent loads:** read from cache; instant.
- **Layout:** small panel under the model selector and diagnostic strip. Single paragraph + bullets, not a wall of text.
- **No chat box.** Don't expand the LLM's surface area. A "regenerate" button is the only interaction.

## Cost

- Per call: ~1.5k input tokens + ~300 output tokens. Roughly $0.005–$0.01 on a frontier model.
- Total for ~200 canonical specs: under $2.
- User-driven specs: bounded by realistic user activity, probably <$5/month even at modest traffic.

## Versioning & re-generation

Three things can invalidate an explanation:
1. **Prompt template changes** → bump `prompt_version`.
2. **`model_facts` changes** → bump `facts_version`.
3. **LLM model changes** → new `llm_model` value.

Strategy: don't auto-invalidate on version bump. Instead, the UI shows "explanation generated against v1; current is v2 — regenerate?" Users opt in. Avoids surprise costs.

## Out of scope for v1

- Multi-turn chat
- Tool-calling (the LLM cannot trigger fits or fetch data)
- Cross-fit advisor recommendations
- User-customizable prompt templates
