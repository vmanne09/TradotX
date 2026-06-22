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
class SweepResult:
    params: Dict[str, float]
    score: float
    signals: int
    win_rate: float
    total_return_pct: float
    total_dollar_pnl: float
    weekly_hit_rate: float
    max_drawdown_pct: float


def fetch_symbol_data(days: int = 365) -> Dict[str, pd.DataFrame]:
    client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    start = dt.datetime.now() - dt.timedelta(days=days)
    output: Dict[str, pd.DataFrame] = {}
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
            output[symbol] = indicators.calculate_technical_indicators(df)
        except Exception as exc:
            print(f"[OPT-FULL] Skipping {symbol}: {exc}")
    return output


def _set_params(params: Dict[str, float]) -> Dict[str, float]:
    keys = [
        "ENTRY_RSI_MIN",
        "ENTRY_RSI_MAX",
        "ENTRY_RVOL_MIN",
        "EXIT_RSI_MIN",
        "EXIT_RVOL_MAX",
        "WEEKLY_PROFIT_LOCK_MULTIPLIER",
        "MAX_WEEKLY_DRAWDOWN_PCT",
        "MAX_HOLD_DAYS",
    ]
    original = {k: getattr(config, k) for k in keys}
    for k, v in params.items():
        setattr(config, k, v)
    return original


def _restore_params(original: Dict[str, float]) -> None:
    for key, value in original.items():
        setattr(config, key, value)


def _simulate_opportunities(symbol_data: Dict[str, pd.DataFrame], max_hold_days: int) -> List[Dict[str, object]]:
    opportunities: List[Dict[str, object]] = []

    for symbol, df in symbol_data.items():
        if len(df) < 40:
            continue

        in_position = False
        entry_price = 0.0
        entry_date = None
        shares = 0
        hold_days = 0

        for i in range(30, len(df)):
            window = df.iloc[: i + 1]
            row = df.iloc[i]
            close = float(row["close"])
            regime = indicators.detect_market_regime(window)

            if not in_position:
                if regime == "bear" and not config.ALLOW_BEAR_ENTRIES:
                    continue
                if indicators.is_high_probability_setup(window, regime=regime, risk_mode="normal"):
                    shares = backtest.calculate_position_size(close, config.TARGET_WEEKLY_RETURN_PCT)
                    if shares <= 0:
                        continue
                    in_position = True
                    entry_price = close
                    entry_date = df.index[i]
                    hold_days = 0
                continue

            hold_days += 1
            should_exit = indicators.is_exit_setup(window, regime=regime, risk_mode="normal") or hold_days >= max_hold_days or i == (len(df) - 1)
            if should_exit:
                pnl = shares * (close - entry_price)
                ret_pct = (close - entry_price) / entry_price
                opportunities.append(
                    {
                        "symbol": symbol,
                        "entry_date": pd.to_datetime(entry_date),
                        "exit_date": pd.to_datetime(df.index[i]),
                        "dollar_pnl": pnl,
                        "return_pct": ret_pct,
                    }
                )
                in_position = False

    opportunities.sort(key=lambda x: x["exit_date"])
    return opportunities


def _apply_weekly_governor(opportunities: List[Dict[str, object]]) -> List[Dict[str, object]]:
    if not opportunities:
        return []

    target = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
    drawdown = config.BASE_CAPITAL * config.MAX_WEEKLY_DRAWDOWN_PCT

    selected: List[Dict[str, object]] = []
    current_week = None
    weekly_pnl = 0.0
    week_locked = False

    for trade in opportunities:
        exit_date = pd.to_datetime(trade["exit_date"]).tz_localize(None)
        iso = exit_date.isocalendar()
        week_key = f"{iso.year}-W{iso.week:02d}"

        if current_week != week_key:
            current_week = week_key
            weekly_pnl = 0.0
            week_locked = False

        if week_locked:
            continue

        selected.append(trade)
        weekly_pnl += float(trade["dollar_pnl"])

        if config.BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK and weekly_pnl >= target:
            week_locked = True
        if config.BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN and weekly_pnl <= -drawdown:
            week_locked = True

    return selected


def evaluate(symbol_data: Dict[str, pd.DataFrame], params: Dict[str, float]) -> SweepResult:
    original = _set_params(params)
    try:
        opportunities = _simulate_opportunities(symbol_data, max_hold_days=int(config.MAX_HOLD_DAYS))
        trades = _apply_weekly_governor(opportunities)

        if not trades:
            return SweepResult(params=params, score=-1e9, signals=0, win_rate=0.0, total_return_pct=0.0, total_dollar_pnl=0.0, weekly_hit_rate=0.0, max_drawdown_pct=1.0)

        df = pd.DataFrame(trades)
        signals = int(len(df))
        win_rate = float((df["return_pct"] > 0).mean() * 100.0)
        total_return_pct = float(df["return_pct"].sum() * 100.0)
        total_dollar_pnl = float(df["dollar_pnl"].sum())

        ex = pd.to_datetime(df["exit_date"]).dt.tz_localize(None)
        iso = ex.dt.isocalendar()
        week_key = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
        weekly = df.assign(week=week_key).groupby("week", sort=True).agg(weekly_dollar_pnl=("dollar_pnl", "sum")).reset_index()

        weekly_target = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT
        weekly_hit_rate = float((weekly["weekly_dollar_pnl"] >= weekly_target).mean() * 100.0)

        equity = config.BASE_CAPITAL + weekly["weekly_dollar_pnl"].cumsum()
        peak = equity.cummax()
        dd = (equity - peak) / peak
        max_drawdown_pct = float(abs(dd.min())) if len(dd) else 0.0

        # Score prioritizes weekly hit-rate + stability while keeping returns positive.
        score = (
            weekly_hit_rate * 2.1
            + total_return_pct * 0.45
            + win_rate * 0.1
            - max_drawdown_pct * 100.0 * 2.5
        )
        if signals < 50:
            score -= 20.0

        return SweepResult(
            params=params,
            score=float(score),
            signals=signals,
            win_rate=win_rate,
            total_return_pct=total_return_pct,
            total_dollar_pnl=total_dollar_pnl,
            weekly_hit_rate=weekly_hit_rate,
            max_drawdown_pct=max_drawdown_pct,
        )
    finally:
        _restore_params(original)


def generate_grid() -> List[Dict[str, float]]:
    values = {
        "ENTRY_RSI_MIN": [36.0, 38.0],
        "ENTRY_RSI_MAX": [52.0, 55.0],
        "ENTRY_RVOL_MIN": [0.90, 0.95],
        "EXIT_RSI_MIN": [56.0, 58.0],
        "EXIT_RVOL_MAX": [0.90, 0.95],
        "WEEKLY_PROFIT_LOCK_MULTIPLIER": [0.90, 1.00],
        "MAX_WEEKLY_DRAWDOWN_PCT": [0.02, 0.03],
        "MAX_HOLD_DAYS": [3, 5],
    }
    keys = list(values.keys())
    grid: List[Dict[str, float]] = []
    for combo in itertools.product(*(values[k] for k in keys)):
        p = dict(zip(keys, combo))
        if p["ENTRY_RSI_MIN"] >= p["ENTRY_RSI_MAX"]:
            continue
        grid.append(p)
    return grid


def to_dict(item: SweepResult) -> Dict[str, object]:
    return {
        "params": item.params,
        "score": round(item.score, 4),
        "signals": item.signals,
        "win_rate": round(item.win_rate, 4),
        "total_return_pct": round(item.total_return_pct, 4),
        "total_dollar_pnl": round(item.total_dollar_pnl, 4),
        "weekly_hit_rate": round(item.weekly_hit_rate, 4),
        "max_drawdown_pct": round(item.max_drawdown_pct, 6),
    }


def run(days: int = 365, top_n: int = 10):
    symbol_data = fetch_symbol_data(days=days)
    grid = generate_grid()

    results: List[SweepResult] = []
    for idx, params in enumerate(grid, start=1):
        results.append(evaluate(symbol_data, params))
        if idx % 64 == 0:
            print(f"[OPT-FULL] Evaluated {idx}/{len(grid)} combinations...")

    ranked = sorted(results, key=lambda x: x.score, reverse=True)
    best = ranked[0]

    payload = {
        "evaluated": len(grid),
        "best": to_dict(best),
        "top": [to_dict(x) for x in ranked[:top_n]],
    }

    with open("optimizer_results_full.json", "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    run(days=365, top_n=10)
