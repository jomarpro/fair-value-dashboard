from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(_ENV_PATH)


def get_conn() -> psycopg.Connection:
    url = os.environ["DATABASE_URL"]
    # prepare_threshold=None disables prepared statements, required when the
    # connection string points at Supabase's transaction pooler (port 6543).
    return psycopg.connect(url, autocommit=False, prepare_threshold=None)


def upsert_macro_indicators(
    conn: psycopg.Connection,
    indicator_id: str,
    source: str,
    series: pd.Series,
) -> int:
    rows = [(indicator_id, ts.date(), float(v), source) for ts, v in series.items()]
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO macro_indicators (indicator_id, observation_date, value, source) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (indicator_id, observation_date) "
            "DO UPDATE SET value = EXCLUDED.value, "
            "              source = EXCLUDED.source, "
            "              ingested_at = now()",
            rows,
        )
    return len(rows)


def upsert_prices(
    conn: psycopg.Connection,
    pair: str,
    source: str,
    series: pd.Series,
) -> int:
    # Reference rates only carry close_px — open/high/low stay NULL until we
    # add a tick or OHLC source.
    rows = [(pair, ts.date(), float(v), source) for ts, v in series.items()]
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO prices (pair, trade_date, close_px, source) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (pair, trade_date) "
            "DO UPDATE SET close_px = EXCLUDED.close_px, "
            "              source = EXCLUDED.source, "
            "              ingested_at = now()",
            rows,
        )
    return len(rows)


def upsert_live_fx_quotes(
    conn: psycopg.Connection,
    quotes: list[tuple[str, datetime, float]],
    source: str,
) -> int:
    # quotes: [(pair, quoted_at, rate), ...]. Reuses the (pair, quoted_at)
    # primary key — same date+time combo idempotently overwrites.
    if not quotes:
        return 0
    rows = [(p, ts, float(r), source) for p, ts, r in quotes]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO live_fx_quotes (pair, quoted_at, rate, source) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (pair, quoted_at) "
            "DO UPDATE SET rate = EXCLUDED.rate, "
            "              source = EXCLUDED.source",
            rows,
        )
    return len(rows)
