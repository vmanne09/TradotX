import datetime as dt
import itertools
import json
from dataclasses import dataclass
from typing import Dict, List

import pandas as pd

import backtest
import config
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame


@dataclass
class Result:
    params: Dict[str, object]
    score: float
    weekly_hit_rate: float
    max_drawdown_pct: float
    total_return_pct: float
    total_dollar_pnl: float
    win_rate: float
    signals: int


def fetch_data(days: int = 365) -> Dict[str, pd.DataFrame]:
    client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    start = dt.datetime.now() - dt.timedelta(days=days)
    out: Dict[str, pd.DataFrame] = {}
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
            out[symbol] = indicators.calculate_technical_indicators(df)
        except Exception as exc:
            print(f"[STEP1] skip {symbol}: {exc}")
    return out


def set_params(params: Dict[str, object]) -> Dict[str, object]:
    keys = [
        "ENTRY_RSI_MIN",
        "ENTRY_RSI_MAX",
        "ENTRY_RVOL_MIN",
        "EXIT_RSI_MIN",
        "EXIT_RVOL_MAX",
        "RSI_RECOVERY_DELTA_MIN",
        "REQUIRE_UPTREND",
    ]
    prev = {k: getattr(config, k) for k in keys}
    for k, v in params.items():
        setattr(config, k, v)
    return prev


def restore_params(prev: Dict[str, object]) -> None:
    for k, v in prev.items():
        setattr(config, k, v)


def evaluate(data: Dict[str, pd.DataFrame], params: Dict[str, object], max_hold_days: int = 5) -> Result:
    prev = set_params(params)
    try:
        trades: List[Dict[str, object]] = []
        for symbol, df in data.items():
            if len(df) < 40:
                continue
            in_pos = False
            entry = 0.0
            shares = 0
            hold = 0
            entry_date = None

            for i in range(30, len(df)):
                window = df.iloc[: i + 1]
                close = float(df.iloc[i]["close"])

                if not in_pos:
                    if indicators.is_high_probability_setup(window):
                        shares = backtest.calculate_position_size(close, config.TARGET_WEEKLY_RETURN_PCT)
                        if shares <= 0:
                            continue
                        in_pos = True
                        entry = close
                        hold = 0
                        entry_date = df.index[i]
                    continue

                hold += 1
                exit_now = indicators.is_exit_setup(window) or hold >= max_hold_days or i == (len(df) - 1)
                if exit_now:
                    ret = (close - entry) / entry
                    pnl = shares * (close - entry)
                    trades.append(
                        {
                            "symbol": symbol,
                            "entry_date": pd.to_datetime(entry_date),
                            "exit_date": pd.to_datetime(df.index[i]),
                            "return_pct": ret,
                            "dollar_pnl": pnl,
                        }
                    )
                    in_pos = False

        if not trades:
            return Result(params=params, score=-1e9, weekly_hit_rate=0.0, max_drawdown_pct=1.0, total_return_pct=0.0, total_dollar_pnl=0.0, win_rate=0.0, signals=0)

        tdf = pd.DataFrame(trades)
        signals = int(len(tdf))
        win_rate = float((tdf["return_pct"] > 0).mean() * 100.0)
        total_return_pct = float(tdf["return_pct"].sum() * 100.0)
        total_dollar_pnl = float(tdf["dollar_pnl"].sum())

        ex = pd.to_datetime(tdf["exit_date"]).dt.tz_localize(None)
        iso = ex.dt.isocalendar()
        week_key = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
        weekly = (
            tdf.assign(week=week_key)
            .groupby("week", sort=True)
            .agg(weekly_dollar_pnl=("dollar_pnl", "sum"))
            .reset_index()
        )

        target = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT
        weekly_hit_rate = float((weekly["weekly_dollar_pnl"] >= target).mean() * 100.0)
        equity = config.BASE_CAPITAL + weekly["weekly_dollar_pnl"].cumsum()
        peak = equity.cummax()
        dd = (equity - peak) / peak
        max_drawdown_pct = float(abs(dd.min())) if len(dd) else 0.0

        score = weekly_hit_rate * 1.9 + total_return_pct * 0.5 + win_rate * 0.1 - max_drawdown_pct * 100.0 * 2.3
        if signals < 40:
            score -= 12.0

        return Result(
            params=params,
            score=float(score),
            weekly_hit_rate=weekly_hit_rate,
            max_drawdown_pct=max_drawdown_pct,
            total_return_pct=total_return_pct,
            total_dollar_pnl=total_dollar_pnl,
            win_rate=win_rate,
            signals=signals,
        )
    finally:
        restore_params(prev)


def make_grid() -> List[Dict[str, object]]:
    values = {
        "ENTRY_RSI_MIN": [35.0, 38.0],
        "ENTRY_RSI_MAX": [52.0, 55.0],
        "ENTRY_RVOL_MIN": [0.95, 1.0, 1.1],
        "EXIT_RSI_MIN": [58.0, 60.0, 62.0],
        "EXIT_RVOL_MAX": [0.90, 0.95],
        "RSI_RECOVERY_DELTA_MIN": [0.0, 0.2],
        "REQUIRE_UPTREND": [True],
    }
    keys = list(values.keys())
    rows = []
    for combo in itertools.product(*(values[k] for k in keys)):
        p = dict(zip(keys, combo))
        if p["ENTRY_RSI_MIN"] >= p["ENTRY_RSI_MAX"]:
            continue
        rows.append(p)
    return rows


def to_dict(r: Result) -> Dict[str, object]:
    return {
        "params": r.params,
        "score": round(r.score, 4),
        "weekly_hit_rate": round(r.weekly_hit_rate, 4),
        "max_drawdown_pct": round(r.max_drawdown_pct, 6),
        "total_return_pct": round(r.total_return_pct, 4),
        "total_dollar_pnl": round(r.total_dollar_pnl, 4),
        "win_rate": round(r.win_rate, 4),
        "signals": r.signals,
    }


if __name__ == "__main__":
    data = fetch_data(days=365)
    grid = make_grid()
    results: List[Result] = []
    for i, params in enumerate(grid, start=1):
        results.append(evaluate(data, params))
        if i % 36 == 0:
            print(f"[STEP1] evaluated {i}/{len(grid)}")

    ranked = sorted(results, key=lambda x: x.score, reverse=True)
    best = ranked[0]

    payload = {
        "evaluated": len(grid),
        "best": to_dict(best),
        "top5": [to_dict(x) for x in ranked[:5]],
    }
    with open("optimizer_results_step1.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    print("[STEP1] Best:")
    print(json.dumps(to_dict(best), indent=2))
