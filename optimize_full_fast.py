import datetime as dt
import itertools
import json
from typing import Dict, List

import pandas as pd

import backtest
import config
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame


def fetch(days: int = 365) -> Dict[str, pd.DataFrame]:
    client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    start = dt.datetime.now() - dt.timedelta(days=days)
    data: Dict[str, pd.DataFrame] = {}
    for symbol in backtest.TARGET_WATCHLIST:
        try:
            req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=start)
            bars = client.get_stock_bars(req)
            if isinstance(bars.df.index, pd.MultiIndex) and "symbol" in bars.df.index.names:
                if symbol not in bars.df.index.get_level_values("symbol").unique():
                    continue
                df = bars.df.xs(symbol, level="symbol").copy()
            else:
                df = bars.df.copy()
            if df.empty:
                continue
            data[symbol] = indicators.calculate_technical_indicators(df)
        except Exception:
            continue
    return data


def evaluate(params: Dict[str, float], symbol_data: Dict[str, pd.DataFrame]) -> Dict[str, float]:
    keys = [
        "ENTRY_RSI_MIN", "ENTRY_RSI_MAX", "ENTRY_RVOL_MIN",
        "EXIT_RSI_MIN", "EXIT_RVOL_MAX",
        "WEEKLY_PROFIT_LOCK_MULTIPLIER", "MAX_WEEKLY_DRAWDOWN_PCT", "MAX_HOLD_DAYS",
    ]
    original = {k: getattr(config, k) for k in keys}
    for k, v in params.items():
        setattr(config, k, v)

    try:
        trades: List[Dict[str, object]] = []
        for symbol, df in symbol_data.items():
            if len(df) < 40:
                continue
            in_pos = False
            entry = 0.0
            hold = 0
            shares = 0
            entry_date = None
            for i in range(30, len(df)):
                window = df.iloc[: i + 1]
                close = float(df.iloc[i]["close"])
                regime = indicators.detect_market_regime(window)

                if not in_pos:
                    if regime == "bear" and not config.ALLOW_BEAR_ENTRIES:
                        continue
                    if indicators.is_high_probability_setup(window, regime=regime, risk_mode="normal"):
                        shares = backtest.calculate_position_size(close, config.TARGET_WEEKLY_RETURN_PCT)
                        if shares <= 0:
                            continue
                        in_pos = True
                        entry = close
                        hold = 0
                        entry_date = df.index[i]
                    continue

                hold += 1
                if indicators.is_exit_setup(window, regime=regime, risk_mode="normal") or hold >= int(config.MAX_HOLD_DAYS) or i == len(df) - 1:
                    trades.append({
                        "entry_date": pd.to_datetime(entry_date),
                        "exit_date": pd.to_datetime(df.index[i]),
                        "return_pct": (close - entry) / entry,
                        "dollar_pnl": shares * (close - entry),
                    })
                    in_pos = False

        if not trades:
            return {
                "score": -1e9,
                "signals": 0,
                "weekly_hit_rate": 0.0,
                "max_drawdown_pct": 1.0,
                "total_return_pct": 0.0,
                "total_dollar_pnl": 0.0,
                "win_rate": 0.0,
            }

        tdf = pd.DataFrame(trades).sort_values("exit_date")

        selected = []
        target = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
        drawdown_cap = config.BASE_CAPITAL * config.MAX_WEEKLY_DRAWDOWN_PCT
        wk = None
        wk_pnl = 0.0
        wk_locked = False

        for _, row in tdf.iterrows():
            ex = pd.to_datetime(row["exit_date"]).tz_localize(None)
            iso = ex.isocalendar()
            week_key = f"{iso.year}-W{iso.week:02d}"
            if week_key != wk:
                wk = week_key
                wk_pnl = 0.0
                wk_locked = False
            if wk_locked:
                continue
            selected.append(row)
            wk_pnl += float(row["dollar_pnl"])
            if config.BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK and wk_pnl >= target:
                wk_locked = True
            if config.BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN and wk_pnl <= -drawdown_cap:
                wk_locked = True

        if not selected:
            return {
                "score": -1e9,
                "signals": 0,
                "weekly_hit_rate": 0.0,
                "max_drawdown_pct": 1.0,
                "total_return_pct": 0.0,
                "total_dollar_pnl": 0.0,
                "win_rate": 0.0,
            }

        s = pd.DataFrame(selected)
        ex = pd.to_datetime(s["exit_date"]).dt.tz_localize(None)
        iso = ex.dt.isocalendar()
        week = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
        weekly = s.assign(week=week).groupby("week", sort=True)["dollar_pnl"].sum().reset_index(name="weekly_dollar_pnl")

        weekly_target = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT
        weekly_hit = float((weekly["weekly_dollar_pnl"] >= weekly_target).mean() * 100.0)
        total_return = float(s["return_pct"].sum() * 100.0)
        total_pnl = float(s["dollar_pnl"].sum())
        win_rate = float((s["return_pct"] > 0).mean() * 100.0)
        equity = config.BASE_CAPITAL + weekly["weekly_dollar_pnl"].cumsum()
        peak = equity.cummax()
        dd = (equity - peak) / peak
        max_dd = float(abs(dd.min())) if len(dd) else 0.0

        score = weekly_hit * 2.1 + total_return * 0.45 + win_rate * 0.1 - max_dd * 100.0 * 2.5
        if len(s) < 50:
            score -= 20.0

        return {
            "score": float(score),
            "signals": int(len(s)),
            "weekly_hit_rate": weekly_hit,
            "max_drawdown_pct": max_dd,
            "total_return_pct": total_return,
            "total_dollar_pnl": total_pnl,
            "win_rate": win_rate,
        }
    finally:
        for k, v in original.items():
            setattr(config, k, v)


def run() -> Dict[str, object]:
    symbol_data = fetch(days=365)
    grid = list(itertools.product(
        [36.0, 38.0],
        [52.0, 55.0],
        [0.90, 0.95],
        [56.0, 58.0],
        [0.90, 0.95],
        [0.90, 1.00],
        [0.02, 0.03],
        [3, 5],
    ))

    keys = [
        "ENTRY_RSI_MIN", "ENTRY_RSI_MAX", "ENTRY_RVOL_MIN",
        "EXIT_RSI_MIN", "EXIT_RVOL_MAX",
        "WEEKLY_PROFIT_LOCK_MULTIPLIER", "MAX_WEEKLY_DRAWDOWN_PCT", "MAX_HOLD_DAYS",
    ]

    rows = []
    for combo in grid:
        params = dict(zip(keys, combo))
        if params["ENTRY_RSI_MIN"] >= params["ENTRY_RSI_MAX"]:
            continue
        metrics = evaluate(params, symbol_data)
        rows.append({"params": params, **metrics})

    ranked = sorted(rows, key=lambda x: x["score"], reverse=True)
    result = {"evaluated": len(ranked), "best": ranked[0], "top10": ranked[:10]}
    with open("optimizer_results_full.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    return result


if __name__ == "__main__":
    out = run()
    print(json.dumps(out, indent=2))
