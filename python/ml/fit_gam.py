"""GAM fitter using pygam.

Fits a Generalized Additive Model with one cubic smoothing spline per
regressor, then samples each per-feature partial effect onto a 1-D grid.
The fit_state is therefore a compact, JSON-safe representation that the
dashboard can evaluate in TypeScript without re-running pygam.

Predict from fit_state:
    yhat(x) = intercept_effective
              + sum_i (g_i(x_i) - g_i(x_base_i))
where g_i is the 1-D grid stored for feature i, evaluated by linear
interpolation, and x_base is the training-data mean used as the anchor.

Per-grid standard errors are stored too, so band width widens at the
edges of the training data the same way pygam's confidence intervals do.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from pygam import LinearGAM, s
from pygam.terms import TermList
from sklearn.model_selection import TimeSeriesSplit

MODEL_VERSION = "gam-v1"

# Grid points per feature. 64 captures the spline shape with negligible
# TS-side interpolation error while keeping fit_state under a few KB.
_GRID_POINTS = 64
_Z_95 = 1.96


def _build_terms(n_features: int) -> TermList:
    terms = s(0)
    for i in range(1, n_features):
        terms = terms + s(i)
    return terms


def fit_gam(
    y: pd.Series,
    X: pd.DataFrame,
    cv_splits: int = 5,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fit a LinearGAM with smooth splines per regressor.

    Mirrors fit_ols's signature so the runner can dispatch by model_kind
    without special-casing.
    """
    if len(y) != len(X):
        raise ValueError(f"length mismatch: y={len(y)} X={len(X)}")
    if len(y) < cv_splits + 2:
        raise ValueError(f"need at least {cv_splits + 2} obs, got {len(y)}")

    feature_names = X.columns.tolist()
    n_features = len(feature_names)
    if n_features == 0:
        raise ValueError("GAM requires at least one regressor")

    X_arr = X.to_numpy(dtype=float)
    y_arr = y.to_numpy(dtype=float)

    terms = _build_terms(n_features)
    gam = LinearGAM(terms).fit(X_arr, y_arr)

    # Anchor predictions at the training mean. Storing the prediction at
    # x_base lets the TS side reconstruct yhat(x) = intercept_effective +
    # sum (g_i(x_i) - g_i(x_base_i)) without needing pygam's intercept.
    x_base = X_arr.mean(axis=0)
    intercept_effective = float(gam.predict(x_base.reshape(1, -1))[0])

    feature_grids: list[dict[str, Any]] = []
    for i, name in enumerate(feature_names):
        col = X_arr[:, i]
        x_min = float(col.min())
        x_max = float(col.max())
        if x_max <= x_min:
            # Degenerate column (single unique value). Skip varying — the
            # grid collapses to a single point; partial effect is zero.
            x_max = x_min + 1.0
        x_grid = np.linspace(x_min, x_max, _GRID_POINTS)
        X_eval = np.tile(x_base, (_GRID_POINTS, 1))
        X_eval[:, i] = x_grid
        y_grid = gam.predict(X_eval) - intercept_effective
        ci = gam.confidence_intervals(X_eval, width=0.95)
        # Half-width of the 95% CI corresponds to 1.96 * stderr under
        # pygam's Gaussian approximation; invert it back to stderr so the
        # TS side can recompose intervals at arbitrary confidence levels.
        stderr_grid = (ci[:, 1] - ci[:, 0]) / (2.0 * _Z_95)
        feature_grids.append(
            {
                "name": name,
                "x_min": x_min,
                "x_max": x_max,
                "y_grid": y_grid.tolist(),
                "stderr_grid": stderr_grid.tolist(),
            }
        )

    # Residual std on training data. ddof uses pygam's edof when available
    # so the variance estimate reflects the effective parameter count.
    residuals = y_arr - gam.predict(X_arr)
    edof = _safe_stat(gam, "edof")
    ddof_value = edof if edof is not None else float(n_features + 1)
    denom = max(len(y_arr) - ddof_value, 1.0)
    residual_std = float(np.sqrt(np.sum(residuals**2) / denom))

    fit_state: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "feature_names": feature_names,
        "x_base": x_base.tolist(),
        "intercept_effective": intercept_effective,
        "feature_grids": feature_grids,
        "residual_std": residual_std,
        "n_obs": int(len(y_arr)),
    }

    y_pred = gam.predict(X_arr)
    ss_res = float(np.sum((y_arr - y_pred) ** 2))
    ss_tot = float(np.sum((y_arr - y_arr.mean()) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    diagnostics: dict[str, Any] = {
        "r_squared": float(r_squared),
        "r_squared_adj": None,  # not meaningful for additive splines
        "edof": edof,
        "aic": _safe_stat(gam, "AIC"),
        "gcv": _safe_stat(gam, "GCV"),
        "walk_forward_rmse": _walk_forward_rmse(y_arr, X_arr, n_features, cv_splits),
    }

    return fit_state, diagnostics


def _safe_stat(gam: LinearGAM, key: str) -> float | None:
    try:
        value = gam.statistics_[key]
    except (KeyError, AttributeError):
        return None
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _walk_forward_rmse(
    y_arr: np.ndarray, X_arr: np.ndarray, n_features: int, n_splits: int
) -> float:
    tss = TimeSeriesSplit(n_splits=n_splits)
    rmses: list[float] = []
    for train_idx, test_idx in tss.split(X_arr):
        terms = _build_terms(n_features)
        fold_gam = LinearGAM(terms).fit(X_arr[train_idx], y_arr[train_idx])
        pred = fold_gam.predict(X_arr[test_idx])
        rmses.append(float(np.sqrt(np.mean((y_arr[test_idx] - pred) ** 2))))
    return float(np.mean(rmses))
