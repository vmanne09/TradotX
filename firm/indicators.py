"""Intraday indicator math. All functions take a single symbol's bars for ONE session.

Expected columns: open, high, low, close, volume. Index: tz-aware bar START times (US/Eastern).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def vwap(df: pd.DataFrame) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    cum_vol = df["volume"].cumsum().replace(0, np.nan)
    return (typical * df["volume"]).cumsum() / cum_vol


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift()
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    # Wilder smoothing
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=1).mean()


def ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def bar_rvol(df: pd.DataFrame) -> pd.Series:
    """Volume of each bar relative to the average bar volume earlier in the same session."""
    prior_mean = df["volume"].expanding().mean().shift()
    return df["volume"] / prior_mean.replace(0, np.nan)


def opening_range(df: pd.DataFrame, session_open: pd.Timestamp, minutes: int):
    """High/low of the first `minutes` of the session, or None if not complete yet."""
    end = session_open + pd.Timedelta(minutes=minutes)
    window = df[(df.index >= session_open) & (df.index < end)]
    if window.empty:
        return None
    return float(window["high"].max()), float(window["low"].min())


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Add vwap, atr, ema9, rvol columns (numpy implementation; all values are causal)."""
    if "vwap" in df.columns:
        return df
    h, l, c, v = (df[k].to_numpy(dtype=float) for k in ("high", "low", "close", "volume"))
    n = len(c)
    cum_v = np.cumsum(v)
    with np.errstate(divide="ignore", invalid="ignore"):
        vw = np.cumsum((h + l + c) / 3.0 * v) / np.where(cum_v == 0, np.nan, cum_v)
        prior_mean = np.concatenate([[np.nan], cum_v[:-1] / np.arange(1, n)]) if n else np.array([])
        rv = v / np.where(prior_mean == 0, np.nan, prior_mean)
    prev_c = np.concatenate([[np.nan], c[:-1]])
    tr = np.nanmax(np.vstack([h - l, np.abs(h - prev_c), np.abs(l - prev_c)]), axis=0)
    at = np.empty(n)
    e9 = np.empty(n)
    a_atr, a_ema = 1.0 / 14, 2.0 / 10
    for i in range(n):
        at[i] = tr[i] if i == 0 else at[i - 1] + a_atr * (tr[i] - at[i - 1])
        e9[i] = c[i] if i == 0 else e9[i - 1] + a_ema * (c[i] - e9[i - 1])
    out = df.copy()
    out["vwap"], out["atr"], out["ema9"], out["rvol"] = vw, at, e9, rv
    return out


def daily_stats(daily: pd.DataFrame) -> dict:
    """Summary stats used by research from ~30 daily bars."""
    if daily is None or len(daily) < 5:
        return {}
    d_atr = atr(daily).iloc[-1]
    last_close = float(daily["close"].iloc[-1])
    return {
        "last_close": last_close,
        "avg_volume": float(daily["volume"].tail(20).mean()),
        "atr_pct": float(d_atr / last_close) if last_close else 0.0,
    }
