"""Shared fit-and-persist pipeline for fx_fair_value_fits.

One entry point — `fit_and_persist(conn, spec)` — wires data loading, model
dispatch, hashing, and upsert into a single call. Both the canonical-batch
CLI (`run_canonical.py`) and the on-demand HTTP service (`api.main`) call
through here so the same spec always lands the same row.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import numpy as np
import pandas as pd
import psycopg

from ml.fit_ols import MODEL_VERSION as OLS_MODEL_VERSION
from ml.fit_ols import fit_ols
from shared.hashing import inputs_hash

logger = logging.getLogger("ml.runner")


# Each entry: (latest known model_version, fitter callable).
# Callable takes (y, X) and returns (fit_state, diagnostics).
_FITTERS: dict[str, tuple[str, Any]] = {
    "ols": (OLS_MODEL_VERSION, fit_ols),
}


def supported_model_kinds() -> list[str]:
    return sorted(_FITTERS.keys())


def latest_model_version(model_kind: str) -> str:
    try:
        return _FITTERS[model_kind][0]
    except KeyError as e:
        raise ValueError(f"unsupported model_kind {model_kind}") from e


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


# Synthetic regressor IDs that don't live in macro_indicators directly — they
# are computed as (leg_a - leg_b) at load time.
#
# Two families:
#   - Term-structure spreads (e.g. us_10y_2y = us_10y - us_2y); reads as
#     "10Y minus 2Y" and matches the sidebar label.
#   - Cross-currency differentials (e.g. eu_us_2y = eu_2y - us_2y); reads as
#     "EUR minus USD 2Y". Used by FX models to encode UIP / Taylor-rule
#     intuitions (the differential drives FX, not each leg alone).
_CCYS: tuple[str, ...] = ("us", "eu", "ca", "se")
_DIFFERENTIABLE_VARS: tuple[str, ...] = (
    "policy_rate",
    "2y",
    "5y",
    "10y",
    "cpi_yoy",
    "unemployment",
)

_SPREAD_LEGS: dict[str, tuple[str, str]] = {
    f"{ccy}_{long}_{short}": (f"{ccy}_{long}", f"{ccy}_{short}")
    for ccy in _CCYS
    for long, short in (("5y", "2y"), ("10y", "2y"))
}

for _base in _CCYS:
    for _quote in _CCYS:
        if _base == _quote:
            continue
        for _var in _DIFFERENTIABLE_VARS:
            _SPREAD_LEGS[f"{_base}_{_quote}_{_var}"] = (
                f"{_base}_{_var}",
                f"{_quote}_{_var}",
            )


def _load_indicators_from_db(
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
    missing = [i for i in indicator_ids if i not in wide.columns]
    if missing:
        raise ValueError(f"no observations for {missing}")
    return wide


def load_indicators(
    conn: psycopg.Connection, indicator_ids: list[str]
) -> pd.DataFrame:
    """Load a wide frame of regressor values, computing spread regressors on
    the way out. Spreads are identified by membership in _SPREAD_LEGS; we
    pull both legs from the DB and subtract — derived series live nowhere
    on disk, so there's nothing to keep in sync.
    """
    direct = [i for i in indicator_ids if i not in _SPREAD_LEGS]
    spreads = [i for i in indicator_ids if i in _SPREAD_LEGS]

    needed: set[str] = set(direct)
    for s in spreads:
        long_id, short_id = _SPREAD_LEGS[s]
        needed.add(long_id)
        needed.add(short_id)

    wide = _load_indicators_from_db(conn, sorted(needed))
    for s in spreads:
        long_id, short_id = _SPREAD_LEGS[s]
        wide[s] = wide[long_id] - wide[short_id]

    return wide.reindex(columns=indicator_ids)


def build_design(
    prices: pd.Series, regressors: pd.DataFrame, fit_window_y: int
) -> tuple[pd.Series, pd.DataFrame, pd.Timestamp]:
    y = np.log(prices).diff().rename("log_return")
    aligned = pd.concat([y, regressors], axis=1, sort=True).dropna()
    if aligned.empty:
        raise ValueError("no rows after aligning prices and regressors")
    cutoff = aligned.index.max() - pd.DateOffset(years=fit_window_y)
    aligned = aligned.loc[aligned.index >= cutoff]
    data_asof = aligned.index.max()
    return aligned["log_return"], aligned[regressors.columns], data_asof


def _upsert_fit(
    conn: psycopg.Connection,
    inputs_hash_value: str,
    spec: dict[str, Any],
    data_asof: pd.Timestamp,
    fit_state: dict[str, Any],
    diagnostics: dict[str, Any],
    is_canonical: bool,
) -> bool:
    # Returns the effective is_canonical on the row. The OR preserves a prior
    # canonical flag so an ad-hoc API fit can't demote a row the nightly batch
    # had already promoted.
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
            "  is_canonical = fx_fair_value_fits.is_canonical OR EXCLUDED.is_canonical, "
            "  last_used_at = now() "
            "RETURNING is_canonical",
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
        row = cur.fetchone()
    return bool(row[0]) if row else is_canonical


def normalize_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Coerce a spec to its canonical form before hashing or persisting."""
    model_kind = spec["model_kind"]
    return {
        "pair": spec["pair"],
        "regressors": sorted(set(spec["regressors"])),
        "frequency": spec["frequency"],
        "fit_window_y": int(spec["fit_window_y"]),
        "model_kind": model_kind,
        "model_version": spec.get("model_version") or latest_model_version(model_kind),
    }


def fit_and_persist(
    conn: psycopg.Connection,
    spec: dict[str, Any],
    *,
    is_canonical: bool = False,
) -> dict[str, Any]:
    """Load data, fit, hash, upsert. Returns the persisted row as a dict.

    Raises ValueError on insufficient data (missing prices/indicators, no
    rows after alignment, too few obs for CV). Caller decides whether that's
    a skip (batch) or a 422 (API).
    """
    spec = normalize_spec(spec)
    if spec["model_kind"] not in _FITTERS:
        raise ValueError(f"unsupported model_kind {spec['model_kind']}")

    prices = load_prices(conn, spec["pair"])
    regressors = load_indicators(conn, spec["regressors"])
    y, X, data_asof = build_design(prices, regressors, spec["fit_window_y"])  # noqa: N806

    _, fitter = _FITTERS[spec["model_kind"]]
    fit_state, diagnostics = fitter(y, X)

    hash_spec = {**spec, "data_asof": data_asof.date()}
    h = inputs_hash(hash_spec)
    logger.info(
        "%s: n=%d asof=%s r2=%.4f wf_rmse=%.6f hash=%s",
        spec["pair"],
        len(y),
        data_asof.date(),
        diagnostics["r_squared"],
        diagnostics["walk_forward_rmse"],
        h[:12],
    )

    effective_canonical = _upsert_fit(
        conn, h, spec, data_asof, fit_state, diagnostics, is_canonical
    )
    conn.commit()

    # Generate the LLM commentary after the fit has landed. Local import to
    # avoid pulling the anthropic SDK at import time for callers that only
    # need the fit path. Failures are logged but don't fail the fit — the
    # dashboard's regenerate button (6d) can retry.
    try:
        from ml.explain import generate_and_persist_if_missing

        generate_and_persist_if_missing(conn, h)
    except Exception as e:  # noqa: BLE001 — explanation is best-effort
        logger.warning("explanation failed for %s: %s", h[:12], e)

    return {
        "inputs_hash": h,
        **spec,
        "data_asof": data_asof.date().isoformat(),
        "fit_state": fit_state,
        "diagnostics": diagnostics,
        "is_canonical": effective_canonical,
    }
