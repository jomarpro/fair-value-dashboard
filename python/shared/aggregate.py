from __future__ import annotations

import pandas as pd


def to_monthly(s: pd.Series, how: str) -> pd.Series:
    s = s.dropna()
    if not isinstance(s.index, pd.DatetimeIndex):
        s.index = pd.to_datetime(s.index)
    if how == "mean":
        return s.resample("ME").mean().dropna()
    if how == "last":
        return s.resample("ME").last().dropna()
    raise ValueError(f"unknown aggregation: {how!r}")


def to_month_end_index(s: pd.Series) -> pd.Series:
    s = s.dropna()
    if not isinstance(s.index, pd.DatetimeIndex):
        s.index = pd.to_datetime(s.index)
    s = s.copy()
    s.index = s.index.to_period("M").to_timestamp("M")
    return s
