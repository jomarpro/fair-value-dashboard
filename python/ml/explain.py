"""LLM-generated explanations for fitted FX models.

Per docs/LLM_EXPLAINER.md: one call per (fit, prompt_version, facts_version,
llm_model) combo. Strict JSON output enforced via Anthropic's tool-use, so
the model can't escape into prose. The curated model_facts.json is the
source of truth for what each model can and can't do — never the LLM's
training memory.

Phase 6a scope: this module produces an explanation dict, but does not
persist to model_explanations. That wiring lands in 6b.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import psycopg
from anthropic import Anthropic

from shared.db import get_conn

logger = logging.getLogger("ml.explain")

# Bump when the prompt template or system message changes meaningfully.
PROMPT_VERSION = "1"

# Default LLM. Sonnet is cost-effective for ~300-token structured output;
# the system prompt + payload runs ~1.5k input tokens, so per-call cost is
# well under a cent.
DEFAULT_LLM_MODEL = "claude-sonnet-4-6"

_FACTS_PATH = Path(__file__).parent / "model_facts.json"


def _load_model_facts() -> dict[str, Any]:
    with _FACTS_PATH.open() as f:
        return json.load(f)


SYSTEM_PROMPT = """\
You are an explainer for a quant FX fair-value dashboard. A user has just \
fit a model; you describe what *this* fit is doing on *this* data.

Rules:
- Make claims only when supported by the payload. If a diagnostic is \
missing or null, say so explicitly rather than guessing.
- Always reference numbers from the payload (e.g. "R^2 of 0.09", "walk-forward \
RMSE of 0.027") rather than vague qualifiers.
- Use the `model_facts` block as ground truth for what the model can and can't \
capture. Do not rely on your own recollection of the model family.
- Strengths, risks, and when_this_breaks must each be 1-3 short bullets. The \
verdict_sentence is one sentence, plain English, no hedging.
- Speak to a finance-literate user. Standard FX terms (UIP, carry, log-return, \
walk-forward) are fine; explain anything more exotic in a phrase.
- No greetings, no preamble, no markdown. The tool call is the entire output.\
"""


_OUTPUT_TOOL: dict[str, Any] = {
    "name": "emit_explanation",
    "description": "Return the structured explanation for this fit.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "strengths": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 3,
            },
            "risks": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 3,
            },
            "when_this_breaks": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 3,
            },
            "verdict_sentence": {"type": "string"},
        },
        "required": ["strengths", "risks", "when_this_breaks", "verdict_sentence"],
    },
}


def load_fit(conn: psycopg.Connection, inputs_hash: str) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT inputs_hash, pair, regressors, frequency, fit_window_y, "
            "       model_kind, model_version, data_asof, fit_state, diagnostics "
            "FROM fx_fair_value_fits WHERE inputs_hash = %s",
            (inputs_hash,),
        )
        row = cur.fetchone()
    if not row:
        raise ValueError(f"no fit with inputs_hash {inputs_hash!r}")
    cols = (
        "inputs_hash",
        "pair",
        "regressors",
        "frequency",
        "fit_window_y",
        "model_kind",
        "model_version",
        "data_asof",
        "fit_state",
        "diagnostics",
    )
    return dict(zip(cols, row, strict=True))


def build_payload(fit: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """Assemble the structured payload the LLM sees.

    Pulls from the persisted fit row plus the curated facts. Kept small and
    explicit so the LLM has no excuse to invent numbers.
    """
    model_kind = fit["model_kind"]
    model_facts = facts["models"].get(model_kind)
    if model_facts is None:
        raise ValueError(f"no model_facts entry for {model_kind!r}")

    diagnostics = fit["diagnostics"] or {}
    fit_state = fit["fit_state"] or {}
    return {
        "user_selection": {
            "pair": fit["pair"],
            "model": model_kind,
            "model_version": fit["model_version"],
            "regressors": list(fit["regressors"]),
            "frequency": fit["frequency"],
            "fit_window_years": fit["fit_window_y"],
        },
        "fit_diagnostics": {
            "r_squared": diagnostics.get("r_squared"),
            "r_squared_adj": diagnostics.get("r_squared_adj"),
            "walk_forward_rmse": diagnostics.get("walk_forward_rmse"),
            "f_pvalue": diagnostics.get("f_pvalue"),
            "n_observations": fit_state.get("n_obs"),
            "residual_std": fit_state.get("residual_std"),
            "data_asof": fit["data_asof"].isoformat()
            if hasattr(fit["data_asof"], "isoformat")
            else fit["data_asof"],
        },
        "model_facts": model_facts,
    }


def explain(
    payload: dict[str, Any],
    *,
    llm_model: str = DEFAULT_LLM_MODEL,
    client: Anthropic | None = None,
) -> dict[str, Any]:
    """Call the LLM with the structured payload, return the explanation dict.

    Output is enforced via tool-use: Anthropic guarantees the tool input
    matches the schema, so callers can rely on the four keys being present.
    """
    if client is None:
        client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.messages.create(
        model=llm_model,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        tools=[_OUTPUT_TOOL],
        tool_choice={"type": "tool", "name": _OUTPUT_TOOL["name"]},
        messages=[{"role": "user", "content": json.dumps(payload, indent=2)}],
    )
    for block in response.content:
        if block.type == "tool_use" and block.name == _OUTPUT_TOOL["name"]:
            # tool_use.input is already a dict matching the schema.
            return dict(block.input)
    raise RuntimeError(
        "LLM did not call the emit_explanation tool; "
        f"got blocks: {[b.type for b in response.content]}"
    )


def has_explanation(conn: psycopg.Connection, inputs_hash: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM model_explanations WHERE inputs_hash = %s LIMIT 1",
            (inputs_hash,),
        )
        return cur.fetchone() is not None


def upsert_explanation(conn: psycopg.Connection, result: dict[str, Any]) -> None:
    """Insert/update a model_explanations row. The DO UPDATE branch is what
    the 6d regenerate button will use — for the runner's auto-generation
    path we expect to hit DO INSERT every time (we check existence first).
    """
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO model_explanations ("
            "  inputs_hash, llm_model, prompt_version, facts_version, "
            "  payload, output"
            ") VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (inputs_hash) DO UPDATE SET "
            "  llm_model = EXCLUDED.llm_model, "
            "  prompt_version = EXCLUDED.prompt_version, "
            "  facts_version = EXCLUDED.facts_version, "
            "  payload = EXCLUDED.payload, "
            "  output = EXCLUDED.output, "
            "  generated_at = now()",
            (
                result["inputs_hash"],
                result["llm_model"],
                result["prompt_version"],
                result["facts_version"],
                json.dumps(result["payload"]),
                json.dumps(result["output"]),
            ),
        )


def generate(
    conn: psycopg.Connection,
    inputs_hash: str,
    *,
    llm_model: str = DEFAULT_LLM_MODEL,
) -> dict[str, Any]:
    """Load fit + curated facts, build payload, call the LLM, return the
    structured result. Does not write anything.
    """
    facts = _load_model_facts()
    fit = load_fit(conn, inputs_hash)
    payload = build_payload(fit, facts)
    logger.info(
        "explaining %s for %s (%s, %dy, %d regressors)",
        inputs_hash[:12],
        fit["pair"],
        fit["model_kind"],
        fit["fit_window_y"],
        len(fit["regressors"]),
    )
    output = explain(payload, llm_model=llm_model)
    return {
        "inputs_hash": inputs_hash,
        "llm_model": llm_model,
        "prompt_version": PROMPT_VERSION,
        "facts_version": facts["facts_version"],
        "payload": payload,
        "output": output,
    }


def generate_and_persist_if_missing(
    conn: psycopg.Connection,
    inputs_hash: str,
    *,
    llm_model: str = DEFAULT_LLM_MODEL,
) -> dict[str, Any] | None:
    """Hook called from runner.fit_and_persist. Skips silently when the API
    key is missing (so dev/CI still works) and when an explanation already
    exists for this hash (cache hit, no point re-spending). Returns the
    persisted result, or None if skipped.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        logger.info("ANTHROPIC_API_KEY not set; skipping explanation")
        return None
    if has_explanation(conn, inputs_hash):
        logger.info("explanation already exists for %s; skipping", inputs_hash[:12])
        return None
    result = generate(conn, inputs_hash, llm_model=llm_model)
    upsert_explanation(conn, result)
    conn.commit()
    return result


def backfill_canonical_explanations(
    conn: psycopg.Connection,
    *,
    llm_model: str = DEFAULT_LLM_MODEL,
) -> tuple[int, int]:
    """Generate commentary for every canonical fit that doesn't have one yet.

    Used by the nightly GH Actions workflow that runs after fit-canonical:
    new data lands → new inputs_hash → no explanation row → this CLI fills
    it in so the public dashboard shows the commentary panel on first load
    instead of a "Generate AI commentary" button.

    Returns (generated, skipped). Each generation is ~$0.005 on Sonnet.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT f.inputs_hash, f.pair "
            "FROM fx_fair_value_fits f "
            "LEFT JOIN model_explanations e ON e.inputs_hash = f.inputs_hash "
            "WHERE f.is_canonical = true AND e.inputs_hash IS NULL "
            "ORDER BY f.pair"
        )
        rows = cur.fetchall()

    if not rows:
        logger.info("nothing to backfill; all canonical fits have explanations")
        return 0, 0

    logger.info("backfilling %d canonical explanation(s)", len(rows))
    generated = 0
    skipped = 0
    for inputs_hash, pair in rows:
        try:
            result = generate_and_persist_if_missing(conn, inputs_hash, llm_model=llm_model)
            if result is None:
                skipped += 1
                continue
            generated += 1
            logger.info("backfilled %s (%s)", pair, inputs_hash[:12])
        except Exception as e:  # noqa: BLE001 — one failure shouldn't kill the batch
            skipped += 1
            logger.warning("backfill failed for %s (%s): %s", pair, inputs_hash[:12], e)
    return generated, skipped


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Generate LLM explanations for fits.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--inputs-hash", help="single fit's inputs_hash to explain")
    group.add_argument(
        "--backfill-canonical",
        action="store_true",
        help="generate commentary for every canonical fit missing one (nightly mode)",
    )
    parser.add_argument(
        "--llm-model",
        default=DEFAULT_LLM_MODEL,
        help=f"Anthropic model id (default: {DEFAULT_LLM_MODEL})",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="upsert the single-fit result (ignored in --backfill-canonical)",
    )
    args = parser.parse_args()

    conn = get_conn()
    try:
        if args.backfill_canonical:
            generated, skipped = backfill_canonical_explanations(
                conn, llm_model=args.llm_model
            )
            logger.info("done: %d generated, %d skipped", generated, skipped)
            sys.exit(0)

        result = generate(conn, args.inputs_hash, llm_model=args.llm_model)
        if args.persist:
            upsert_explanation(conn, result)
            conn.commit()
            logger.info("persisted explanation for %s", args.inputs_hash[:12])
    finally:
        conn.close()

    json.dump(result["output"], sys.stdout, indent=2)
    sys.stdout.write("\n")
