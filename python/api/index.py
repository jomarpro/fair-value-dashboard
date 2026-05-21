"""Vercel Python Functions entry point.

Re-exports the FastAPI app defined in api/main.py so a single serverless
function can handle every route via the catch-all rewrite in vercel.json.

Local dev still uses `uvicorn api.main:app --port 8000`; this file is for
the production Vercel deploy.
"""
from __future__ import annotations

from api.main import app

__all__ = ["app"]
