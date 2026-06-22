import datetime as dt
import itertools
import json
import pandas as pd

import backtest
import config
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

START_CAPITAL = 1000.0

client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
start = dt.datetime.now() - dt.timedelta(days=365)

symbol_data = {}
for symbol in backtest.TARGET_WATCHLIST:
    try:
        req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=start)
        bars = client.get_stock_bars(req)
        if isinstance(bars.df.index, pd.MultiIndex) and 'symbol' in bars.df.index.names:
            if symbol not in bars.df.index.get_level_values('symbol').unique():
                continue
            df = bars.df.xs(symbol, level='symbol').copy()
        else:
            df = bars.df.copy()
        if df.empty:
            continue
        symbol_data[symbol] = indicators.calculate_technical_indicators(df)
    except Exception:
        pass


def evaluate(p):
    trades = []
    for symbol, df in symbol_data.items():
        if len(df) < 40:
            continue
        in_pos = False
        entry = 0.0
        shares = 0.0
        hold = 0
        peak = 0.0
        partial_done = False
        for i in range(30, len(df)):
            w = df.iloc[:i+1]
            row = df.iloc[i]
            close = float(row['close'])
            atr = float(row.get('atr', 0.0) or 0.0)
            rsi = float(row.get('rsi', 0.0) or 0.0)
            rvol = float(row.get('rvol', 0.0) or 0.0)
            ema20 = float(row.get('ema20', close) or close)
            ema50 = float(row.get('ema50', close) or close)
            regime = indicators.detect_market_regime(w)

            if not in_pos:
                if regime == 'bear':
                    continue
                if not (p['entry_rsi_min'] <= rsi <= p['entry_rsi_max'] and rvol >= p['entry_rvol_min'] and close >= ema50 and ema20 >= ema50):
                    continue
                base = backtest.calculate_position_size(close, config.TARGET_WEEKLY_RETURN_PCT)
                mult = 1.2 if (p['regime_size'] and regime == 'bull') else 1.0
                shares = max(1.0, round(base * mult, 4))
                in_pos = True
                entry = close
                hold = 0
                peak = close
                partial_done = False
                continue

            hold += 1
            peak = max(peak, close)
            ret = (close - entry) / entry

            if p['partial_runner'] and (not partial_done) and ret >= 0.05:
                sell_qty = max(1.0, round(shares * 0.5, 4))
                trades.append({'exit_date': pd.to_datetime(df.index[i]), 'return_pct': ret, 'dollar_pnl': sell_qty * (close-entry)})
                shares = max(0.0, shares - sell_qty)
                partial_done = True
                if shares <= 0:
                    in_pos = False
                continue

            trail_hit = False
            if p['dynamic_trail'] and ret >= 0.05:
                atr_floor = max(atr, close * config.MIN_ATR_PCT)
                trail = peak - atr_floor * 1.2
                trail_hit = close < trail

            exit_signal = (rsi > p['exit_rsi_min']) or (rvol < p['exit_rvol_max']) or (close < ema20 and rsi < 50)
            should_exit = trail_hit or exit_signal or hold >= p['max_hold_days'] or i == len(df)-1
            if should_exit and shares > 0:
                trades.append({'exit_date': pd.to_datetime(df.index[i]), 'return_pct': ret, 'dollar_pnl': shares * (close-entry)})
                in_pos = False

    if not trades:
        return {'signals': 0, 'end_value': START_CAPITAL, 'profit': 0.0, 'ret_pct': 0.0, 'win_rate': 0.0, 'weekly_hit': 0.0, 'max_dd': 0.0}

    df = pd.DataFrame(trades)
    df['exit_date'] = pd.to_datetime(df['exit_date']).dt.tz_localize(None)
    pnl = float(df['dollar_pnl'].sum())
    ret_pct = float(df['return_pct'].sum() * 100.0)
    win = float((df['return_pct'] > 0).mean() * 100.0)
    iso = df['exit_date'].dt.isocalendar()
    week = iso['year'].astype(str) + '-W' + iso['week'].astype(str).str.zfill(2)
    weekly = df.assign(week=week).groupby('week', sort=True).agg(weekly_dollar_pnl=('dollar_pnl','sum')).reset_index()
    target = START_CAPITAL * config.TARGET_WEEKLY_RETURN_PCT
    weekly_hit = float((weekly['weekly_dollar_pnl'] >= target).mean() * 100.0)
    equity = START_CAPITAL + weekly['weekly_dollar_pnl'].cumsum()
    peak = equity.cummax()
    dd = (equity - peak) / peak
    max_dd = float(abs(dd.min())) if len(dd) else 0.0
    return {'signals': int(len(df)), 'end_value': round(START_CAPITAL+pnl,2), 'profit': round(pnl,2), 'ret_pct': round(ret_pct,2), 'win_rate': round(win,2), 'weekly_hit': round(weekly_hit,2), 'max_dd': round(max_dd*100.0,2)}

# compact weekly-first grid (96 combinations)
grid = list(itertools.product(
    [36.0, 38.0],
    [50.0, 52.0],
    [0.90, 0.95],
    [54.0, 56.0],
    [0.90, 0.95],
    [3, 4],
    [False, True],
    [False, True],
    [False, True],
))

rows = []
for vals in grid:
    p = {
        'entry_rsi_min': vals[0], 'entry_rsi_max': vals[1], 'entry_rvol_min': vals[2],
        'exit_rsi_min': vals[3], 'exit_rvol_max': vals[4], 'max_hold_days': vals[5],
        'regime_size': vals[6], 'partial_runner': vals[7], 'dynamic_trail': vals[8],
    }
    if p['entry_rsi_min'] >= p['entry_rsi_max']:
        continue
    m = evaluate(p)
    score = (m['weekly_hit'] * 4.2) + (m['ret_pct'] * 0.15) - (m['max_dd'] * 1.8)
    if m['signals'] < 80:
        score -= 10
    rows.append({'params': p, 'metrics': m, 'score': round(score, 4)})

rows = sorted(rows, key=lambda x: x['score'], reverse=True)
out = {'evaluated': len(rows), 'best': rows[0], 'top5': rows[:5]}
print(json.dumps(out, indent=2))
