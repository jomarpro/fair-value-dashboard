from __future__ import annotations

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(_ENV_PATH)


def get_conn() -> psycopg.Connection:
    url = os.environ["DATABASE_URL"]
    # prepare_threshold=None disables prepared statements, required when the
    # connection string points at Supabase's transaction pooler (port 6543).
    return psycopg.connect(url, autocommit=False, prepare_threshold=None)
