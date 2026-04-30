"""OLS fitter for FX fair-value modeling.

Returns a (fit_state, diagnostics) pair shaped for direct JSONB persistence.
The fitter is pure — it takes dataframes/series in and returns dicts out.
Caller (run_canonical.py) handles I/O and hashing.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.model_selection import TimeSeriesSplit

MODEL_VERSION = "ols-v1"


def fit_ols(
    y: pd.Series,
    X: pd.DataFrame,
    cv_splits: int = 5,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fit OLS with statsmodels and compute walk-forward RMSE via sklearn.

    Inputs are aligned and de-NaN'd by the caller. Constant column is added
    here so the spec doesn't have to think about it.
    """
    if len(y) != len(X):
        raise ValueError(f"length mismatch: y={len(y)} X={len(X)}")
    if len(y) < cv_splits + 2:
        raise ValueError(f"need at least {cv_splits + 2} obs, got {len(y)}")

    X_with_const = sm.add_constant(X, has_constant="add")
    model = sm.OLS(y.to_numpy(), X_with_const.to_numpy())
    result = model.fit()

    coef_names = ["const", *X.columns.tolist()]
    coefficients = dict(zip(coef_names, result.params.tolist(), strict=True))
    cov_matrix = result.cov_params().tolist()  # 2D list of floats
    residual_std = float(np.sqrt(result.scale))

    fit_state: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "coef_names": coef_names,
        "coefficients": coefficients,
        "cov_matrix": cov_matrix,
        "residual_std": residual_std,
        "n_obs": int(result.nobs),
        "df_resid": int(result.df_resid),
    }

    diagnostics: dict[str, Any] = {
        "r_squared": float(result.rsquared),
        "r_squared_adj": float(result.rsquared_adj),
        "f_pvalue": float(result.f_pvalue) if not np.isnan(result.f_pvalue) else None,
        "aic": float(result.aic),
        "bic": float(result.bic),
        "walk_forward_rmse": _walk_forward_rmse(y, X_with_const, cv_splits),
    }

    return fit_state, diagnostics


def _walk_forward_rmse(
    y: pd.Series, X_with_const: pd.DataFrame, n_splits: int
) -> float:
    # TimeSeriesSplit avoids leakage: each fold trains on the past and tests
    # on the immediate future. Reported RMSE is the mean across folds.
    tss = TimeSeriesSplit(n_splits=n_splits)
    y_arr = y.to_numpy()
    X_arr = X_with_const.to_numpy()
    rmses: list[float] = []
    for train_idx, test_idx in tss.split(X_arr):
        fold = sm.OLS(y_arr[train_idx], X_arr[train_idx]).fit()
        pred = fold.predict(X_arr[test_idx])
        rmses.append(float(np.sqrt(np.mean((y_arr[test_idx] - pred) ** 2))))
    return float(np.mean(rmses))
