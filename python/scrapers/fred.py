from __future__ import annotations

import argparse
import logging
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

import pandas as pd
from fredapi import Fred

from shared.aggregate import to_month_end_index, to_monthly
from shared.db import get_conn, upsert_macro_indicators
from shared.retry import call_with_retry
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.fred")

CATALOG_PATH = Path(__file__).parent / "series_catalog.toml"


def load_catalog() -> dict[str, dict[str, Any]]:
    with CATALOG_PATH.open("rb") as f:
        data = tomllib.load(f)
    return data["fred"]


def fetch_and_transform(fred: Fred, indicator_id: str, spec: dict[str, Any]) -> pd.Series:
    series_id = spec["series_id"]
    raw = call_with_retry(lambda: fred.get_series(series_id), label=series_id)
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


def main(only: list[str] | None = None) -> int:
    api_key = os.environ["FRED_API_KEY"]
    fred = Fred(api_key=api_key)
    catalog = load_catalog()
    if only:
        catalog = {k: v for k, v in catalog.items() if k in only}

    conn = get_conn()
    total = 0
    failed: list[tuple[str, str]] = []
    try:
        with scraper_run(conn, "fred") as run:
            for indicator_id, spec in catalog.items():
                logger.info("fetching %s (%s)", indicator_id, spec["series_id"])
                try:
                    series = fetch_and_transform(fred, indicator_id, spec)
                    n = upsert_macro_indicators(conn, indicator_id, "fred", series)
                    conn.commit()
                    logger.info("  upserted %d rows", n)
                    total += n
                except Exception as exc:
                    conn.rollback()
                    logger.error("  %s failed after retries: %s", indicator_id, exc)
                    failed.append((indicator_id, str(exc)))
            run.set_rows(total)
            if failed:
                names = ", ".join(f"{i} ({e})" for i, e in failed)
                raise RuntimeError(
                    f"{len(failed)}/{len(catalog)} series failed after retries: {names}"
                )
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
