"""Synthetic intraday data for tests and smoke runs. NOT for judging the strategy."""
from __future__ import annotations

from typing import Dict, List

import numpy as np
import pandas as pd

TZ = "America/New_York"


def session_index(date: str, bar_minutes: int = 5) -> pd.DatetimeIndex:
    start = pd.Timestamp(f"{date} 09:30", tz=TZ)
    return pd.date_range(start, periods=int(390 / bar_minutes), freq=f"{bar_minutes}min")


def make_day(date: str, open_px: float, path: List[float] | np.ndarray, base_vol: float = 50_000,
             vol_spikes: Dict[int, float] | None = None, wick: float = 0.001) -> pd.DataFrame:
    """Build 78 five-minute bars from a list of closes (shorter paths are held flat)."""
    idx = session_index(date)
    closes = np.full(len(idx), float(path[-1]))
    closes[: len(path)] = path
    opens = np.concatenate([[open_px], closes[:-1]])
    highs = np.maximum(opens, closes) * (1 + wick)
    lows = np.minimum(opens, closes) * (1 - wick)
    vols = np.full(len(idx), base_vol, dtype=float)
    for i, mult in (vol_spikes or {}).items():
        vols[i] = base_vol * mult
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)


def random_days(symbol_seed: int, dates: List[str], start_px: float = 50.0, daily_vol: float = 0.03,
                base_vol: float = 400_000) -> pd.DataFrame:
    rng = np.random.default_rng(symbol_seed)
    frames, px = [], start_px
    for d in dates:
        n = 78
        gap = rng.normal(0, daily_vol / 2)
        open_px = px * (1 + gap)
        drift = rng.normal(0, 0.005 / n)  # tiny intraday drift: close to a pure random walk
        rets = rng.normal(drift, daily_vol / np.sqrt(n), n)
        closes = open_px * np.cumprod(1 + rets)
        vols = base_vol * rng.lognormal(0, 0.5, n) * np.where(np.arange(n) < 6, 2.5, 1.0)
        df = make_day(d, open_px, closes, base_vol, wick=0.0015)
        df["volume"] = vols
        frames.append(df)
        px = float(closes[-1])
    return pd.concat(frames)


def business_days(start: str, n: int) -> List[str]:
    return [d.date().isoformat() for d in pd.bdate_range(start, periods=n)]
