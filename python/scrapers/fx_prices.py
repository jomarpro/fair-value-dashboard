"""Historical FX month-end closes from ECB reference rates.

Pulls EXR.D.{CCY}.EUR.SP00.A daily series for every non-EUR currency in the
active fx_pairs table, derives each pair's rate via cross-rate math
(rate[BASE/QUOTE] = eur_rates[QUOTE] / eur_rates[BASE]), aggregates to
month-end close, and upserts into `prices`.
"""
from __future__ import annotations

import argparse
import logging
import sys

import httpx
import pandas as pd

from scrapers.ecb import fetch_series as fetch_ecb_series
from shared.aggregate import to_monthly
from shared.db import get_conn, upsert_prices
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.fx_prices")

EUR_FLOW = "EXR"
EUR_KEY_FMT = "D.{ccy}.EUR.SP00.A"


def fetch_active_pairs(conn) -> list[tuple[str, str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pair, base, quote FROM fx_pairs WHERE is_active ORDER BY pair"
        )
        return [(p, b, q) for p, b, q in cur.fetchall()]


def fetch_eur_rates(
    client: httpx.Client, currencies: set[str]
) -> tuple[dict[str, pd.Series], dict[str, str]]:
    rates: dict[str, pd.Series] = {}
    failed: dict[str, str] = {}
    for ccy in sorted(currencies - {"EUR"}):
        key = EUR_KEY_FMT.format(ccy=ccy)
        logger.info("fetching %s/%s", EUR_FLOW, key)
        try:
            rates[ccy] = fetch_ecb_series(client, EUR_FLOW, key)
        except Exception as exc:
            logger.error("  %s failed after retries: %s", ccy, exc)
            failed[ccy] = str(exc)
    return rates, failed


def derive_pair_series(
    base: str, quote: str, eur_rates: dict[str, pd.Series]
) -> pd.Series:
    # eur_rates[X] is "X per 1 EUR". For BASE/QUOTE we want "QUOTE per 1 BASE"
    # = rates[QUOTE] / rates[BASE]. EUR is implicit (rate=1.0) and only one
    # leg ever needs synthesis since we always have at least one of EUR rates.
    if base == "EUR":
        return eur_rates[quote]
    if quote == "EUR":
        return 1.0 / eur_rates[base]
    # Both legs non-EUR: align on the intersection of trading days.
    b = eur_rates[base]
    q = eur_rates[quote]
    common = b.index.intersection(q.index)
    return (q.loc[common] / b.loc[common]).dropna()


def main(only: list[str] | None = None) -> int:
    conn = get_conn()
    total = 0
    try:
        pairs = fetch_active_pairs(conn)
        if only:
            pairs = [p for p in pairs if p[0] in only]
        if not pairs:
            logger.warning("no active fx_pairs to scrape")
            return 0
        currencies = {c for _, b, q in pairs for c in (b, q)}
        skipped_pairs: list[str] = []
        with httpx.Client(timeout=120.0) as client, scraper_run(conn, "fx_prices") as run:
            eur_rates, failed_ccys = fetch_eur_rates(client, currencies)
            for pair, base, quote in pairs:
                if base in failed_ccys or quote in failed_ccys:
                    logger.warning(
                        "  %s: skipped (missing rate for %s)",
                        pair,
                        base if base in failed_ccys else quote,
                    )
                    skipped_pairs.append(pair)
                    continue
                daily = derive_pair_series(base, quote, eur_rates)
                monthly = to_monthly(daily, how="last")
                n = upsert_prices(conn, pair, "ecb", monthly)
                conn.commit()
                logger.info("  %s: upserted %d rows", pair, n)
                total += n
            run.set_rows(total)
            if failed_ccys:
                names = ", ".join(f"{c} ({e})" for c, e in failed_ccys.items())
                raise RuntimeError(
                    f"{len(failed_ccys)} currency rate(s) failed after retries: {names}; "
                    f"skipped pairs: {', '.join(skipped_pairs) or 'none'}"
                )
    finally:
        conn.close()
    return total


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Fetch ECB reference rates and upsert month-end FX prices."
    )
    parser.add_argument("--only", nargs="*", help="Limit to these pairs (e.g. EURUSD).")
    args = parser.parse_args()
    n = main(args.only)
    logger.info("done: %d total rows upserted", n)
    sys.exit(0)
