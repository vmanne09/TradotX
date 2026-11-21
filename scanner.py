"""Market-wide gainer scanner.

Sweeps every tradable US common stock with batched snapshots (about 13 requests
for ~12.7k symbols), merges in Alpaca's full-market movers screener, and applies
the momentum filters before anything can be traded.
"""
import re
import time
from dataclasses import dataclass, field

import config
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.historical.screener import ScreenerClient
from alpaca.data.requests import MarketMoversRequest, StockSnapshotRequest
from alpaca.trading.client import TradingClient

LISTED_EXCHANGES = {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS", "NYSEARCA", "TXSE"}
SYMBOL_PATTERN = re.compile(r"^[A-Z]{1,5}$")
# Matched against the asset name; drops warrants, units, rights and preferreds.
EXCLUDED_NAME_PATTERN = re.compile(
    r"\b(warrants?|units?|rights?|preferred|pfd|notes?|debentures?|when issued|ADW)\b", re.IGNORECASE
)
# ETFs/ETNs, incl. leveraged and inverse products that "gain" when the market falls.
FUND_NAME_PATTERN = re.compile(
    r"\b(ETFs?|ETNs?|ETP|ProShares|Direxion|UltraPro|UltraShort|Trust, Series|-?\d+(\.\d+)?x)\b", re.IGNORECASE
)
QUOTE_FRESH_SEC = 60
SNAPSHOT_BATCH_SIZE = 1000
UNIVERSE_REFRESH_SEC = 6 * 3600


@dataclass
class Candidate:
    symbol: str
    price: float
    prev_close: float
    gap_pct: float
    day_high: float
    vwap: float
    bid: float
    ask: float
    est_dollar_volume: float
    est_share_volume: float
    source: str = "sweep"
    quote_fresh: bool = True
    reasons: list = field(default_factory=list)

    @property
    def spread_pct(self) -> float:
        if self.bid <= 0 or self.ask <= 0 or self.ask < self.bid:
            return float("inf")
        mid = (self.bid + self.ask) / 2.0
        return (self.ask - self.bid) / mid


def data_feed() -> DataFeed:
    return DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX


def volume_scale() -> float:
    """IEX sees only a slice of market volume; scale it up to estimate the full-market figure."""
    if config.DATA_FEED == "sip":
        return 1.0
    return 1.0 / max(0.001, config.IEX_VOLUME_SHARE)


def is_common_stock(asset: dict) -> bool:
    if not asset.get("tradable"):
        return False
    if asset.get("exchange") not in LISTED_EXCHANGES:
        return False
    symbol = str(asset.get("symbol", ""))
    if not SYMBOL_PATTERN.match(symbol):
        return False
    name = str(asset.get("name", ""))
    if EXCLUDED_NAME_PATTERN.search(name):
        return False
    if not config.MOMENTUM_ALLOW_ETFS and FUND_NAME_PATTERN.search(name):
        return False
    return True


def _quote_age_sec(quote: dict, now: float):
    ts = quote.get("t")
    if not ts:
        return None
    try:
        from datetime import datetime
        # Trim nanoseconds to microseconds so fromisoformat can parse it.
        base, _, frac = ts.rstrip("Z").partition(".")
        parsed = datetime.fromisoformat(f"{base}.{(frac or '0')[:6]}+00:00")
        return now - parsed.timestamp()
    except ValueError:
        return None


def candidate_from_snapshot(symbol: str, snap: dict, source: str = "sweep"):
    """Build a Candidate from a raw snapshot dict; returns None if data is missing."""
    if not snap:
        return None
    trade = snap.get("latestTrade") or {}
    quote = snap.get("latestQuote") or {}
    daily = snap.get("dailyBar") or {}
    prev = snap.get("prevDailyBar") or {}

    price = float(trade.get("p") or daily.get("c") or 0)
    prev_close = float(prev.get("c") or 0)
    if price <= 0 or prev_close <= 0:
        return None

    share_volume = float(daily.get("v") or 0) * volume_scale()
    vwap = float(daily.get("vw") or price)
    age = _quote_age_sec(quote, time.time())
    return Candidate(
        quote_fresh=age is None or age <= QUOTE_FRESH_SEC,
        symbol=symbol,
        price=price,
        prev_close=prev_close,
        gap_pct=price / prev_close - 1.0,
        day_high=float(daily.get("h") or price),
        vwap=vwap,
        bid=float(quote.get("bp") or 0),
        ask=float(quote.get("ap") or 0),
        est_dollar_volume=share_volume * vwap,
        est_share_volume=share_volume,
        source=source,
    )


def passes_filters(c: Candidate, equity: float) -> bool:
    """Apply the agreed momentum filters. Records the failing reason on the candidate."""
    max_price = min(config.MOMENTUM_MAX_PRICE, max(0.0, equity) * config.MOMENTUM_MAX_PRICE_EQUITY_PCT)
    if c.price < config.MOMENTUM_MIN_PRICE:
        c.reasons.append("price<min")
    elif c.price > max_price:
        c.reasons.append("price>max")
    if c.gap_pct < config.MOMENTUM_MIN_GAP_PCT:
        c.reasons.append("gap<min")
    elif c.gap_pct > config.MOMENTUM_MAX_GAP_PCT:
        c.reasons.append("gap>max")
    if c.est_dollar_volume < config.MOMENTUM_MIN_DOLLAR_VOLUME:
        c.reasons.append("dollar-volume")
    if c.est_share_volume < config.MOMENTUM_MIN_SHARE_VOLUME:
        c.reasons.append("share-volume")
    # A stale quote says nothing about the current spread; the live-stream check at entry still applies.
    if c.quote_fresh and c.spread_pct > config.MOMENTUM_MAX_SPREAD_PCT:
        c.reasons.append("spread")
    return not c.reasons


class MarketScanner:
    def __init__(self, api_key, secret_key, data_key, data_secret, log=print):
        self.log = log
        self.trading = TradingClient(api_key, secret_key, paper=config.ALPACA_PAPER, raw_data=True)
        self.data = StockHistoricalDataClient(data_key, data_secret, raw_data=True)
        self.screener = ScreenerClient(data_key, data_secret)
        self.universe: list[str] = []
        self._universe_loaded_at = 0.0
        self.last_scan_ms = 0.0
        self.last_stats: dict = {}

    def refresh_universe(self, force: bool = False) -> list[str]:
        if not force and self.universe and time.time() - self._universe_loaded_at < UNIVERSE_REFRESH_SEC:
            return self.universe
        # Raw request: alpaca-py's Asset model rejects newer exchange codes (e.g. TXSE).
        assets = self.trading.get("/assets", {"status": "active", "asset_class": "us_equity"}) or []
        self.universe = sorted(a["symbol"] for a in assets if is_common_stock(a))
        self._universe_loaded_at = time.time()
        self.log(f"Scanner universe loaded: {len(self.universe)} common stocks")
        return self.universe

    def _screener_symbols(self) -> set[str]:
        try:
            movers = self.screener.get_market_movers(MarketMoversRequest(top=50))
            return {g.symbol for g in movers.gainers}
        except Exception as exc:
            self.log(f"Movers screener unavailable: {exc}")
            return set()

    def snapshots(self, symbols: list[str]) -> dict:
        out = {}
        for i in range(0, len(symbols), SNAPSHOT_BATCH_SIZE):
            batch = symbols[i:i + SNAPSHOT_BATCH_SIZE]
            try:
                out.update(self.data.get_stock_snapshot(StockSnapshotRequest(symbol_or_symbols=batch, feed=data_feed())) or {})
            except Exception as exc:
                self.log(f"Snapshot batch {i // SNAPSHOT_BATCH_SIZE + 1} failed: {exc}")
        return out

    def scan(self, equity: float) -> list[Candidate]:
        """Full-market sweep. Returns filtered candidates ranked by gap, strongest first."""
        started = time.perf_counter()
        universe = set(self.refresh_universe())
        screener_hits = self._screener_symbols() & universe
        snaps = self.snapshots(sorted(universe))

        passed, rejected = [], 0
        for symbol, snap in snaps.items():
            c = candidate_from_snapshot(symbol, snap, "screener" if symbol in screener_hits else "sweep")
            if c is None:
                continue
            if passes_filters(c, equity):
                passed.append(c)
            else:
                rejected += 1

        passed.sort(key=lambda c: c.gap_pct, reverse=True)
        self.last_scan_ms = (time.perf_counter() - started) * 1000
        self.last_stats = {
            "universe": len(universe),
            "snapshots": len(snaps),
            "passed": len(passed),
            "rejected": rejected,
            "screener_hits": len(screener_hits),
            "ms": round(self.last_scan_ms),
        }
        return passed
