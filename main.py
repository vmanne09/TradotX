import sqlite3
import time
import datetime as dt
from datetime import datetime

import pandas as pd

import broker
import config
import database
import engine
import indicators
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

# 1. System Authority Ingestion Matrix
ALPACA_API_KEY = config.API_KEY
ALPACA_SECRET_KEY = config.SECRET_KEY

trading_broker = broker.create_broker(ALPACA_API_KEY, ALPACA_SECRET_KEY)
data_client = StockHistoricalDataClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)

TARGET_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMD", "AVGO", "INTC", "QCOM", "CSCO", "ORCL", "IBM",
    "ACN", "ADBE", "CRM", "TXN", "MA", "V", "PYPL", "NOW", "MU", "NFLX",
    "XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "KMI", "PXD",
    "JNJ", "UNH", "PFE", "MRK", "LLY", "ABBV", "TMO", "DHR", "BMY", "CVS"
]
DB_NAME = database.DB_NAME

WEEKLY_STATE = {
    "week_key": None,
    "start_equity": None,
}

POSITION_STATE = {}

def log_bot_activity(message_text):
    safe_text = ''.join(ch for ch in message_text if ord(ch) < 128)
    conn = sqlite3.connect(DB_NAME, timeout=30)
    try:
        cur = conn.cursor()
        t_stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("INSERT INTO bot_logs (timestamp, message) VALUES (?, ?)", (t_stamp, safe_text))
        cur.execute("DELETE FROM bot_logs WHERE id NOT IN (SELECT id FROM bot_logs ORDER BY id DESC LIMIT 50)")
        conn.commit()
    finally:
        conn.close()
    print(f"[Dashboard Sync Log] {safe_text}")


def get_open_position_qty_map():
    qty_map = {}
    try:
        positions = trading_broker.get_all_positions()
        for pos in positions:
            symbol = str(getattr(pos, 'symbol', '')).upper()
            qty = abs(float(getattr(pos, 'qty', 0) or 0))
            if symbol and qty > 0:
                avg_entry = float(getattr(pos, 'avg_entry_price', 0) or 0)
                qty_map[symbol] = {"qty": qty, "avg_entry": avg_entry}
    except Exception as exc:
        log_bot_activity(f"⚠️ Could not refresh open positions snapshot: {exc}")
    return qty_map


def _current_week_key(now_dt: datetime) -> str:
    year, week_num, _ = now_dt.isocalendar()
    return f"{year}-W{week_num:02d}"


def evaluate_weekly_governor(account_info):
    """Return (allow_new_entries, reason_text, risk_mode) based on weekly P&L guardrails."""
    if not config.ENABLE_WEEKLY_GOVERNOR:
        return True, "weekly-governor-disabled", "normal"

    now = datetime.now()
    week_key = _current_week_key(now)
    equity = float(getattr(account_info, "equity", config.BASE_CAPITAL) or config.BASE_CAPITAL)

    if WEEKLY_STATE["week_key"] != week_key or WEEKLY_STATE["start_equity"] is None:
        WEEKLY_STATE["week_key"] = week_key
        WEEKLY_STATE["start_equity"] = equity
        return True, "weekly-reset", "normal"

    start_equity = float(WEEKLY_STATE["start_equity"] or equity)
    weekly_pnl = equity - start_equity

    capital_reference = equity if config.COMPOUND_WITH_EQUITY else config.BASE_CAPITAL
    target_weekly_pnl = capital_reference * config.TARGET_WEEKLY_RETURN_PCT * config.WEEKLY_PROFIT_LOCK_MULTIPLIER
    max_weekly_drawdown = capital_reference * config.MAX_WEEKLY_DRAWDOWN_PCT

    if config.BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK and weekly_pnl >= target_weekly_pnl:
        return False, f"weekly-profit-lock active (+${weekly_pnl:,.2f})", "locked"

    if config.BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN and weekly_pnl <= -max_weekly_drawdown:
        return False, f"weekly-drawdown-brake active (${weekly_pnl:,.2f})", "locked"

    defensive_trigger = -target_weekly_pnl * config.DEFENSIVE_MODE_TRIGGER_PCT
    if weekly_pnl <= defensive_trigger:
        return True, f"defensive-mode active (${weekly_pnl:,.2f})", "defensive"

    return True, "within-weekly-risk-band", "normal"

def run_trading_strategy_cycle():
    timestamp_now = datetime.now().strftime('%H:%M:%S')
    log_bot_activity(f"🔄 Strategy Evaluation Pulse Started across {len(TARGET_WATCHLIST)} target tickers.")

    conn = sqlite3.connect(DB_NAME, timeout=30)
    try:
        cur = conn.cursor()
        open_position_qty_map = get_open_position_qty_map()
        pending_exit_symbols = trading_broker.get_open_exit_order_symbols()
        open_position_count = len(open_position_qty_map)
        account_info = trading_broker.get_account()
        market_clock = trading_broker.get_clock()
        can_open_entries, weekly_guard_reason, risk_mode = evaluate_weekly_governor(account_info)

        lookback = datetime.now() - dt.timedelta(days=120)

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

                current_price = float(df.iloc[-1]['close'])
                atr = float(df.iloc[-1].get('atr', 0.0) or 0.0)

                cur.execute("""
                    INSERT INTO live_prices (symbol, price, last_update)
                    VALUES (?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, last_update=excluded.last_update
                """, (symbol, current_price, timestamp_now))
                conn.commit()

                position_info = open_position_qty_map.get(symbol, {"qty": 0.0, "avg_entry": 0.0})
                held_qty = float(position_info.get("qty", 0.0) or 0.0)
                avg_entry = float(position_info.get("avg_entry", 0.0) or 0.0)
                symbol_regime = indicators.detect_market_regime(df)
                if held_qty > 0:
                    if symbol in pending_exit_symbols:
                        log_bot_activity(f"⏳ Exit already pending for {symbol}; skipping duplicate sell submission this cycle.")
                        continue

                    state = POSITION_STATE.setdefault(symbol, {"entry_time": datetime.now(), "breakeven_armed": False})
                    if "entry_time" not in state or not isinstance(state.get("entry_time"), datetime):
                        state["entry_time"] = datetime.now()
                    if "breakeven_armed" not in state:
                        state["breakeven_armed"] = False

                    peak_price = max(float(state.get("peak_price", current_price) or current_price), current_price)
                    state["peak_price"] = peak_price

                    breakeven_trigger_price = avg_entry * (1.0 + float(config.EXIT_BREAKEVEN_TRIGGER_PCT))
                    initial_stop_price = avg_entry * (1.0 - float(config.EXIT_INITIAL_STOP_PCT))
                    if peak_price >= breakeven_trigger_price:
                        state["breakeven_armed"] = True

                    if current_price <= initial_stop_price:
                        if not engine.can_execute_exit_order(account_info, market_clock):
                            log_bot_activity(f"🛑 Initial stop exit blocked for {symbol} at ${current_price:,.2f}.")
                            continue

                        if not config.ENABLE_LIVE_TRADING:
                            log_bot_activity(f"🧪 Paper-safe mode active. Initial stop exit queued for {symbol}, but live order routing is disabled.")
                            continue

                        exit_order = trading_broker.submit_exit_order(symbol, held_qty)
                        pending_exit_symbols.add(symbol)
                        open_position_qty_map[symbol] = {"qty": 0.0, "avg_entry": 0.0}
                        POSITION_STATE.pop(symbol, None)
                        open_position_count = max(0, open_position_count - 1)
                        log_bot_activity(
                            f"🛡️ INITIAL STOP: {symbol} sold {held_qty:g} shares at ${current_price:,.2f} | order_id={getattr(exit_order, 'id', 'N/A')}"
                        )
                        continue

                    if state.get("breakeven_armed", False) and current_price <= avg_entry:
                        if not engine.can_execute_exit_order(account_info, market_clock):
                            log_bot_activity(f"🛑 Breakeven exit blocked for {symbol} at ${current_price:,.2f}.")
                            continue

                        if not config.ENABLE_LIVE_TRADING:
                            log_bot_activity(f"🧪 Paper-safe mode active. Breakeven exit queued for {symbol}, but live order routing is disabled.")
                            continue

                        exit_order = trading_broker.submit_exit_order(symbol, held_qty)
                        pending_exit_symbols.add(symbol)
                        open_position_qty_map[symbol] = {"qty": 0.0, "avg_entry": 0.0}
                        POSITION_STATE.pop(symbol, None)
                        open_position_count = max(0, open_position_count - 1)
                        log_bot_activity(
                            f"🎯 BREAKEVEN EXIT: {symbol} sold {held_qty:g} shares at ${current_price:,.2f} after +{float(config.EXIT_BREAKEVEN_TRIGGER_PCT) * 100:.0f}% trigger | order_id={getattr(exit_order, 'id', 'N/A')}"
                        )
                        continue

                    held_minutes = (datetime.now() - state["entry_time"]).total_seconds() / 60.0
                    max_hold_minutes = float(config.MAX_HOLD_DAYS) * 24.0 * 60.0
                    force_exit_by_time = held_minutes >= max_hold_minutes

                    if force_exit_by_time and (current_price < avg_entry or indicators.is_exit_setup(df, regime=symbol_regime, risk_mode=risk_mode)):
                        if not engine.can_execute_exit_order(account_info, market_clock):
                            log_bot_activity(f"🛑 Hard-stop exit blocked for {symbol} at ${current_price:,.2f}.")
                            continue

                        if not config.ENABLE_LIVE_TRADING:
                            log_bot_activity(f"🧪 Paper-safe mode active. Hard-stop exit queued for {symbol}, but live order routing is disabled.")
                            continue

                        exit_order = trading_broker.submit_exit_order(symbol, held_qty)
                        pending_exit_symbols.add(symbol)
                        open_position_qty_map[symbol] = {"qty": 0.0, "avg_entry": 0.0}
                        POSITION_STATE.pop(symbol, None)
                        open_position_count = max(0, open_position_count - 1)
                        log_bot_activity(
                            f"⏱️ HARD EXIT: {symbol} sold {held_qty:g} shares after {held_minutes:.0f}m hold | order_id={getattr(exit_order, 'id', 'N/A')}"
                        )
                        continue

                    if indicators.should_hold_for_profit_run(
                        df=df,
                        entry_price=avg_entry,
                        current_price=current_price,
                        atr=atr,
                        peak_price=peak_price,
                    ):
                        if avg_entry > 0:
                            uplift = ((current_price - avg_entry) / avg_entry) * 100.0
                            log_bot_activity(
                                f"🚀 PROFIT-RUN HOLD: {symbol} at +{uplift:.2f}% | peak=${peak_price:,.2f} | momentum strong."
                            )
                        continue

                    if indicators.is_exit_setup(df, regime=symbol_regime, risk_mode=risk_mode):
                        if not engine.can_execute_exit_order(account_info, market_clock):
                            log_bot_activity(f"🛑 Exit signal detected for {symbol} but exit compliance blocked at ${current_price:,.2f}.")
                            continue

                        if not config.ENABLE_LIVE_TRADING:
                            log_bot_activity(f"🧪 Paper-safe mode active. Exit signal queued for {symbol}, but live order routing is disabled.")
                            continue

                        exit_order = trading_broker.submit_exit_order(symbol, held_qty)
                        pending_exit_symbols.add(symbol)
                        open_position_qty_map[symbol] = {"qty": 0.0, "avg_entry": 0.0}
                        POSITION_STATE.pop(symbol, None)
                        open_position_count = max(0, open_position_count - 1)
                        log_bot_activity(
                            f"✅ EXIT TRIGGERED: {symbol} sold {held_qty:g} shares at signal price ${current_price:,.2f} | order_id={getattr(exit_order, 'id', 'N/A')}"
                        )
                    continue

                if not can_open_entries:
                    log_bot_activity(f"🧯 Entry skipped for {symbol}: {weekly_guard_reason}.")
                    continue

                if symbol_regime == "bear" and not config.ALLOW_BEAR_ENTRIES:
                    log_bot_activity(f"⛔ Entry skipped for {symbol}: bear-regime filter active.")
                    continue

                if not engine.can_open_new_position(open_position_count):
                    log_bot_activity(f"🧮 Entry skipped for {symbol}: max open positions ({config.MAX_OPEN_POSITIONS}) reached.")
                    continue

                if not indicators.is_high_probability_setup(df, regime=symbol_regime, risk_mode=risk_mode):
                    continue

                if not engine.can_execute_order(account_info, market_clock):
                    log_bot_activity(f"🛑 Compliance guard blocked {symbol} at ${current_price:,.2f} because the market is closed or the account is not eligible for trading.")
                    continue

                if not config.ENABLE_LIVE_TRADING:
                    log_bot_activity(f"🧪 Paper-safe mode active. Entry setup detected for {symbol}, but live order routing is disabled.")
                    continue

                submitted_order = trading_broker.submit_entry_order(symbol, current_price, atr, account_info, market_clock)
                if submitted_order is None:
                    log_bot_activity(f"🛑 Compliance guard blocked {symbol} at ${current_price:,.2f}.")
                    continue

                open_position_count += 1
                open_position_qty_map[symbol] = {"qty": float(submitted_order.qty or 0), "avg_entry": current_price}
                POSITION_STATE[symbol] = {"peak_price": current_price, "entry_time": datetime.now(), "breakeven_armed": False}

                take_profit = getattr(submitted_order, 'take_profit', None)
                stop_loss = getattr(submitted_order, 'stop_loss', None)
                database.log_trade_execution(
                    submitted_order.id,
                    symbol,
                    submitted_order.qty,
                    current_price,
                    take_profit or current_price,
                    stop_loss or current_price,
                )
                log_bot_activity(
                    f"🎯 SETUP MATCHED: {symbol} [{symbol_regime}/{risk_mode}] at ${current_price:,.2f} | qty={submitted_order.qty} | tp=${float(take_profit or current_price):.2f} | sl=${float(stop_loss or current_price):.2f}"
                )

            except Exception as e:
                error_text = str(e)
                if "insufficient buying power" in error_text.lower():
                    log_bot_activity(f"🧯 Entry rejected for {symbol}: insufficient buying power.")
                else:
                    log_bot_activity(f"⚠️ Error parsing market tape for {symbol}: {e}")

        conn.commit()
    finally:
        conn.close()

    log_bot_activity("💤 Cycle completed. System entering 30-second loop pause interval.")

if __name__ == "__main__":
    database.initialize_database()
    print("TradotX Backend Trading Loop Engine Initialized Successfully!")
    if config.EXIT_VALIDATION_MODE:
        log_bot_activity(
            f"🧪 Exit validation cycle armed for {config.EXIT_VALIDATION_DAYS} days: 3% stop, breakeven at +3%, 10% target."
        )
    log_bot_activity("Compliant IEX Live Engine Online. Shared database telemetry broadcasting active.")
    while True:
        run_trading_strategy_cycle()
        time.sleep(30)