from __future__ import annotations

import argparse
import io
import logging
import sys
import tomllib
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from shared.aggregate import to_monthly, to_month_end_index
from shared.db import get_conn, upsert_macro_indicators
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.snb")

CATALOG_PATH = Path(__file__).parent / "series_catalog.toml"
SNB_BASE = "https://data.snb.ch/api/cube"


def load_catalog() -> dict[str, dict[str, Any]]:
    with CATALOG_PATH.open("rb") as f:
        data = tomllib.load(f)
    # Empty dict when the [snb.*] block is fully disabled (e.g. CHF deferred
    # in v1). Lets the scraper run cleanly without aborting on KeyError.
    return data.get("snb", {})


def _parse_snb_csv(text: str) -> pd.DataFrame:
    # SNB CSVs look like:
    #   "CubeId";"<id>"
    #   "PublishingDate";"YYYY-MM-DD HH:MM"
    #   <blank>
    #   "Date";"D0"[;"D1"...];"Value"
    #   "YYYY-MM";"<code>"[;"<code>"];"<value>"
    # Skip the metadata header by finding the blank line.
    lines = text.splitlines()
    blank = next(i for i, line in enumerate(lines) if line.strip() == "")
    body = "\n".join(lines[blank + 1 :])
    return pd.read_csv(io.StringIO(body), sep=";", dtype=str)


def fetch_cube(client: httpx.Client, cube_id: str) -> pd.DataFrame:
    resp = client.get(f"{SNB_BASE}/{cube_id}/data/csv/en")
    resp.raise_for_status()
    return _parse_snb_csv(resp.text)


def filter_to_series(df: pd.DataFrame, filt: dict[str, str]) -> pd.Series:
    mask = pd.Series(True, index=df.index)
    for col, val in filt.items():
        if col not in df.columns:
            raise ValueError(f"filter column {col!r} not in cube columns {list(df.columns)}")
        mask &= df[col] == val
    sub = df[mask]
    if sub.empty:
        raise ValueError(f"filter {filt} matched no rows")
    sub = sub.dropna(subset=["Value"])
    sub = sub[sub["Value"].astype(str).str.strip() != ""]
    return pd.Series(
        pd.to_numeric(sub["Value"], errors="coerce").to_numpy(),
        index=pd.to_datetime(sub["Date"]),
    ).dropna().sort_index()


def fetch_and_transform(
    client: httpx.Client, indicator_id: str, spec: dict[str, Any]
) -> pd.Series:
    df = fetch_cube(client, spec["cube_id"])
    raw = filter_to_series(df, spec.get("filter", {}))
    transform = spec.get("transform", "none")
    if transform == "none":
        return to_month_end_index(raw)
    if transform == "monthly_mean":
        return to_monthly(raw, how="mean")
    if transform == "monthly_last_ffill":
        return to_monthly(raw, how="last_ffill")
    if transform == "yoy_pct":
        s = to_month_end_index(raw)
        return (s.pct_change(12).dropna() * 100).astype(float)
    raise ValueError(f"unknown transform {transform!r} for {indicator_id}")


def main(only: list[str] | None = None) -> int:
    catalog = load_catalog()
    if only:
        catalog = {k: v for k, v in catalog.items() if k in only}

    conn = get_conn()
    total = 0
    skipped: list[str] = []
    try:
        with httpx.Client(timeout=120.0) as client, scraper_run(conn, "snb") as run:
            for indicator_id, spec in catalog.items():
                logger.info("fetching %s (%s %s)", indicator_id, spec["cube_id"], spec.get("filter", {}))
                try:
                    series = fetch_and_transform(client, indicator_id, spec)
                except (httpx.HTTPStatusError, ValueError) as exc:
                    if spec.get("verify"):
                        logger.warning(
                            "skipping %s: %s. Cube/filter needs verification.",
                            indicator_id,
                            exc,
                        )
                        skipped.append(indicator_id)
                        continue
                    raise
                n = upsert_macro_indicators(conn, indicator_id, "snb", series)
                conn.commit()
                logger.info("  upserted %d rows", n)
                total += n
            run.set_rows(total)
    finally:
        conn.close()
    if skipped:
        logger.warning("skipped (verify=true, upstream error): %s", ", ".join(skipped))
    return total


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Fetch SNB cube series into macro_indicators.")
    parser.add_argument("--only", nargs="*", help="Limit to these indicator ids.")
    args = parser.parse_args()
    n = main(args.only)
    logger.info("done: %d total rows upserted", n)
    sys.exit(0)
