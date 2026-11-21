"""Research Analyst: builds the day's tradable universe."""
from __future__ import annotations

from typing import Dict, Iterable, List

import pandas as pd

from firm import indicators
from firm.settings import FirmSettings


class ResearchAnalyst:
    name = "research"

    def __init__(self, settings: FirmSettings):
        self.s = settings

    def build_universe(
        self,
        candidates: Iterable[str],
        daily_bars: Dict[str, pd.DataFrame],
        today_open: Dict[str, float] | None = None,
    ) -> List[dict]:
        """Rank candidates by how 'in play' they are today.

        Filters: price band, liquidity, enough daily range (ATR%). Score favours a
        large opening gap and high ATR%, because a 1-day move needs a stock that moves.
        """
        today_open = today_open or {}
        blacklist = {b.upper() for b in self.s.blacklist}
        ranked: List[dict] = []
        for symbol in dict.fromkeys(c.upper() for c in candidates):
            if symbol in blacklist or symbol == self.s.market_symbol:
                continue
            stats = indicators.daily_stats(daily_bars.get(symbol))
            if not stats:
                continue
            price = today_open.get(symbol, stats["last_close"])
            if not (self.s.min_price <= price <= self.s.max_price):
                continue
            if stats["avg_volume"] < self.s.min_avg_daily_volume:
                continue
            if stats["atr_pct"] < self.s.min_atr_pct:
                continue
            gap_pct = (price - stats["last_close"]) / stats["last_close"] if symbol in today_open else 0.0
            score = stats["atr_pct"] * 100 + abs(gap_pct) * 100 * 1.5
            ranked.append({"symbol": symbol, "score": round(score, 3), "gap_pct": gap_pct, **stats})
        ranked.sort(key=lambda r: r["score"], reverse=True)
        return ranked[: self.s.universe_size]
