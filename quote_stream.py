"""Live quote/trade cache fed by Alpaca's websocket, for the top scanner candidates.

Runs in a daemon thread. Entry decisions read from here so they act on prices that
are milliseconds old instead of a 30-second polling cycle. The free IEX feed allows
30 streamed symbols, so subscriptions follow the scanner's current shortlist.
"""
import threading
import time

import config
from alpaca.data.live import StockDataStream

from scanner import data_feed


class QuoteStream:
    def __init__(self, data_key, data_secret, log=print):
        self.log = log
        self._stream = StockDataStream(data_key, data_secret, feed=data_feed())
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        self._symbols: set[str] = set()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="quote-stream", daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            try:
                self._stream.run()
            except Exception as exc:
                self.log(f"Quote stream dropped: {exc}; reconnecting in 5s")
            time.sleep(5)

    async def _on_quote(self, q):
        with self._lock:
            entry = self._cache.setdefault(q.symbol, {})
            entry.update(bid=float(q.bid_price or 0), ask=float(q.ask_price or 0), quote_recv=time.time())

    async def _on_trade(self, t):
        with self._lock:
            entry = self._cache.setdefault(t.symbol, {})
            entry.update(last=float(t.price or 0), trade_recv=time.time())

    def set_symbols(self, symbols):
        wanted = set(list(symbols)[: config.MOMENTUM_STREAM_SYMBOLS])
        removed = sorted(self._symbols - wanted)
        added = sorted(wanted - self._symbols)
        try:
            if removed:
                self._stream.unsubscribe_quotes(*removed)
                self._stream.unsubscribe_trades(*removed)
            if added:
                self._stream.subscribe_quotes(self._on_quote, *added)
                self._stream.subscribe_trades(self._on_trade, *added)
        except Exception as exc:
            self.log(f"Quote stream subscription update failed: {exc}")
            return
        with self._lock:
            for sym in removed:
                self._cache.pop(sym, None)
        self._symbols = wanted

    def get(self, symbol: str, max_age_sec: float):
        """Return a fresh quote dict {bid, ask, last, age_ms} or None if stale/missing."""
        with self._lock:
            entry = dict(self._cache.get(symbol) or {})
        recv = entry.get("quote_recv")
        if not recv or entry.get("ask", 0) <= 0:
            return None
        age = time.time() - recv
        if age > max_age_sec:
            return None
        entry["age_ms"] = age * 1000
        return entry
