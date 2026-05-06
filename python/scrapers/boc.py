from __future__ import annotations

import argparse
import logging
import sys
import tomllib
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

from shared.aggregate import to_month_end_index, to_monthly
from shared.db import get_conn, upsert_macro_indicators
from shared.retry import call_with_retry
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.boc")

CATALOG_PATH = Path(__file__).parent / "series_catalog.toml"
BOC_BASE = "https://www.bankofcanada.ca/valet/observations"


def load_catalog() -> dict[str, dict[str, Any]]:
    with CATALOG_PATH.open("rb") as f:
        data = tomllib.load(f)
    return data["boc"]


def fetch_series(client: httpx.Client, series_id: str) -> pd.Series:
    # Valet observations payload: {"observations": [{"d": "YYYY-MM-DD",
    # "<series_id>": {"v": "12.34"}}, ...]}. Values are strings; some are
    # empty when the observation is missing for that date.
    def _get() -> httpx.Response:
        resp = client.get(f"{BOC_BASE}/{series_id}/json")
        resp.raise_for_status()
        return resp

    resp = call_with_retry(_get, label=series_id)
    obs = resp.json().get("observations", [])
    rows: list[tuple[pd.Timestamp, float]] = []
    for o in obs:
        cell = o.get(series_id, {})
        v = cell.get("v")
        if v is None or v == "":
            continue
        rows.append((pd.Timestamp(o["d"]), float(v)))
    if not rows:
        raise ValueError(f"BoC Valet returned no observations for {series_id}")
    idx, vals = zip(*rows)
    return pd.Series(vals, index=pd.DatetimeIndex(idx)).sort_index()


def fetch_and_transform(
    client: httpx.Client, indicator_id: str, spec: dict[str, Any]
) -> pd.Series:
    raw = fetch_series(client, spec["series_id"])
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
    failed: list[tuple[str, str]] = []
    try:
        with httpx.Client(timeout=120.0) as client, scraper_run(conn, "boc") as run:
            for indicator_id, spec in catalog.items():
                logger.info("fetching %s (%s)", indicator_id, spec["series_id"])
                try:
                    series = fetch_and_transform(client, indicator_id, spec)
                    n = upsert_macro_indicators(conn, indicator_id, "boc", series)
                    conn.commit()
                    logger.info("  upserted %d rows", n)
                    total += n
                except Exception as exc:
                    conn.rollback()
                    if spec.get("verify") and isinstance(exc, httpx.HTTPStatusError):
                        logger.warning(
                            "skipping %s: BoC returned %d. Series ID needs verification.",
                            indicator_id,
                            exc.response.status_code,
                        )
                        skipped.append(indicator_id)
                        continue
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
    if skipped:
        logger.warning("skipped (verify=true, upstream error): %s", ", ".join(skipped))
    return total


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Fetch BoC Valet series into macro_indicators.")
    parser.add_argument("--only", nargs="*", help="Limit to these indicator ids.")
    args = parser.parse_args()
    n = main(args.only)
    logger.info("done: %d total rows upserted", n)
    sys.exit(0)
