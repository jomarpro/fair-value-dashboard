"""Run a single canonical OLS spec end-to-end and persist to fx_fair_value_fits.

Phase-3 minimum viable: EURUSD log-return regressed on US/EU 2Y yields and
CPI YoY (4 regressors). One spec, one row, idempotent re-runs.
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

CANONICAL_SPEC = {
    "pair": "EURUSD",
    "regressors": ["us_2y", "eu_2y", "us_cpi_yoy", "eu_cpi_yoy"],
    "frequency": "monthly",
    "fit_window_y": 10,
    "model_kind": "ols",
    "model_version": MODEL_VERSION,
}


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


def main() -> int:
    spec = dict(CANONICAL_SPEC)
    conn = get_conn()
    try:
        logger.info("loading data for %s", spec["pair"])
        prices = load_prices(conn, spec["pair"])
        regressors = load_indicators(conn, spec["regressors"])

        y, X, data_asof = build_design(prices, regressors, spec["fit_window_y"])
        logger.info("fitting on %d obs through %s", len(y), data_asof.date())
        fit_state, diagnostics = fit_ols(y, X)

        hash_spec = {**spec, "data_asof": data_asof.date()}
        h = inputs_hash(hash_spec)
        logger.info(
            "fit complete: r2=%.4f wf_rmse=%.6f hash=%s",
            diagnostics["r_squared"],
            diagnostics["walk_forward_rmse"],
            h[:12],
        )

        upsert_fit(conn, h, spec, data_asof, fit_state, diagnostics, is_canonical=True)
        conn.commit()
        logger.info("upserted fit (canonical)")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = argparse.ArgumentParser(description="Run the canonical OLS spec.")
    parser.parse_args()
    n = main()
    sys.exit(0)
