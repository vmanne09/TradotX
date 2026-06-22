import datetime as dt
import itertools
import json
from dataclasses import dataclass
from typing import Dict, List, Tuple

import pandas as pd

import backtest
import config
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame


@dataclass
class SweepResult:
    params: Dict[str, object]
    score: float
    signals: int
    win_rate: float
    total_return_pct: float
    total_dollar_pnl: float
    weekly_hit_rate: float
    weeks_count: int
    avg_weekly_pnl: float
    worst_weekly_pnl: float
    max_drawdown_pct: float


def fetch_symbol_data(days: int = 365) -> Dict[str, pd.DataFrame]:
    data_client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    lookback = dt.datetime.now() - dt.timedelta(days=days)
    output: Dict[str, pd.DataFrame] = {}

    for symbol in backtest.TARGET_WATCHLIST:
        try:
            bars_request = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=lookback)
            bars = data_client.get_stock_bars(bars_request)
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
            print(f"[OPTIMIZER] Skipping {symbol}: {exc}")

    return output


def apply_params(params: Dict[str, object]) -> Dict[str, object]:
    original = {
        "ENTRY_RSI_MIN": config.ENTRY_RSI_MIN,
        "ENTRY_RSI_MAX": config.ENTRY_RSI_MAX,
        "ENTRY_RVOL_MIN": config.ENTRY_RVOL_MIN,
        "EXIT_RSI_MIN": config.EXIT_RSI_MIN,
        "EXIT_RVOL_MAX": config.EXIT_RVOL_MAX,
        "RSI_RECOVERY_DELTA_MIN": config.RSI_RECOVERY_DELTA_MIN,
        "REQUIRE_UPTREND": config.REQUIRE_UPTREND,
    }
    for key, value in params.items():
        setattr(config, key, value)
    return original


def restore_params(original: Dict[str, object]) -> None:
    for key, value in original.items():
        setattr(config, key, value)


def simulate_with_params(symbol_data: Dict[str, pd.DataFrame], params: Dict[str, object], max_hold_days: int = 5) -> SweepResult:
    original = apply_params(params)
    try:
        trades: List[Dict[str, object]] = []

        for symbol, df in symbol_data.items():
            if len(df) < 40:
                continue

            in_position = False
            entry_price = 0.0
            entry_date = None
            shares = 0
            hold_days = 0

            for i in range(30, len(df)):
                row = df.iloc[i]
                window = df.iloc[: i + 1]

                if not in_position:
                    if indicators.is_high_probability_setup(window):
                        price = float(row["close"])
                        shares = backtest.calculate_position_size(price, config.TARGET_WEEKLY_RETURN_PCT)
                        if shares <= 0:
                            continue
                        in_position = True
                        entry_price = price
                        entry_date = df.index[i]
                        hold_days = 0
                    continue

                hold_days += 1
                should_exit = indicators.is_exit_setup(window) or hold_days >= max_hold_days or i == (len(df) - 1)
                if should_exit:
                    exit_price = float(row["close"])
                    ret_pct = (exit_price - entry_price) / entry_price
                    pnl = shares * (exit_price - entry_price)
                    trades.append(
                        {
                            "symbol": symbol,
                            "entry_date": pd.to_datetime(entry_date),
                            "exit_date": pd.to_datetime(df.index[i]),
                            "return_pct": ret_pct,
                            "dollar_pnl": pnl,
                        }
                    )
                    in_position = False

        if not trades:
            return SweepResult(
                params=params,
                score=-1e9,
                signals=0,
                win_rate=0.0,
                total_return_pct=0.0,
                total_dollar_pnl=0.0,
                weekly_hit_rate=0.0,
                weeks_count=0,
                avg_weekly_pnl=0.0,
                worst_weekly_pnl=0.0,
                max_drawdown_pct=1.0,
            )

        df_trades = pd.DataFrame(trades)
        signals = int(len(df_trades))
        win_rate = float((df_trades["return_pct"] > 0).mean() * 100.0)
        total_return_pct = float(df_trades["return_pct"].sum() * 100.0)
        total_dollar_pnl = float(df_trades["dollar_pnl"].sum())

        exit_date_naive = pd.to_datetime(df_trades["exit_date"]).dt.tz_localize(None)
        iso = exit_date_naive.dt.isocalendar()
        week_key = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
        weekly = (
            df_trades.assign(week=week_key)
            .groupby("week", sort=True)
            .agg(weekly_dollar_pnl=("dollar_pnl", "sum"))
            .reset_index()
        )

        target_weekly_pnl = config.BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT
        weeks_count = int(len(weekly))
        weekly_hit_rate = float((weekly["weekly_dollar_pnl"] >= target_weekly_pnl).mean() * 100.0) if weeks_count else 0.0
        avg_weekly_pnl = float(weekly["weekly_dollar_pnl"].mean()) if weeks_count else 0.0
        worst_weekly_pnl = float(weekly["weekly_dollar_pnl"].min()) if weeks_count else 0.0

        equity_curve = config.BASE_CAPITAL + weekly["weekly_dollar_pnl"].cumsum()
        running_peak = equity_curve.cummax()
        drawdowns = (equity_curve - running_peak) / running_peak
        max_drawdown_pct = float(abs(drawdowns.min())) if len(drawdowns) else 0.0

        penalty_low_signals = 15.0 if signals < 40 else 0.0
        score = (
            weekly_hit_rate * 1.8
            + total_return_pct * 0.5
            + win_rate * 0.1
            - max_drawdown_pct * 100.0 * 2.2
            - penalty_low_signals
        )

        return SweepResult(
            params=params,
            score=float(score),
            signals=signals,
            win_rate=win_rate,
            total_return_pct=total_return_pct,
            total_dollar_pnl=total_dollar_pnl,
            weekly_hit_rate=weekly_hit_rate,
            weeks_count=weeks_count,
            avg_weekly_pnl=avg_weekly_pnl,
            worst_weekly_pnl=worst_weekly_pnl,
            max_drawdown_pct=max_drawdown_pct,
        )
    finally:
        restore_params(original)


def generate_grid() -> List[Dict[str, object]]:
    values = {
        "ENTRY_RSI_MIN": [35.0, 38.0],
        "ENTRY_RSI_MAX": [50.0, 52.0, 55.0],
        "ENTRY_RVOL_MIN": [0.95, 1.0, 1.1],
        "EXIT_RSI_MIN": [58.0, 60.0, 62.0],
        "EXIT_RVOL_MAX": [0.90, 0.95],
        "RSI_RECOVERY_DELTA_MIN": [0.0, 0.2],
        "REQUIRE_UPTREND": [True, False],
    }
    keys = list(values.keys())
    all_sets = []
    for combo in itertools.product(*(values[k] for k in keys)):
        params = dict(zip(keys, combo))
        if params["ENTRY_RSI_MIN"] >= params["ENTRY_RSI_MAX"]:
            continue
        all_sets.append(params)
    return all_sets


def as_serializable(result: SweepResult) -> Dict[str, object]:
    return {
        "params": result.params,
        "score": round(result.score, 4),
        "signals": result.signals,
        "win_rate": round(result.win_rate, 4),
        "total_return_pct": round(result.total_return_pct, 4),
        "total_dollar_pnl": round(result.total_dollar_pnl, 4),
        "weekly_hit_rate": round(result.weekly_hit_rate, 4),
        "weeks_count": result.weeks_count,
        "avg_weekly_pnl": round(result.avg_weekly_pnl, 4),
        "worst_weekly_pnl": round(result.worst_weekly_pnl, 4),
        "max_drawdown_pct": round(result.max_drawdown_pct, 6),
    }


def run_sweep(days: int = 365, top_n: int = 10) -> Tuple[SweepResult, List[SweepResult]]:
    symbol_data = fetch_symbol_data(days=days)
    grid = generate_grid()

    results: List[SweepResult] = []
    for idx, params in enumerate(grid, start=1):
        result = simulate_with_params(symbol_data, params)
        results.append(result)
        if idx % 50 == 0:
            print(f"[OPTIMIZER] Evaluated {idx}/{len(grid)} combinations...")

    ranked = sorted(results, key=lambda r: r.score, reverse=True)
    best = ranked[0]

    payload = {
        "evaluated": len(grid),
        "best": as_serializable(best),
        "top": [as_serializable(r) for r in ranked[:top_n]],
    }
    with open("optimizer_results.json", "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    return best, ranked[:top_n]


if __name__ == "__main__":
    best_result, top_results = run_sweep(days=365, top_n=10)
    print("[OPTIMIZER] Best parameter set:")
    print(json.dumps(as_serializable(best_result), indent=2))
