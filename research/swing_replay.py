"""Daily replay of the live swing strategy (main.py) on the shared watchlist.

Uses the live functions directly (indicators.calculate_technical_indicators, detect_market_regime,
is_high_probability_setup, is_exit_setup, should_hold_for_profit_run), so it tests the same rules.

Decisions are made on a day's close and filled at the next day's open. Each day, for open
positions, in this order: initial stop (intraday low), take-profit (intraday high), breakeven
stop once armed, then at the close: timeout, profit-run hold, indicator exit.

Simplifications vs live: the live bot also checks intraday every 30s and stops entries via the
weekly governor; those aren't modelled. Equal position size per trade.
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd

import config
import indicators
from research.data import HistoricalData

SLIPPAGE = 0.0005


def run(years: float = 2.0, symbols=None, log=print) -> pd.DataFrame:
    symbols = list(symbols or config.TARGET_WATCHLIST)
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=int(365 * years) + 120)  # warm-up for EMA50/RSI
    daily = HistoricalData(log=log).daily(symbols, start, end, tag=f"swing{len(symbols)}")
    stop_pct, tp_pct = config.EXIT_INITIAL_STOP_PCT, config.EXIT_TAKE_PROFIT_PCT
    be_pct, max_days = config.EXIT_BREAKEVEN_TRIGGER_PCT, config.MAX_HOLD_DAYS
    trades = []
    for sym, df in daily.groupby("symbol"):
        df = indicators.calculate_technical_indicators(df.sort_values("date").reset_index(drop=True))
        pos = None
        for i in range(60, len(df) - 1):
            today, view = df.iloc[i], df.iloc[: i + 1]
            regime = indicators.detect_market_regime(view)
            if pos is not None:
                exit_px, reason = None, None
                held = i - pos["i"]
                if today.low <= pos["stop"]:
                    exit_px = min(today.open, pos["stop"]) * (1 - SLIPPAGE)
                    reason = "BREAKEVEN" if pos["armed"] else "STOP"
                elif today.high >= pos["target"]:
                    exit_px, reason = pos["target"], "TARGET"
                else:
                    pos["peak"] = max(pos["peak"], today.high)
                    if not pos["armed"] and pos["peak"] >= pos["entry"] * (1 + be_pct):
                        pos["armed"], pos["stop"] = True, max(pos["stop"], pos["entry"])
                    close = today.close
                    if held >= max_days and (close < pos["entry"] or indicators.is_exit_setup(view, regime=regime)):
                        exit_px, reason = close * (1 - SLIPPAGE), "TIMEOUT"
                    elif indicators.should_hold_for_profit_run(view, pos["entry"], close, today.atr, pos["peak"]):
                        pass
                    elif indicators.is_exit_setup(view, regime=regime):
                        exit_px, reason = close * (1 - SLIPPAGE), "SIGNAL"
                if exit_px is not None:
                    trades.append({**pos["features"], "symbol": sym, "date": pos["date"], "exit_date": today.date,
                                   "entry": pos["entry"], "exit": exit_px, "reason": reason, "filled": True,
                                   "ret": exit_px / pos["entry"] - 1, "days_held": held})
                    pos = None
                continue
            if regime == "bear" and not config.ALLOW_BEAR_ENTRIES:
                continue
            if not indicators.is_high_probability_setup(view, regime=regime):
                continue
            nxt = df.iloc[i + 1]
            entry = nxt.open * (1 + SLIPPAGE)
            pos = {"i": i + 1, "date": nxt.date, "entry": entry, "peak": entry, "armed": False,
                   "stop": entry * (1 - stop_pct), "target": entry * (1 + tp_pct),
                   "features": {"regime": regime, "rsi": float(today.rsi), "rvol": float(today.rvol),
                                "ema_gap": float(today.close / today.ema50 - 1)}}
    log(f"  swing replay: {len(trades)} trades across {len(symbols)} symbols")
    return pd.DataFrame(trades)
