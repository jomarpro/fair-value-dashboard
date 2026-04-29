from __future__ import annotations

import pandas as pd


def to_monthly(s: pd.Series, how: str) -> pd.Series:
    s = s.dropna().sort_index()
    if not isinstance(s.index, pd.DatetimeIndex):
        s.index = pd.to_datetime(s.index)
    if how == "mean":
        return s.resample("ME").mean().dropna()
    if how == "last":
        return s.resample("ME").last().dropna()
    if how == "last_ffill":
        # For step-function series (policy rates published only on decision
        # dates): forward-fill to daily, then take the month-end value.
        # Extend the daily horizon to today so the rate is carried forward
        # past the last decision date — otherwise resample("D") truncates
        # at the final observation and recent months disappear.
        end = max(s.index[-1], pd.Timestamp.today().normalize())
        daily_index = pd.date_range(s.index[0], end, freq="D")
        daily = s.reindex(daily_index).ffill()
        return daily.resample("ME").last().dropna()
    raise ValueError(f"unknown aggregation: {how!r}")


def to_month_end_index(s: pd.Series) -> pd.Series:
    s = s.dropna()
    if not isinstance(s.index, pd.DatetimeIndex):
        s.index = pd.to_datetime(s.index)
    s = s.copy()
    s.index = s.index.to_period("M").to_timestamp("M")
    return s
