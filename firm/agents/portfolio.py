"""Portfolio Manager: decides which ideas compete for the open slots."""
from __future__ import annotations

from typing import Iterable, List, Set

from firm.models import Signal
from firm.settings import FirmSettings


class PortfolioManager:
    name = "portfolio"

    def __init__(self, settings: FirmSettings):
        self.s = settings

    def select(self, signals: Iterable[Signal], busy_symbols: Set[str], open_positions: int,
               market_ok: bool) -> List[Signal]:
        if not market_ok:
            return []
        best = {}
        for sig in signals:
            if sig.symbol in busy_symbols:
                continue
            current = best.get(sig.symbol)
            if current is None or sig.score > current.score:
                best[sig.symbol] = sig
        slots = max(0, self.s.max_open_positions - open_positions)
        ranked = sorted(best.values(), key=lambda s: s.score, reverse=True)
        return ranked[:slots]
