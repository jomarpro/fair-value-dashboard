"""FastAPI fit service.

POST /fit accepts a normalized spec, runs the runner pipeline, and returns
the persisted row. Idempotent via the inputs_hash primary key in
fx_fair_value_fits — repeat calls overwrite identical rows in place.

The Next.js route handler checks the DB cache first; this service is only
hit on a miss, so we don't pre-check here. Run with:

    cd python && uv run uvicorn api.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ml.explain import generate_and_persist_if_missing
from ml.runner import (
    fit_and_persist,
    latest_model_version,
    supported_model_kinds,
)
from shared.db import get_conn

logger = logging.getLogger("api.main")


class FitRequest(BaseModel):
    pair: str = Field(min_length=6, max_length=6)
    regressors: list[str] = Field(min_length=1)
    frequency: str = "monthly"
    fit_window_y: int = Field(default=10, ge=2, le=30)
    model_kind: str = "ols"
    model_version: str | None = None  # falls back to runner.latest_model_version


app = FastAPI(title="fair-value fit service")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/fit")
def fit(req: FitRequest) -> dict[str, Any]:
    if req.model_kind not in supported_model_kinds():
        raise HTTPException(
            status_code=400,
            detail=f"unsupported model_kind {req.model_kind!r}; "
            f"supported: {supported_model_kinds()}",
        )
    spec = {
        "pair": req.pair.upper(),
        "regressors": req.regressors,
        "frequency": req.frequency,
        "fit_window_y": req.fit_window_y,
        "model_kind": req.model_kind,
        "model_version": req.model_version or latest_model_version(req.model_kind),
    }
    conn = get_conn()
    try:
        return fit_and_persist(conn, spec, is_canonical=False)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    finally:
        conn.close()


class ExplainRequest(BaseModel):
    inputs_hash: str = Field(min_length=64, max_length=64)


@app.post("/explanation")
def explanation(req: ExplainRequest) -> dict[str, Any]:
    """Generate-if-missing and return the model_explanations row.
    Idempotent: a second call with the same inputs_hash returns the same row
    without re-spending on the LLM.
    """
    conn = get_conn()
    try:
        result = generate_and_persist_if_missing(conn, req.inputs_hash)
        if result is not None:
            return result
        # Already-cached path: read what's there and return the same shape.
        with conn.cursor() as cur:
            cur.execute(
                "SELECT inputs_hash, llm_model, prompt_version, facts_version, "
                "       payload, output "
                "FROM model_explanations WHERE inputs_hash = %s",
                (req.inputs_hash,),
            )
            row = cur.fetchone()
        if not row:
            # Reachable only when ANTHROPIC_API_KEY is missing: skipped
            # generation, no existing row.
            raise HTTPException(
                status_code=503,
                detail="explainer unavailable (ANTHROPIC_API_KEY not set on server)",
            )
        return {
            "inputs_hash": row[0],
            "llm_model": row[1],
            "prompt_version": row[2],
            "facts_version": row[3],
            "payload": row[4],
            "output": row[5],
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    finally:
        conn.close()
