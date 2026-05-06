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

from shared.aggregate import to_month_end_index, to_monthly
from shared.db import get_conn, upsert_macro_indicators
from shared.retry import call_with_retry
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.ecb")

CATALOG_PATH = Path(__file__).parent / "series_catalog.toml"
ECB_BASE = "https://data-api.ecb.europa.eu/service/data"


def load_catalog() -> dict[str, dict[str, Any]]:
    with CATALOG_PATH.open("rb") as f:
        data = tomllib.load(f)
    return data["ecb"]


def fetch_series(client: httpx.Client, flow: str, key: str) -> pd.Series:
    url = f"{ECB_BASE}/{flow}/{key}"

    def _get() -> httpx.Response:
        resp = client.get(url, params={"format": "csvdata"})
        resp.raise_for_status()
        return resp

    resp = call_with_retry(_get, label=f"{flow}/{key}")
    df = pd.read_csv(io.BytesIO(resp.content))
    if "TIME_PERIOD" not in df.columns or "OBS_VALUE" not in df.columns:
        raise ValueError(f"unexpected ECB CSV columns for {flow}/{key}: {list(df.columns)}")
    df = df.dropna(subset=["TIME_PERIOD", "OBS_VALUE"])
    s = pd.Series(
        pd.to_numeric(df["OBS_VALUE"], errors="coerce").to_numpy(),
        index=pd.to_datetime(df["TIME_PERIOD"]),
    ).dropna().sort_index()
    return s


def fetch_and_transform(
    client: httpx.Client, indicator_id: str, spec: dict[str, Any]
) -> pd.Series:
    raw = fetch_series(client, spec["flow"], spec["key"])
    transform = spec.get("transform", "none")
    if transform == "none":
        return to_month_end_index(raw)
    if transform == "monthly_mean":
        return to_monthly(raw, how="mean")
    if transform == "monthly_last_ffill":
        return to_monthly(raw, how="last_ffill")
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
        with httpx.Client(timeout=120.0) as client, scraper_run(conn, "ecb") as run:
            for indicator_id, spec in catalog.items():
                logger.info("fetching %s (%s/%s)", indicator_id, spec["flow"], spec["key"])
                try:
                    series = fetch_and_transform(client, indicator_id, spec)
                    n = upsert_macro_indicators(conn, indicator_id, "ecb", series)
                    conn.commit()
                    logger.info("  upserted %d rows", n)
                    total += n
                except Exception as exc:
                    conn.rollback()
                    # Series IDs flagged verify=true are suspected-but-unverified;
                    # an upstream HTTP error means the ID needs to be re-looked-up.
                    # Skip with a warning rather than failing the run.
                    if spec.get("verify") and isinstance(exc, httpx.HTTPStatusError):
                        logger.warning(
                            "skipping %s: ECB returned %d. Series ID needs verification.",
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
    parser = argparse.ArgumentParser(description="Fetch ECB SDMX series into macro_indicators.")
    parser.add_argument("--only", nargs="*", help="Limit to these indicator ids.")
    args = parser.parse_args()
    n = main(args.only)
    logger.info("done: %d total rows upserted", n)
    sys.exit(0)
