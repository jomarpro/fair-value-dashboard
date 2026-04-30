from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, time, timezone
from typing import Any

import httpx

from shared.db import get_conn, upsert_live_fx_quotes
from shared.scraper_runs import scraper_run

logger = logging.getLogger("scraper.live_fx")

FRANKFURTER_BASE = "https://api.frankfurter.dev/v1"
# ECB reference rates publish ~16:00 CET. Stamping every same-day rescrape
# at the same UTC instant makes the upsert idempotent (one row per pair per
# publication day) instead of accumulating duplicate intraday rows.
PUBLISH_TIME_UTC = time(15, 0, tzinfo=timezone.utc)


def fetch_active_pairs(conn) -> list[tuple[str, str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pair, base, quote FROM fx_pairs WHERE is_active ORDER BY pair"
        )
        return [(p, b, q) for p, b, q in cur.fetchall()]


def fetch_eur_rates(client: httpx.Client, currencies: set[str]) -> dict[str, Any]:
    # Frankfurter accepts an optional `to` filter; without it we get all 30+
    # rates. Request a comma-separated subset to keep the payload tight.
    # EUR is implicit when from=EUR (base currency, rate=1.0), so drop it
    # from the `to` filter.
    targets = sorted(currencies - {"EUR"})
    resp = client.get(
        f"{FRANKFURTER_BASE}/latest",
        params={"from": "EUR", "to": ",".join(targets)},
    )
    resp.raise_for_status()
    payload = resp.json()
    # Inject EUR=1.0 so the cross-rate math below has a uniform map.
    payload["rates"]["EUR"] = 1.0
    return payload


def derive_quotes(
    pairs: list[tuple[str, str, str]],
    rates_eur: dict[str, float],
    quoted_at: datetime,
) -> list[tuple[str, datetime, float]]:
    # Frankfurter's `rates.X` is "X per 1 EUR". For pair BASE/QUOTE we want
    # "QUOTE per 1 BASE" = rates[QUOTE] / rates[BASE].
    out: list[tuple[str, datetime, float]] = []
    for pair, base, quote in pairs:
        if base not in rates_eur or quote not in rates_eur:
            logger.warning("skipping %s: missing rate for %s or %s", pair, base, quote)
            continue
        rate = rates_eur[quote] / rates_eur[base]
        out.append((pair, quoted_at, rate))
    return out


def main() -> int:
    conn = get_conn()
    try:
        pairs = fetch_active_pairs(conn)
        if not pairs:
            logger.warning("no active fx_pairs; nothing to scrape")
            return 0
        currencies = {c for _, b, q in pairs for c in (b, q)}
        logger.info(
            "fetching rates for %d currencies covering %d pairs",
            len(currencies),
            len(pairs),
        )
        with httpx.Client(timeout=30.0) as client, scraper_run(conn, "live_fx") as run:
            payload = fetch_eur_rates(client, currencies)
            ref_date = datetime.fromisoformat(payload["date"]).date()
            quoted_at = datetime.combine(ref_date, PUBLISH_TIME_UTC)
            quotes = derive_quotes(pairs, payload["rates"], quoted_at)
            n = upsert_live_fx_quotes(conn, quotes, source="frankfurter")
            conn.commit()
            run.set_rows(n)
            logger.info(
                "upserted %d live fx quotes (ref date %s)", n, ref_date.isoformat()
            )
            return n
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Fetch live FX reference rates from Frankfurter into live_fx_quotes."
    )
    parser.parse_args()
    n = main()
    sys.exit(0 if n > 0 else 1)
