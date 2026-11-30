"""Under-$10 movers list for the Ticker Lookup tab (display only: no orders).

Candidates come from Alpaca's screener: today's top gainers plus the most active stocks by volume and by
trade count. Each one priced between MOVERS_MIN_PRICE and MOVERS_MAX_PRICE, up on the day and with at least
MOVERS_MIN_VOLUME shares traded gets the bot's four entry checks on split-adjusted, all-exchange (SIP)
daily bars. The card filters on the checks the user picks (default: Uptrend plus at least 3 of the 4).
"""
from datetime import datetime, timedelta

import pandas as pd

import config
import indicators

CHECKS = ("RSI in buy band", "Volume participation", "RSI turning up", "Uptrend")
REQUIRED = "Uptrend"  # must be ✓; plus at least MIN_TICKS of the four
MIN_TICKS = 3
MIN_BARS = 60  # EMA50 plus a few weeks
SHORT = {"RSI in buy band": "RSI band", "Volume participation": "Volume", "RSI turning up": "RSI up",
         "Uptrend": "Uptrend"}


def candidates(gainers, actives) -> dict:
    """{symbol: screener price or None}. gainers: objects/dicts with symbol and price; actives: symbols."""
    out = {}
    for g in gainers:
        sym = g["symbol"] if isinstance(g, dict) else g.symbol
        price = g.get("price") if isinstance(g, dict) else getattr(g, "price", None)
        out[sym] = price
    for a in actives:
        sym = a["symbol"] if isinstance(a, dict) else getattr(a, "symbol", a)
        out.setdefault(sym, None)
    # plain tickers only: drops units/rights/warrant classes like ABC.U or ABC.WS
    return {s: p for s, p in out.items() if s.isalpha() and s.isupper() and len(s) <= 5}


def checks(df: pd.DataFrame) -> list[tuple[str, bool, str]]:
    """The bot's four entry checks on the last bar of an indicator frame (always all four)."""
    last = df.iloc[-1]
    regime = indicators.detect_market_regime(df)
    th = indicators._regime_thresholds(regime)
    rsi, rvol = float(last["rsi"]), float(last["rvol"])
    rsi_delta = float(last.get("rsi_delta", 0.0) or 0.0)
    close, ema20, ema50 = float(last["close"]), float(last["ema20"]), float(last["ema50"])
    return [
        ("RSI in buy band", th["entry_rsi_min"] <= rsi <= th["entry_rsi_max"],
         f"RSI {rsi:.0f}, band {th['entry_rsi_min']:.0f}-{th['entry_rsi_max']:.0f}"),
        ("Volume participation", rvol >= th["entry_rvol_min"], f"RVOL {rvol:.1f}, need {th['entry_rvol_min']:.2f}+"),
        ("RSI turning up", rsi_delta >= config.RSI_RECOVERY_DELTA_MIN, f"RSI {rsi_delta:+.1f} today"),
        ("Uptrend", close >= ema50 and ema20 >= ema50, "price and EMA20 above EMA50"),
    ]


def qualifies(chk, required=(REQUIRED,), min_ticks: int = MIN_TICKS) -> bool:
    """Every check in `required` passes and at least `min_ticks` of the four pass."""
    ok = {name for name, passed, _ in chk if passed}
    return all(name in ok for name in required) and len(ok) >= min_ticks


def select(rows: list[dict], required=(REQUIRED,), min_ticks: int = MIN_TICKS) -> list[dict]:
    """Rows matching the chosen checks: most ticks first, then busiest."""
    keep = [r for r in rows if r and qualifies(r["checks"], required, min_ticks)]
    return sorted(keep, key=lambda r: (-r["passed"], -r["volume"]))


def assess(symbol: str, bars: pd.DataFrame) -> dict | None:
    """One row for the list, or None if the stock fails the price/volume/day-change filters or lacks history."""
    if bars is None or len(bars) < MIN_BARS:
        return None
    df = indicators.calculate_technical_indicators(bars[["open", "high", "low", "close", "volume"]].copy())
    last, prev = df.iloc[-1], df.iloc[-2]
    price, volume = float(last["close"]), float(last["volume"])
    change = price / float(prev["close"]) - 1 if prev["close"] else 0.0
    if not (config.MOVERS_MIN_PRICE <= price < config.MOVERS_MAX_PRICE):
        return None
    if volume < config.MOVERS_MIN_VOLUME or change <= 0:
        return None
    chk = checks(df)
    return {"symbol": symbol, "price": price, "change": change, "volume": volume, "dollar_volume": price * volume,
            "rvol": float(last["rvol"]), "rsi": float(last["rsi"]), "day_low": float(last["low"]),
            "day_high": float(last["high"]), "checks": chk, "passed": sum(1 for _, ok, _ in chk if ok),
            "qualifies": qualifies(chk)}


def rank(rows: list[dict]) -> list[dict]:
    """Every row that passed the filters: qualifiers first (4 of 4 before 3), then most ticks, then busiest."""
    keep = [r for r in rows if r]
    return sorted(keep, key=lambda r: (not r["qualifies"], -r["passed"], -r["volume"]))


def scan(screener, data_client) -> dict:
    """Live scan. Returns {"rows", "scanned", "candidates", "as_of", "updated"}."""
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.requests import MarketMoversRequest, MostActivesRequest, StockBarsRequest
    from alpaca.data.timeframe import TimeFrame

    movers = screener.get_market_movers(MarketMoversRequest(top=50))
    by_vol = screener.get_most_actives(MostActivesRequest(top=100, by="volume")).most_actives
    by_trades = screener.get_most_actives(MostActivesRequest(top=100, by="trades")).most_actives
    cands = candidates(movers.gainers, list(by_vol) + list(by_trades))
    # screener price is a cheap pre-filter; the bars decide (allow a little slack either side)
    syms = sorted(s for s, p in cands.items()
                  if p is None or config.MOVERS_MIN_PRICE * 0.8 <= p < config.MOVERS_MAX_PRICE * 1.2)
    rows, as_of = [], None
    end = datetime.now() - timedelta(minutes=16)  # free SIP data must be 15+ minutes old
    for i in range(0, len(syms), 100):
        req = StockBarsRequest(symbol_or_symbols=syms[i:i + 100], timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                               adjustment=Adjustment.SPLIT, start=end - timedelta(days=200), end=end)
        df = data_client.get_stock_bars(req).df
        if df.empty:
            continue
        for sym in df.index.get_level_values("symbol").unique():
            bars = df.xs(sym, level="symbol")
            as_of = max(as_of, bars.index[-1]) if as_of is not None else bars.index[-1]
            rows.append(assess(sym, bars))
    return {"rows": rank(rows), "scanned": len(syms), "candidates": len(cands), "as_of": as_of,
            "updated": movers.last_updated}
