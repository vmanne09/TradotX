"""Strategy desk. Each strategist looks at COMPLETED 5-minute bars for one symbol
and returns at most one Signal for the latest bar.

Long-only intraday setups:
  * ORBStrategist        - opening-range breakout confirmed by volume and VWAP
  * VWAPReclaimStrategist - pullback into VWAP in a strong day, then reclaim
"""
from __future__ import annotations

from typing import List, Optional

import pandas as pd

from firm import indicators
from firm.models import Signal
from firm.settings import FirmSettings


class BaseStrategist:
    name = "base"

    def __init__(self, settings: FirmSettings):
        self.s = settings

    def evaluate(self, symbol: str, bars: pd.DataFrame, session_open: pd.Timestamp) -> Optional[Signal]:
        raise NotImplementedError

    def _clamp_stop(self, entry: float, stop: float) -> Optional[float]:
        """Widen too-tight stops, reject too-wide ones."""
        if stop >= entry:
            return None
        dist = (entry - stop) / entry
        if dist > self.s.max_stop_pct:
            return None
        if dist < self.s.min_stop_pct:
            stop = entry * (1 - self.s.min_stop_pct)
        return stop


class ORBStrategist(BaseStrategist):
    name = "orb"

    def evaluate(self, symbol, bars, session_open):
        if len(bars) < 4:
            return None
        rng = indicators.opening_range(bars, session_open, self.s.opening_range_minutes)
        if rng is None:
            return None
        or_high, or_low = rng
        or_end = session_open + pd.Timedelta(minutes=self.s.opening_range_minutes)
        post = bars[bars.index >= or_end]
        if post.empty:
            return None

        df = indicators.enrich(bars)
        last = df.iloc[-1]
        prev_close = float(df["close"].iloc[-2])
        close = float(last["close"])

        # Fresh breakout only: this bar closes above the range, the previous did not.
        if not (close > or_high and prev_close <= or_high):
            return None
        if close <= float(last["vwap"]):
            return None
        rvol = float(last["rvol"]) if pd.notna(last["rvol"]) else 0.0
        if rvol < self.s.orb_min_rvol:
            return None
        # Avoid chasing a breakout bar that already ran far beyond the range.
        if (close - or_high) > 0.5 * (or_high - or_low):
            return None

        midpoint = (or_high + or_low) / 2.0
        stop = self._clamp_stop(close, max(midpoint, float(last["low"])))
        if stop is None:
            return None
        score = rvol * (1 + (close - float(last["vwap"])) / close * 100)
        return Signal(symbol, self.name, close, stop, round(score, 3), df.index[-1],
                      reason=f"ORB break {or_high:.2f}, rvol {rvol:.1f}")


class VWAPReclaimStrategist(BaseStrategist):
    name = "vwap_reclaim"

    def evaluate(self, symbol, bars, session_open):
        or_end = session_open + pd.Timedelta(minutes=self.s.opening_range_minutes)
        if len(bars) < 8 or bars.index[-1] < or_end:
            return None
        df = indicators.enrich(bars)
        last, prev = df.iloc[-1], df.iloc[-2]
        rng = indicators.opening_range(bars, session_open, self.s.opening_range_minutes)
        if rng is None:
            return None
        or_high, _ = rng

        # Strong day: price has already traded above the opening range high.
        if float(df["high"].max()) <= or_high:
            return None
        # Previous bar dipped to/below VWAP, this bar closes back above it, bullish candle.
        dipped = float(prev["low"]) <= float(prev["vwap"]) * 1.001
        reclaimed = float(last["close"]) > float(last["vwap"]) and float(last["close"]) > float(last["open"])
        if not (dipped and reclaimed):
            return None
        # VWAP must be rising (trend intact).
        if float(df["vwap"].iloc[-1]) < float(df["vwap"].iloc[-4]):
            return None
        rvol = float(last["rvol"]) if pd.notna(last["rvol"]) else 0.0
        if rvol < self.s.vwap_min_rvol:
            return None

        close = float(last["close"])
        swing_low = float(min(prev["low"], last["low"]))
        stop = self._clamp_stop(close, swing_low * 0.999)
        if stop is None:
            return None
        score = rvol * 0.9
        return Signal(symbol, self.name, close, stop, round(score, 3), df.index[-1],
                      reason=f"VWAP reclaim, rvol {rvol:.1f}")


def build_strategists(settings: FirmSettings) -> List[BaseStrategist]:
    desks: List[BaseStrategist] = []
    if settings.enable_orb:
        desks.append(ORBStrategist(settings))
    if settings.enable_vwap_reclaim:
        desks.append(VWAPReclaimStrategist(settings))
    return desks
