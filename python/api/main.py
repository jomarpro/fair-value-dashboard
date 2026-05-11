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
