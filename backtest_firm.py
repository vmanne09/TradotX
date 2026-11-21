"""Backtest the TradotX Firm on 5-minute bars.

Data sources:
    --csv-dir DIR      one CSV per symbol (SYMBOL.csv) with columns timestamp,open,high,low,close,volume
                       (timestamps in US/Eastern or with a UTC offset)
    --alpaca           download from Alpaca: --start 2026-08-01 --end 2026-11-20 [--symbols AAPL,NVDA,...]
    --synthetic        random data, only to check the plumbing works

Tip: tune on one period, then confirm on a later period you did NOT tune on.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from firm.backtest import run_backtest
from firm.reporting import print_scorecard
from firm.settings import FirmSettings
from firm.sim import FrameDataProvider
from firm import synthetic


def load_csv_dir(path: str):
    frames = {}
    for f in Path(path).glob("*.csv"):
        df = pd.read_csv(f, parse_dates=["timestamp"], index_col="timestamp")
        frames[f.stem.upper()] = df[["open", "high", "low", "close", "volume"]]
    return frames


def load_alpaca(start: str, end: str, symbols, settings: FirmSettings):
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    from firm.alpaca_adapter import AlpacaData

    data = AlpacaData(os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"], settings)
    s, e = pd.Timestamp(start, tz="America/New_York"), pd.Timestamp(end, tz="America/New_York")
    intraday = data._bars(symbols, TimeFrame(settings.bar_minutes, TimeFrameUnit.Minute),
                          s.to_pydatetime(), e.to_pydatetime(), "sip")
    intraday = {k: v.between_time("09:30", "15:55") for k, v in intraday.items()}
    daily = data._bars(symbols, TimeFrame.Day, (s - pd.Timedelta(days=70)).to_pydatetime(), e.to_pydatetime(), "sip")
    return intraday, daily


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--csv-dir")
    p.add_argument("--alpaca", action="store_true")
    p.add_argument("--synthetic", action="store_true")
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--symbols", default="")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--trades-out", help="write trades to this CSV")
    a = p.parse_args()

    load_dotenv()
    settings = FirmSettings.from_env()
    daily = None
    if a.csv_dir:
        intraday = load_csv_dir(a.csv_dir)
    elif a.alpaca:
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()] or list(settings.fallback_universe)
        intraday, daily = load_alpaca(a.start, a.end, syms, settings)
    else:
        dates = synthetic.business_days("2026-09-01", 60)
        intraday = {f"SYN{i}": synthetic.random_days(i, dates, start_px=20 + 10 * i) for i in range(8)}
        intraday["SPY"] = synthetic.random_days(99, dates, start_px=500, daily_vol=0.01, base_vol=2_000_000)
        print("Using SYNTHETIC random data: results say nothing about real performance.")

    data = FrameDataProvider(intraday, daily, bar_minutes=settings.bar_minutes)
    result = run_backtest(data, settings, verbose=a.verbose)
    print_scorecard(result["scorecard"])
    if a.trades_out:
        pd.DataFrame(result["trades"]).to_csv(a.trades_out, index=False)
        print(f"Trades written to {a.trades_out}")


if __name__ == "__main__":
    main()
