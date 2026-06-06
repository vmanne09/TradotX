import sqlite3
import time
import datetime as dt
from datetime import datetime

import pandas as pd

import config
import database
import engine
import indicators
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest, StockLatestTradeRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.trading.client import TradingClient

# 1. System Authority Ingestion Matrix
ALPACA_API_KEY = config.API_KEY
ALPACA_SECRET_KEY = config.SECRET_KEY

trading_client = TradingClient(ALPACA_API_KEY, ALPACA_SECRET_KEY, paper=True)
data_client = StockHistoricalDataClient(ALPACA_API_KEY, ALPACA_SECRET_KEY)

TARGET_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMD", "AVGO", "INTC", "QCOM", "CSCO", "ORCL", "IBM",
    "ACN", "ADBE", "CRM", "TXN", "MA", "V", "PYPL", "NOW", "MU", "NFLX",
    "XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "KMI", "PXD",
    "JNJ", "UNH", "PFE", "MRK", "LLY", "ABBV", "TMO", "DHR", "BMY", "CVS"
]
DB_NAME = database.DB_NAME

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

def run_trading_strategy_cycle():
    timestamp_now = datetime.now().strftime('%H:%M:%S')
    log_bot_activity(f"🔄 Strategy Evaluation Pulse Started across {len(TARGET_WATCHLIST)} target tickers.")

    conn = sqlite3.connect(DB_NAME, timeout=30)
    try:
        cur = conn.cursor()

        lookback = datetime.now() - dt.timedelta(days=45)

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

                if not indicators.is_high_probability_setup(df):
                    continue

                account_info = trading_client.get_account()
                market_clock = trading_client.get_clock()

                if not engine.can_execute_order(account_info, market_clock):
                    log_bot_activity(f"🛑 Compliance guard blocked {symbol} at ${current_price:,.2f} because the market is closed or the account is not eligible for trading.")
                    continue

                order_request = engine.verify_commercial_compliance(symbol, current_price, atr, account_info, market_clock)
                if order_request is None:
                    log_bot_activity(f"🛑 Compliance guard blocked {symbol} at ${current_price:,.2f}.")
                    continue

                submitted_order = trading_client.submit_order(order_request)
                take_profit = getattr(order_request.take_profit, 'limit_price', None)
                stop_loss = getattr(order_request.stop_loss, 'stop_price', None)
                database.log_trade_execution(
                    submitted_order.id,
                    symbol,
                    order_request.qty,
                    current_price,
                    take_profit,
                    stop_loss,
                )
                log_bot_activity(
                    f"🎯 SETUP MATCHED: {symbol} at ${current_price:,.2f} | qty={order_request.qty} | tp=${take_profit:.2f} | sl=${stop_loss:.2f}"
                )

            except Exception as e:
                log_bot_activity(f"⚠️ Error parsing market tape for {symbol}: {e}")

        conn.commit()
    finally:
        conn.close()

    log_bot_activity("💤 Cycle completed. System entering 30-second loop pause interval.")

if __name__ == "__main__":
    database.initialize_database()
    print("TradotX Backend Trading Loop Engine Initialized Successfully!")
    log_bot_activity("Compliant IEX Live Engine Online. Shared database telemetry broadcasting active.")
    while True:
        run_trading_strategy_cycle()
        time.sleep(30)