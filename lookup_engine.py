"""Ticker Lookup engine: one ticker's assessment, shared by the dashboard (live searches) and the bot (the
morning snapshot between 9:45 and 10:00 ET, 15 minutes into the session).

Data: past sessions come from Alpaca's consolidated SIP feed, split-adjusted. On the free data plan SIP is only
served 15+ minutes late, so while the market is open today's bar is rebuilt from the real-time IEX feed: open,
high, low and the latest price. IEX carries only a few percent of all trading, so today's volume is judged by
pace: IEX volume so far against IEX volume by the same time of day on recent sessions, scaled to the stock's
normal full-day volume. A stock trading at twice its usual pace at 9:45 gets RVOL ~2.0, instead of looking
"quiet" just because the day has barely started.
"""
from datetime import datetime, time as dtime, timedelta, timezone

import pandas as pd
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

import assessment
import indicators
import lookup_cache

ET = "America/New_York"
OPEN = dtime(9, 30)
SNAPSHOT_START, SNAPSHOT_END = dtime(9, 45), dtime(10, 0)  # bot re-assesses saved lookups in this window
SNAPSHOT_LIMIT = 30         # how many recent lookups the morning snapshot refreshes
PACE_SESSIONS = 10          # recent sessions averaged for the time-of-day volume pace
SIP_DELAY = timedelta(minutes=16)
COLS = ["open", "high", "low", "close", "volume"]


def _split(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return {}
    return {s: df.xs(s, level="symbol").copy() for s in df.index.get_level_values("symbol").unique()}


def daily_history(client, symbols, now: datetime, days: int = 200) -> dict:
    """Split-adjusted SIP daily bars. During the session the last row is today's partial bar, ~16 min old."""
    req = StockBarsRequest(symbol_or_symbols=list(symbols), timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                           adjustment=Adjustment.SPLIT, start=now - timedelta(days=days), end=now - SIP_DELAY)
    return _split(client.get_stock_bars(req).df)


def pace_ratio(today_min: pd.DataFrame, past_bars: pd.DataFrame, cut: dtime) -> float | None:
    """Today's IEX volume before `cut` (ET) over the average IEX volume between the open and `cut` on recent
    sessions. None when there's too little to compare (first minutes of the day, thin IEX history)."""
    if today_min is None or past_bars is None or today_min.empty or past_bars.empty or cut <= OPEN:
        return None
    t = today_min.index.tz_convert(ET)
    today_vol = float(today_min["volume"].to_numpy()[(t.time >= OPEN) & (t.time < cut)].sum())
    p = past_bars.index.tz_convert(ET)
    mask = (p.time >= OPEN) & (p.time < cut)
    by_day = past_bars["volume"][mask].groupby(p.date[mask]).sum().tail(PACE_SESSIONS)
    by_day = by_day[by_day > 0]
    if len(by_day) < 3 or today_vol <= 0:
        return None
    return today_vol / float(by_day.mean())


def live_today(client, symbols, hist: dict, now: datetime) -> tuple[dict, dict]:
    """(bars, meta): `hist` with today's bar rebuilt from real-time IEX data. Symbols without IEX trades today
    keep their delayed SIP bars. meta[symbol] = {"price_time", "pace"} for the rebuilt ones."""
    now_et = pd.Timestamp(now).tz_convert(ET)
    day = now_et.normalize()
    open_utc = (day + pd.Timedelta(hours=9, minutes=30)).tz_convert("UTC")
    mins = (now_et.hour * 60 + now_et.minute) // 5 * 5  # compare whole 5-minute blocks on both sides
    cut = dtime(mins // 60, mins % 60)
    syms = list(symbols)
    today = _split(client.get_stock_bars(StockBarsRequest(
        symbol_or_symbols=syms, timeframe=TimeFrame.Minute, feed=DataFeed.IEX,
        start=open_utc.to_pydatetime(), end=now)).df)
    past = _split(client.get_stock_bars(StockBarsRequest(
        symbol_or_symbols=syms, timeframe=TimeFrame(5, TimeFrameUnit.Minute), feed=DataFeed.IEX,
        start=(day - pd.Timedelta(days=PACE_SESSIONS * 2)).tz_convert("UTC").to_pydatetime(),
        end=open_utc.to_pydatetime())).df)
    out, meta = dict(hist), {}
    for s in syms:
        h, tm = hist.get(s), today.get(s)
        if h is None or h.empty or tm is None or tm.empty:
            continue
        done = h[h.index.tz_convert(ET).normalize() < day][COLS]  # completed sessions only
        if done.empty:
            continue
        ratio = pace_ratio(tm, past.get(s), cut)
        normal = float(done["volume"].tail(20).mean())
        # No pace yet (first 5 minutes, thin IEX history): assume a normal day, RVOL ~1.0, which stays under the
        # entry bar, so an unknown never reads as strong participation.
        vol = ratio * normal if ratio is not None else normal
        bar = pd.DataFrame({"open": [float(tm["open"].iloc[0])], "high": [float(tm["high"].max())],
                            "low": [float(tm["low"].min())], "close": [float(tm["close"].iloc[-1])],
                            "volume": [vol]}, index=pd.DatetimeIndex([day.tz_convert("UTC")], name=done.index.name))
        out[s] = pd.concat([done, bar])
        meta[s] = {"price_time": tm.index[-1], "pace": ratio}
    return out, meta


def extended_quote(client, symbol: str, now: datetime) -> dict | None:
    """Latest price traded outside the regular session (pre-market, after-hours or overnight), from SIP minute
    bars ~16 minutes late. None when nothing has traded since the last regular-session bar.

    Since 23/5 trading began (Dec 6, 2026) a stock can move a lot between closes; the assessment itself stays on
    regular-session bars, which its rules were built and tested on, and this price is shown next to it."""
    try:
        df = client.get_stock_bars(StockBarsRequest(
            symbol_or_symbols=symbol, timeframe=TimeFrame.Minute, feed=DataFeed.SIP, adjustment=Adjustment.SPLIT,
            start=now - timedelta(days=4), end=now - SIP_DELAY)).df
    except Exception:
        return None
    if df is None or df.empty:
        return None
    bars = df.xs(symbol, level="symbol") if "symbol" in df.index.names else df
    t = bars.index.tz_convert(ET)
    regular = (t.time >= OPEN) & (t.time < dtime(16, 0)) & (t.dayofweek < 5)
    if not regular.any():
        return None
    after = bars[t > t[regular][-1]]
    if after.empty:
        return None
    last_t = after.index[-1].tz_convert(ET)
    hhmm = last_t.time()
    sess = "pre" if dtime(4, 0) <= hhmm < OPEN else "after" if dtime(16, 0) <= hhmm < dtime(20, 0) else "overnight"
    close = float(bars[regular]["close"].iloc[-1])
    try:  # the official close (closing auction) comes from the daily bar of that last regular session
        day = t[regular][-1].normalize()
        d = client.get_stock_bars(StockBarsRequest(
            symbol_or_symbols=symbol, timeframe=TimeFrame.Day, feed=DataFeed.SIP, adjustment=Adjustment.SPLIT,
            start=now - timedelta(days=6), end=now - SIP_DELAY)).df
        d = d.xs(symbol, level="symbol") if "symbol" in d.index.names else d
        d = d[d.index.tz_convert(ET).normalize() == day]
        if not d.empty:
            close = float(d["close"].iloc[-1])
    except Exception:
        pass
    return {"price": float(after["close"].iloc[-1]), "time": last_t, "session": sess, "close": close,
            "close_day": t[regular][-1], "volume": float(after["volume"].sum())}


def stressed(spy: pd.DataFrame | None, now: datetime) -> bool:
    """Market-stress flag from SPY's completed sessions (today's partial bar left out)."""
    if spy is None or spy.empty:
        return False
    today = pd.Timestamp(now).tz_convert(ET).date()
    closes = spy["close"]
    closes = closes[closes.index.tz_convert(ET).date < today]
    return indicators.market_stress(closes)[0]


def forward_odds(client, symbol: str, now: datetime) -> dict:
    """Odds of going up from 5 years of split-adjusted SIP bars on days like today."""
    try:
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, feed=DataFeed.SIP,
                               adjustment=Adjustment.SPLIT, start=now - timedelta(days=5 * 365 + 90),
                               end=now - SIP_DELAY)
        df = client.get_stock_bars(req).df
        hist = df.xs(symbol, level="symbol").copy() if not df.empty else df
    except Exception as exc:
        return {"ok": False, "reason": f"couldn't load long history ({exc})."}
    return assessment.forward_odds(hist)


def assess_symbol(client, symbol: str, is_open: bool, next_open=None, now: datetime | None = None):
    """(payload, error) for one ticker as of `now`, ready for lookup_cache.put."""
    now = now or datetime.now(timezone.utc)
    try:
        hist = daily_history(client, [symbol, "SPY"], now)
    except Exception as exc:
        return None, f"Couldn't load {symbol}: {exc}"
    meta = {}
    if is_open:
        try:
            hist, meta = live_today(client, [symbol, "SPY"], hist, now)
        except Exception:
            meta = {}  # IEX hiccup: fall back to the 16-minute-old SIP bars
    if symbol not in hist:
        return None, f"No daily data for {symbol}. Check the symbol."
    a = assessment.assess(hist[symbol], market_stressed=stressed(hist.get("SPY"), now))
    if not a["ok"]:
        return None, f"{symbol}: {a['reason']}"
    m = meta.get(symbol, {})
    payload = {"a": a, "odds": forward_odds(client, symbol, now),
               "fresh_until": lookup_cache.next_refresh(next_open, is_open, now), "computed_at": now,
               "live": bool(m), "price_time": m.get("price_time"), "pace": m.get("pace")}
    return payload, None
