"""Run the bundled canonical OLS specs and persist to fx_fair_value_fits.

One spec per active pair using the same 2Y-yield + CPI-YoY template
({base, quote} × {2y, cpi_yoy}). Each spec is fit, hashed, and upserted
independently — a failure on one pair (missing data, etc) does not block
the others. Re-runs are idempotent via the inputs_hash primary key.
"""
from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

import psycopg

from ml.runner import fit_and_persist, latest_model_version
from shared.db import get_conn

logger = logging.getLogger("ml.run_canonical")

# Per-currency regressor mapping for the canonical 2Y + CPI-YoY template.
_CURRENCY_REGRESSORS: dict[str, list[str]] = {
    "USD": ["us_2y", "us_cpi_yoy"],
    "EUR": ["eu_2y", "eu_cpi_yoy"],
    "CAD": ["ca_2y", "ca_cpi_yoy"],
    "SEK": ["se_2y", "se_cpi_yoy"],
}


def _build_canonical_specs(pairs: list[tuple[str, str, str]]) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for pair, base, quote in pairs:
        if base not in _CURRENCY_REGRESSORS or quote not in _CURRENCY_REGRESSORS:
            logger.warning("skipping %s: no regressor template for %s/%s", pair, base, quote)
            continue
        regressors = sorted(
            set(_CURRENCY_REGRESSORS[base] + _CURRENCY_REGRESSORS[quote])
        )
        specs.append(
            {
                "pair": pair,
                "regressors": regressors,
                "frequency": "monthly",
                "fit_window_y": 10,
                "model_kind": "ols",
                "model_version": latest_model_version("ols"),
            }
        )
    return specs


def load_active_pairs(conn: psycopg.Connection) -> list[tuple[str, str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pair, base, quote FROM fx_pairs WHERE is_active = true ORDER BY pair"
        )
        return [(r[0], r[1], r[2]) for r in cur.fetchall()]


def main(only: list[str] | None = None) -> tuple[int, int]:
    conn = get_conn()
    try:
        pairs = load_active_pairs(conn)
        if only:
            allow = {p.upper() for p in only}
            pairs = [t for t in pairs if t[0] in allow]
            if not pairs:
                logger.warning("no active pairs match --only=%s", ",".join(only))
        specs = _build_canonical_specs(pairs)
        logger.info("running %d canonical spec(s)", len(specs))
        ok = 0
        for spec in specs:
            try:
                fit_and_persist(conn, spec, is_canonical=True)
            except ValueError as e:
                logger.warning("%s: skipped (%s)", spec["pair"], e)
                continue
            ok += 1
        return ok, len(specs)
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Run the canonical OLS specs.")
    parser.add_argument("--only", help="comma-separated list of pairs to fit")
    args = parser.parse_args()
    only = [p.strip() for p in args.only.split(",")] if args.only else None
    ok, total = main(only=only)
    logger.info("done: %d/%d specs upserted", ok, total)
    sys.exit(0 if ok == total else 1)
