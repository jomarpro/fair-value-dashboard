"""Run the bundled canonical OLS specs and persist to fx_fair_value_fits.

One spec per active pair using the same 2Y-yield + CPI-YoY template
({base, quote} × {2y, cpi_yoy}). Each spec is fit, hashed, and upserted
independently — a failure on one pair (missing data, etc) does not block
the others. Re-runs are idempotent via the inputs_hash primary key.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from ml.fit_ols import MODEL_VERSION, fit_ols
from shared.db import get_conn
from shared.hashing import inputs_hash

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
                "model_version": MODEL_VERSION,
            }
        )
    return specs


def load_active_pairs(conn: psycopg.Connection) -> list[tuple[str, str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pair, base, quote FROM fx_pairs WHERE is_active = true ORDER BY pair"
        )
        return [(r[0], r[1], r[2]) for r in cur.fetchall()]


def load_prices(conn: psycopg.Connection, pair: str) -> pd.Series:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT trade_date, close_px FROM prices WHERE pair = %s ORDER BY trade_date",
            (pair,),
        )
        rows = cur.fetchall()
    if not rows:
        raise ValueError(f"no prices for {pair}")
    idx = pd.DatetimeIndex([r[0] for r in rows])
    vals = [float(r[1]) for r in rows]
    return pd.Series(vals, index=idx, name=pair)


def load_indicators(
    conn: psycopg.Connection, indicator_ids: list[str]
) -> pd.DataFrame:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT indicator_id, observation_date, value "
            "FROM macro_indicators WHERE indicator_id = ANY(%s) "
            "ORDER BY observation_date",
            (indicator_ids,),
        )
        rows = cur.fetchall()
    if not rows:
        raise ValueError(f"no observations for {indicator_ids}")
    df = pd.DataFrame(rows, columns=["indicator_id", "date", "value"])
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = df["value"].astype(float)
    wide = df.pivot(index="date", columns="indicator_id", values="value")
    return wide.reindex(columns=indicator_ids)


def build_design(
    prices: pd.Series, regressors: pd.DataFrame, fit_window_y: int
) -> tuple[pd.Series, pd.DataFrame, pd.Timestamp]:
    # log-return of the price (dependent variable)
    y = np.log(prices).diff().rename("log_return")
    aligned = pd.concat([y, regressors], axis=1, sort=True).dropna()
    if aligned.empty:
        raise ValueError("no rows after aligning prices and regressors")
    cutoff = aligned.index.max() - pd.DateOffset(years=fit_window_y)
    aligned = aligned.loc[aligned.index >= cutoff]
    data_asof = aligned.index.max()
    return aligned["log_return"], aligned[regressors.columns], data_asof


def upsert_fit(
    conn: psycopg.Connection,
    inputs_hash_value: str,
    spec: dict[str, Any],
    data_asof: pd.Timestamp,
    fit_state: dict[str, Any],
    diagnostics: dict[str, Any],
    is_canonical: bool,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO fx_fair_value_fits ("
            "  inputs_hash, pair, regressors, frequency, fit_window_y, "
            "  model_kind, model_version, data_asof, fit_state, diagnostics, "
            "  is_canonical"
            ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (inputs_hash) DO UPDATE SET "
            "  fit_state = EXCLUDED.fit_state, "
            "  diagnostics = EXCLUDED.diagnostics, "
            "  is_canonical = EXCLUDED.is_canonical, "
            "  last_used_at = now()",
            (
                inputs_hash_value,
                spec["pair"],
                sorted(set(spec["regressors"])),
                spec["frequency"],
                spec["fit_window_y"],
                spec["model_kind"],
                spec["model_version"],
                data_asof.date(),
                json.dumps(fit_state),
                json.dumps(diagnostics),
                is_canonical,
            ),
        )


def _fit_one(conn: psycopg.Connection, spec: dict[str, Any]) -> bool:
    pair = spec["pair"]
    try:
        prices = load_prices(conn, pair)
        regressors = load_indicators(conn, spec["regressors"])
        y, X, data_asof = build_design(prices, regressors, spec["fit_window_y"])
    except ValueError as e:
        logger.warning("%s: skipped (%s)", pair, e)
        return False

    fit_state, diagnostics = fit_ols(y, X)
    hash_spec = {**spec, "data_asof": data_asof.date()}
    h = inputs_hash(hash_spec)
    logger.info(
        "%s: n=%d asof=%s r2=%.4f wf_rmse=%.6f hash=%s",
        pair,
        len(y),
        data_asof.date(),
        diagnostics["r_squared"],
        diagnostics["walk_forward_rmse"],
        h[:12],
    )
    upsert_fit(conn, h, spec, data_asof, fit_state, diagnostics, is_canonical=True)
    conn.commit()
    return True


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
            if _fit_one(conn, spec):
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
