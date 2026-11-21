"""Execution Trader: the only agent allowed to talk to the broker's order API."""
from __future__ import annotations

from typing import Optional

from firm.models import OrderTicket
from firm.settings import FirmSettings


class ExecutionTrader:
    name = "execution"

    def __init__(self, settings: FirmSettings, broker):
        self.s = settings
        self.broker = broker

    def submit(self, ticket: OrderTicket) -> Optional[str]:
        """Send a bracket order (entry + stop + take-profit). Returns order id, or None in dry-run."""
        if not self.s.live_trading:
            return None
        return self.broker.submit_bracket(ticket)

    def flatten(self) -> int:
        """Cancel all open orders and close every position. Returns positions closed."""
        if not self.s.live_trading:
            return 0
        return self.broker.close_all()
