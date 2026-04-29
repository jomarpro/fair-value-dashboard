from __future__ import annotations

import argparse
import logging
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
from fredapi import Fred

from shared.aggregate import to_monthly, to_month_end_index
from shared.db import get_conn
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.fred")

CATALOG_PATH = Path(__file__).parent / "series_catalog.toml"


def load_catalog() -> dict[str, dict[str, Any]]:
    with CATALOG_PATH.open("rb") as f:
        data = tomllib.load(f)
    return data["fred"]


def fetch_and_transform(fred: Fred, indicator_id: str, spec: dict[str, Any]) -> pd.Series:
    series_id = spec["series_id"]
    raw = fred.get_series(series_id)
    if not isinstance(raw.index, pd.DatetimeIndex):
        raw.index = pd.to_datetime(raw.index)

    transform = spec.get("transform", "none")
    if transform == "none":
        return to_month_end_index(raw)
    if transform == "monthly_mean":
        return to_monthly(raw, how="mean")
    if transform == "yoy_pct":
        s = to_month_end_index(raw)
        return (s.pct_change(12).dropna() * 100).astype(float)
    raise ValueError(f"unknown transform {transform!r} for {indicator_id}")


def upsert(conn: psycopg.Connection, indicator_id: str, s: pd.Series) -> int:
    rows = [(indicator_id, ts.date(), float(v), "fred") for ts, v in s.items()]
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


def main(only: list[str] | None = None) -> int:
    api_key = os.environ["FRED_API_KEY"]
    fred = Fred(api_key=api_key)
    catalog = load_catalog()
    if only:
        catalog = {k: v for k, v in catalog.items() if k in only}

    conn = get_conn()
    total = 0
    try:
        with scraper_run(conn, "fred") as run:
            for indicator_id, spec in catalog.items():
                logger.info("fetching %s (%s)", indicator_id, spec["series_id"])
                series = fetch_and_transform(fred, indicator_id, spec)
                n = upsert(conn, indicator_id, series)
                conn.commit()
                logger.info("  upserted %d rows", n)
                total += n
            run.set_rows(total)
    finally:
        conn.close()
    return total


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Fetch FRED series into macro_indicators.")
    parser.add_argument("--only", nargs="*", help="Limit to these indicator ids.")
    args = parser.parse_args()
    n = main(args.only)
    logger.info("done: %d total rows upserted", n)
    sys.exit(0)
