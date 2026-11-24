import sqlite3
import os

import paths

DB_NAME = paths.db_path()  # outside OneDrive on Windows; see paths.py


def initialize_database():
    """Insulated database boot sequence that creates all tables safely without race conditions."""
    print(f"[TRADOTX DATABASE] Checking and initializing {DB_NAME} at path: {os.path.abspath(DB_NAME)}")
    connection = sqlite3.connect(DB_NAME, timeout=30)
    cursor = connection.cursor()
    try:
        # Tables are now strictly created safely if they do not exist to support multi-service environments
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                quantity REAL NOT NULL,
                entry_price REAL NOT NULL,
                take_profit REAL NOT NULL,
                stop_loss REAL NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS watchlist_proposals (
                symbol TEXT PRIMARY KEY,
                detected_pattern TEXT NOT NULL,
                current_price REAL NOT NULL,
                target_10pct_price REAL NOT NULL,
                approved INTEGER DEFAULT 0,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS live_prices (
                symbol TEXT PRIMARY KEY,
                price REAL NOT NULL,
                last_update TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bot_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                message TEXT NOT NULL
            )
        """)
        connection.commit()
        print("[TRADOTX DATABASE] Initialization completed successfully.")
    except Exception as e:
        print(f"[TRADOTX DATABASE ERROR] Critical error creating schemas: {e}")
    finally:
        connection.close()

def log_trade_execution(order_id, symbol, qty, price, take_profit, stop_loss):
    connection = sqlite3.connect(DB_NAME, timeout=30)
    cursor = connection.cursor()
    try:
        cursor.execute("""
            INSERT OR REPLACE INTO trades (id, symbol, quantity, entry_price, take_profit, stop_loss, timestamp)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (str(order_id), symbol, float(qty), float(price), float(take_profit), float(stop_loss)))
        connection.commit()
    finally:
        connection.close()

def save_proposal(symbol, pattern, current_price, target_price):
    connection = sqlite3.connect(DB_NAME, timeout=30)
    cursor = connection.cursor()
    try:
        cursor.execute("""
            INSERT OR REPLACE INTO watchlist_proposals (symbol, detected_pattern, current_price, target_10pct_price, approved)
            VALUES (?, ?, ?, ?, 0)
        """, (symbol, pattern, current_price, target_price))
        connection.commit()
    finally:
        connection.close()

def approve_stock(symbol):
    connection = sqlite3.connect(DB_NAME, timeout=30)
    cursor = connection.cursor()
    cursor.execute("UPDATE watchlist_proposals SET approved = 1 WHERE symbol = ?", (symbol,))
    connection.commit()
    connection.close()

if __name__ == "__main__":
    initialize_database()