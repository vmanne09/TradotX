"""Historical market data for replays, cached as parquet under data_cache/.

Uses Alpaca's consolidated SIP feed (free for data older than 15 minutes), split-adjusted
daily bars and raw 1-minute bars. Repeat runs read from disk instead of re-downloading.

Caveat: the universe is today's listed stocks, so stocks that were delisted since are missing
(survivorship bias). That flatters results slightly; treat replay numbers as optimistic.
"""
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import pandas as pd

import config
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

CACHE = Path(__file__).resolve().parent.parent / "data_cache"
ET = "America/New_York"
CHUNK = 1000


class HistoricalData:
    def __init__(self, log=print):
        self.client = StockHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)
        self.log = log
        CACHE.mkdir(exist_ok=True)

    @staticmethod
    def _safe_end() -> datetime:
        return datetime.now(timezone.utc) - timedelta(minutes=20)  # SIP is free once 15+ min old

    def _fetch(self, symbols, timeframe, start, end, adjustment=Adjustment.RAW) -> pd.DataFrame:
        frames = []
        for i in range(0, len(symbols), CHUNK):
            req = StockBarsRequest(symbol_or_symbols=symbols[i:i + CHUNK], timeframe=timeframe, start=start,
                                   end=end, feed=DataFeed.SIP, adjustment=adjustment)
            df = self.client.get_stock_bars(req).df
            if not df.empty:
                frames.append(df.reset_index())
        if not frames:
            return pd.DataFrame(columns=["symbol", "timestamp", "open", "high", "low", "close", "volume", "vwap"])
        out = pd.concat(frames, ignore_index=True)
        out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True).dt.tz_convert(ET)
        return out

    def daily(self, symbols, start: date, end: date, tag: str) -> pd.DataFrame:
        """Split-adjusted daily bars, cached per (tag, start, end)."""
        path = CACHE / f"daily_{tag}_{start}_{end}.parquet"
        if path.exists():
            return pd.read_parquet(path)
        self.log(f"Downloading daily bars: {len(symbols)} symbols, {start} -> {end}")
        start_dt = datetime.combine(start, dtime(0), tzinfo=timezone.utc)
        end_dt = min(datetime.combine(end, dtime(23, 59), tzinfo=timezone.utc), self._safe_end())
        df = self._fetch(list(symbols), TimeFrame.Day, start_dt, end_dt, Adjustment.SPLIT)
        df["date"] = df["timestamp"].dt.date
        df.to_parquet(path, index=False)
        return df

    def minute_day(self, symbols, day: date) -> pd.DataFrame:
        """Regular-session 1-minute bars for one day; cached per day and topped up for new symbols."""
        path = CACHE / f"minute_{day}.parquet"
        cached = pd.read_parquet(path) if path.exists() else None
        have = set(cached["symbol"].unique()) if cached is not None else set()
        if cached is not None and path.with_suffix(".done").exists():
            have |= set(path.with_suffix(".done").read_text().split())
        missing = sorted(set(symbols) - have)
        if missing:
            open_et = pd.Timestamp(datetime.combine(day, dtime(9, 30)), tz=ET)
            close_et = pd.Timestamp(datetime.combine(day, dtime(16, 0)), tz=ET)
            fresh = self._fetch(missing, TimeFrame.Minute, open_et.tz_convert("UTC").to_pydatetime(),
                                min(close_et.tz_convert("UTC").to_pydatetime(), self._safe_end()))
            cached = fresh if cached is None else pd.concat([cached, fresh], ignore_index=True)
            cached.to_parquet(path, index=False)
            # Remember symbols with no bars that day, so they aren't re-requested.
            path.with_suffix(".done").write_text(" ".join(sorted(have | set(missing))))
        if cached is None or cached.empty:
            return pd.DataFrame()
        out = cached[cached["symbol"].isin(symbols)]
        t = out["timestamp"].dt.time
        return out[(t >= dtime(9, 30)) & (t < dtime(16, 0))].sort_values(["symbol", "timestamp"])
