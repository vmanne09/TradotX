import datetime as dt
from typing import Dict, List

import pandas as pd

import config
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

TARGET_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMD", "AVGO", "INTC", "QCOM", "CSCO", "ORCL", "IBM",
    "ACN", "ADBE", "CRM", "TXN", "MA", "V", "PYPL", "NOW", "MU", "NFLX",
    "XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "KMI", "PXD",
    "JNJ", "UNH", "PFE", "MRK", "LLY", "ABBV", "TMO", "DHR", "BMY", "CVS"
]
BASE_CAPITAL = config.BASE_CAPITAL
TARGET_WEEKLY_PNL = BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT


def calculate_position_size(entry_price: float, expected_return_pct: float, target_weekly_pnl: float = TARGET_WEEKLY_PNL) -> int:
    """Size a trade so its expected profit targets 5% of the capital base for a recurring weekly goal."""
    if entry_price <= 0 or expected_return_pct <= 0:
        return 0
    expected_profit_per_share = entry_price * expected_return_pct
    if expected_profit_per_share <= 0:
        return 0
    return max(1, int(target_weekly_pnl / expected_profit_per_share))


def build_weekly_target_summary(weekly_df: pd.DataFrame, target_weekly_pnl: float = TARGET_WEEKLY_PNL) -> List[Dict[str, object]]:
    """Add weekly target compliance to the backtest summary."""
    weekly_df = weekly_df.copy()
    weekly_df['weekly_target_met'] = weekly_df['weekly_dollar_pnl'] >= target_weekly_pnl
    weekly_df['weekly_target_gap'] = (target_weekly_pnl - weekly_df['weekly_dollar_pnl']).clip(lower=0)
    return weekly_df.to_dict('records')


def run_backtest(days: int = 45) -> Dict[str, object]:
    """Run a simple historical simulation on the last N market days using the same indicators as the live engine."""
    data_client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    lookback = dt.datetime.now() - dt.timedelta(days=days)

    all_results: List[Dict[str, float]] = []
    signal_count = 0

    for symbol in TARGET_WATCHLIST:
        try:
            bars_request = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=lookback)
            bars = data_client.get_stock_bars(bars_request)

            if isinstance(bars.df.index, pd.MultiIndex) and 'symbol' in bars.df.index.names:
                if symbol not in bars.df.index.get_level_values('symbol').unique():
                    continue
                df = bars.df.xs(symbol, level='symbol').copy()
            else:
                df = bars.df.copy()

            if df.empty:
                continue
            df = indicators.calculate_technical_indicators(df)

            for i in range(19, len(df) - 1):
                window = df.iloc[: i + 1].copy()
                if not indicators.is_high_probability_setup(window):
                    continue

                entry_price = float(df.iloc[i]['close'])
                exit_price = float(df.iloc[i + 1]['close'])
                return_pct = (exit_price - entry_price) / entry_price
                
                # FIXED: Instead of passing max(return_pct, 0.0) which drops losing trades entirely,
                # we size using a realistic target expectation factor (e.g., 5%) to map potential trade sizing.
                shares = calculate_position_size(entry_price, config.TARGET_WEEKLY_RETURN_PCT)
                dollar_pnl = shares * (exit_price - entry_price)

                if shares <= 0:
                    continue

                all_results.append({
                    "symbol": symbol,
                    "entry_date": str(df.index[i].date()),
                    "exit_date": str(df.index[i + 1].date()),
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "return_pct": return_pct,
                    "shares": shares,
                    "dollar_pnl": dollar_pnl,
                })
                signal_count += 1

        except Exception as exc:
            print(f"[BACKTEST] Skipping {symbol}: {exc}")

    if not all_results:
        return {"signals": 0, "total_return_pct": 0.0, "win_rate": 0.0, "avg_return_pct": 0.0, "best_trade": None, "worst_trade": None}

    df_results = pd.DataFrame(all_results)
    df_results['entry_date'] = pd.to_datetime(df_results['entry_date'])
    df_results['exit_date'] = pd.to_datetime(df_results['exit_date'])

    total_return_pct = float(df_results['return_pct'].sum() * 100.0)
    total_dollar_pnl = float(df_results['dollar_pnl'].sum())
    avg_return_pct = float(df_results['return_pct'].mean() * 100.0)
    win_rate = float((df_results['return_pct'] > 0).mean() * 100.0)
    best_trade = df_results.loc[df_results['return_pct'].idxmax()].to_dict()
    worst_trade = df_results.loc[df_results['return_pct'].idxmin()].to_dict()

    weekly = (
        df_results.assign(week=df_results['exit_date'].dt.to_period('W-MON').astype(str))
        .groupby('week', sort=True)
        .agg(
            weekly_return_pct=('return_pct', 'sum'),
            weekly_dollar_pnl=('dollar_pnl', 'sum'),
            trades=('symbol', 'count')
        )
        .reset_index()
        .rename(columns={'week': 'week_label'})
        .tail(5)
    )
    weekly_summary = build_weekly_target_summary(weekly, target_weekly_pnl=TARGET_WEEKLY_PNL)

    return {
        "signals": int(signal_count),
        "total_return_pct": total_return_pct,
        "total_dollar_pnl": total_dollar_pnl,
        "win_rate": win_rate,
        "avg_return_pct": avg_return_pct,
        "best_trade": best_trade,
        "worst_trade": worst_trade,
        "weekly_totals": weekly_summary,
    }


if __name__ == "__main__":
    summary = run_backtest(45)
    print("[BACKTEST SUMMARY]")
    print(f"Base capital: ${BASE_CAPITAL:,.2f}")
    print(f"Weekly target: ${TARGET_WEEKLY_PNL:,.2f} ({config.TARGET_WEEKLY_RETURN_PCT * 100:.1f}% of capital)")
    print(f"Signals detected: {summary['signals']}")
    print(f"Total return across simulated trades: {summary['total_return_pct']:.2f}%")
    print(f"Total simulated dollar P&L: ${summary['total_dollar_pnl']:.2f}")
    print(f"Average trade return: {summary['avg_return_pct']:.2f}%")
    print(f"Win rate: {summary['win_rate']:.2f}%")
    print("Weekly totals (last 5 weeks):")
    for row in summary.get('weekly_totals', []):
        status = "PASS" if row['weekly_target_met'] else "FAIL"
        gap = row['weekly_target_gap']
        print(f"  {row['week_label']}: {row['weekly_return_pct'] * 100:.2f}%  |  ${row['weekly_dollar_pnl']:.2f} P&L  |  {row['trades']} trade(s)  |  Target {status} (need +${gap:.2f})")
    print("Best trade:", summary['best_trade'])
    print("Worst trade:", summary['worst_trade'])