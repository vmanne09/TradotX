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
    """Run a strategy-faithful simulation with regime-aware entries, signal exits, and weekly governor effects."""
    data_client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    lookback = dt.datetime.now() - dt.timedelta(days=days)

    opportunities: List[Dict[str, object]] = []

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

            in_position = False
            entry_price = 0.0
            entry_date = None
            shares = 0
            hold_days = 0

            for i in range(30, len(df)):
                window = df.iloc[: i + 1].copy()
                close = float(df.iloc[i]['close'])
                regime = indicators.detect_market_regime(window)

                if not in_position:
                    if regime == 'bear' and not config.ALLOW_BEAR_ENTRIES:
                        continue
                    if not indicators.is_high_probability_setup(window, regime=regime, risk_mode='normal'):
                        continue

                    shares = calculate_position_size(close, config.TARGET_WEEKLY_RETURN_PCT)
                    if shares <= 0:
                        continue

                    in_position = True
                    entry_price = close
                    entry_date = pd.to_datetime(df.index[i])
                    hold_days = 0
                    continue

                hold_days += 1
                should_exit = (
                    indicators.is_exit_setup(window, regime=regime, risk_mode='normal')
                    or hold_days >= int(config.MAX_HOLD_DAYS)
                    or i == (len(df) - 1)
                )
                if not should_exit:
                    continue

                exit_price = close
                return_pct = (exit_price - entry_price) / entry_price
                dollar_pnl = shares * (exit_price - entry_price)

                opportunities.append({
                    'symbol': symbol,
                    'entry_date': entry_date,
                    'exit_date': pd.to_datetime(df.index[i]),
                    'entry_price': entry_price,
                    'exit_price': exit_price,
                    'return_pct': return_pct,
                    'shares': shares,
                    'dollar_pnl': dollar_pnl,
                })
                in_position = False

        except Exception as exc:
            print(f"[BACKTEST] Skipping {symbol}: {exc}")

    if not opportunities:
        return {
            'signals': 0,
            'total_return_pct': 0.0,
            'total_dollar_pnl': 0.0,
            'win_rate': 0.0,
            'avg_return_pct': 0.0,
            'best_trade': None,
            'worst_trade': None,
            'weekly_totals': [],
            'weekly_hit_rate': 0.0,
            'max_drawdown_pct': 0.0,
        }

    opportunities = sorted(opportunities, key=lambda x: x['exit_date'])

    selected: List[Dict[str, object]] = []
    weekly_target = BASE_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
    weekly_drawdown_cap = BASE_CAPITAL * config.MAX_WEEKLY_DRAWDOWN_PCT
    week_key = None
    week_pnl = 0.0
    week_locked = False

    for trade in opportunities:
        exit_dt = pd.to_datetime(trade['exit_date']).tz_localize(None)
        iso = exit_dt.isocalendar()
        current_week_key = f"{iso.year}-W{iso.week:02d}"
        if current_week_key != week_key:
            week_key = current_week_key
            week_pnl = 0.0
            week_locked = False

        if week_locked:
            continue

        selected.append(trade)
        week_pnl += float(trade['dollar_pnl'])

        if config.BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK and week_pnl >= weekly_target:
            week_locked = True
        if config.BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN and week_pnl <= -weekly_drawdown_cap:
            week_locked = True

    if not selected:
        return {
            'signals': 0,
            'total_return_pct': 0.0,
            'total_dollar_pnl': 0.0,
            'win_rate': 0.0,
            'avg_return_pct': 0.0,
            'best_trade': None,
            'worst_trade': None,
            'weekly_totals': [],
            'weekly_hit_rate': 0.0,
            'max_drawdown_pct': 0.0,
        }

    df_results = pd.DataFrame(selected)
    df_results['entry_date'] = pd.to_datetime(df_results['entry_date'])
    df_results['exit_date'] = pd.to_datetime(df_results['exit_date'])

    total_return_pct = float(df_results['return_pct'].sum() * 100.0)
    total_dollar_pnl = float(df_results['dollar_pnl'].sum())
    avg_return_pct = float(df_results['return_pct'].mean() * 100.0)
    win_rate = float((df_results['return_pct'] > 0).mean() * 100.0)
    best_trade = df_results.loc[df_results['return_pct'].idxmax()].to_dict()
    worst_trade = df_results.loc[df_results['return_pct'].idxmin()].to_dict()

    exit_naive = pd.to_datetime(df_results['exit_date']).dt.tz_localize(None)
    iso = exit_naive.dt.isocalendar()
    week_labels = iso['year'].astype(str) + '-W' + iso['week'].astype(str).str.zfill(2)

    weekly = (
        df_results.assign(week=week_labels)
        .groupby('week', sort=True)
        .agg(
            weekly_return_pct=('return_pct', 'sum'),
            weekly_dollar_pnl=('dollar_pnl', 'sum'),
            trades=('symbol', 'count')
        )
        .reset_index()
        .rename(columns={'week': 'week_label'})
    )

    weekly_hit_rate = float((weekly['weekly_dollar_pnl'] >= TARGET_WEEKLY_PNL).mean() * 100.0)
    equity_curve = BASE_CAPITAL + weekly['weekly_dollar_pnl'].cumsum()
    running_peak = equity_curve.cummax()
    drawdowns = (equity_curve - running_peak) / running_peak
    max_drawdown_pct = float(abs(drawdowns.min())) if len(drawdowns) else 0.0

    weekly_summary = build_weekly_target_summary(weekly.tail(5), target_weekly_pnl=TARGET_WEEKLY_PNL)

    return {
        'signals': int(len(df_results)),
        'total_return_pct': total_return_pct,
        'total_dollar_pnl': total_dollar_pnl,
        'win_rate': win_rate,
        'avg_return_pct': avg_return_pct,
        'best_trade': best_trade,
        'worst_trade': worst_trade,
        'weekly_totals': weekly_summary,
        'weekly_hit_rate': weekly_hit_rate,
        'max_drawdown_pct': max_drawdown_pct,
    }


if __name__ == "__main__":
    summary = run_backtest(365)
    print("[BACKTEST SUMMARY]")
    print(f"Base capital: ${BASE_CAPITAL:,.2f}")
    print(f"Weekly target: ${TARGET_WEEKLY_PNL:,.2f} ({config.TARGET_WEEKLY_RETURN_PCT * 100:.1f}% of capital)")
    print(f"Signals detected: {summary['signals']}")
    print(f"Total return across simulated trades: {summary['total_return_pct']:.2f}%")
    print(f"Total simulated dollar P&L: ${summary['total_dollar_pnl']:.2f}")
    print(f"Average trade return: {summary['avg_return_pct']:.2f}%")
    print(f"Win rate: {summary['win_rate']:.2f}%")
    print(f"Weekly target hit rate: {summary.get('weekly_hit_rate', 0.0):.2f}%")
    print(f"Max drawdown: {summary.get('max_drawdown_pct', 0.0) * 100:.2f}%")
    print("Weekly totals (last 5 weeks):")
    for row in summary.get('weekly_totals', []):
        status = "PASS" if row['weekly_target_met'] else "FAIL"
        gap = row['weekly_target_gap']
        print(f"  {row['week_label']}: {row['weekly_return_pct'] * 100:.2f}%  |  ${row['weekly_dollar_pnl']:.2f} P&L  |  {row['trades']} trade(s)  |  Target {status} (need +${gap:.2f})")
    print("Best trade:", summary['best_trade'])
    print("Worst trade:", summary['worst_trade'])