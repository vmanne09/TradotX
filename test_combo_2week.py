#!/usr/bin/env python3
"""
2-Week Combo Test Monitor
Tracks performance of the best combo parameters deployed for 2 weeks.
Compares against targets and logs daily results.
"""

import sqlite3
import datetime as dt
from datetime import datetime, timedelta
import json
import os
from pathlib import Path

import broker
import config
import database

# Test Configuration
TEST_START_DATE = datetime(2026, 6, 21)
TEST_END_DATE = datetime(2026, 7, 5)
CONSERVATIVE_TARGET_WEEKLY = 37.66  # Historical avg from backtest
OPTIMISTIC_TARGET_WEEKLY = 50.00    # 5% on $1000
CONSERVATIVE_2WEEK_TARGET = CONSERVATIVE_TARGET_WEEKLY * 2
OPTIMISTIC_2WEEK_TARGET = OPTIMISTIC_TARGET_WEEKLY * 2

DB_NAME = database.DB_NAME


def get_account_equity():
    """Fetch current account equity."""
    try:
        trading_broker = broker.create_broker(config.API_KEY, config.SECRET_KEY)
        account = trading_broker.get_account()
        return float(getattr(account, 'equity', config.BASE_CAPITAL))
    except Exception as e:
        print(f"⚠️ Could not fetch account equity: {e}")
        return None


def get_week_key(date_obj: datetime) -> str:
    """Get ISO week key (YYYY-Www)."""
    year, week_num, _ = date_obj.isocalendar()
    return f"{year}-W{week_num:02d}"


def log_test_result(date_obj: datetime, equity: float, weekly_pnl: float = None, notes: str = ""):
    """Log daily test result to database."""
    conn = sqlite3.connect(DB_NAME, timeout=30)
    try:
        cur = conn.cursor()
        # Create table if not exists
        cur.execute("""
            CREATE TABLE IF NOT EXISTS combo_2week_test (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                test_date TEXT NOT NULL UNIQUE,
                equity REAL,
                weekly_pnl REAL,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        date_str = date_obj.strftime("%Y-%m-%d")
        cur.execute(
            "INSERT OR REPLACE INTO combo_2week_test (test_date, equity, weekly_pnl, notes) VALUES (?, ?, ?, ?)",
            (date_str, equity, weekly_pnl, notes)
        )
        conn.commit()
    except Exception as e:
        print(f"⚠️ Error logging test result: {e}")
    finally:
        conn.close()


def get_test_status():
    """Get current test status and performance."""
    conn = sqlite3.connect(DB_NAME, timeout=30)
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT test_date, equity, weekly_pnl, notes 
            FROM combo_2week_test 
            ORDER BY test_date ASC
        """)
        rows = cur.fetchall()
        return rows
    except Exception:
        return []
    finally:
        conn.close()


def print_test_summary():
    """Print 2-week test summary and performance."""
    rows = get_test_status()
    
    print("\n" + "="*70)
    print("COMBO 2-WEEK TEST SUMMARY")
    print("="*70)
    print(f"Test Period: {TEST_START_DATE.strftime('%Y-%m-%d')} to {TEST_END_DATE.strftime('%Y-%m-%d')}")
    print(f"Days Tracked: {len(rows)}")
    print("\nTargets:")
    print(f"  Conservative (historical avg): ${CONSERVATIVE_2WEEK_TARGET:,.2f} over 2 weeks")
    print(f"  Optimistic (5% per week):      ${OPTIMISTIC_2WEEK_TARGET:,.2f} over 2 weeks")
    print("\n" + "-"*70)
    print("Daily Performance Log:")
    print("-"*70)
    
    total_pnl = 0
    start_equity = None
    
    for date_str, equity, weekly_pnl, notes in rows:
        if start_equity is None:
            start_equity = equity
        
        pnl = equity - start_equity if start_equity else 0
        total_pnl = pnl
        
        status = "✓" if pnl > 0 else "✗" if pnl < 0 else "~"
        week_key = get_week_key(datetime.strptime(date_str, "%Y-%m-%d"))
        
        print(f"{status} {date_str} | Equity: ${equity:>10,.2f} | P&L: ${pnl:>8,.2f} | Week: {week_key} | {notes}")
    
    print("-"*70)
    if start_equity and total_pnl:
        return_pct = (total_pnl / start_equity) * 100
        print(f"\nTest Results:")
        print(f"  Start Equity:    ${start_equity:,.2f}")
        print(f"  Current Equity:  ${start_equity + total_pnl:,.2f}")
        print(f"  Total P&L:       ${total_pnl:,.2f} ({return_pct:.2f}%)")
        
        # Check vs targets
        if total_pnl >= OPTIMISTIC_2WEEK_TARGET:
            print(f"  Status: ✓ EXCEEDING OPTIMISTIC TARGET (${OPTIMISTIC_2WEEK_TARGET:,.2f})")
        elif total_pnl >= CONSERVATIVE_2WEEK_TARGET:
            print(f"  Status: ✓ MEETING CONSERVATIVE TARGET (${CONSERVATIVE_2WEEK_TARGET:,.2f})")
        else:
            shortfall = CONSERVATIVE_2WEEK_TARGET - total_pnl
            print(f"  Status: ⚠ Below target (${shortfall:,.2f} shortfall)")
    
    print("="*70 + "\n")


def record_daily_checkpoint():
    """Record a daily checkpoint of current status."""
    equity = get_account_equity()
    if equity:
        current_date = datetime.now()
        log_test_result(current_date, equity, notes="Daily checkpoint")
        print(f"✓ Daily checkpoint recorded: ${equity:,.2f}")
    else:
        print("✗ Could not record checkpoint - no equity data")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower()
        if cmd == "checkpoint":
            record_daily_checkpoint()
        elif cmd == "summary":
            print_test_summary()
        elif cmd == "log":
            # Manual log: test_combo_2week.py log date equity [notes]
            if len(sys.argv) >= 4:
                date_str = sys.argv[2]
                equity = float(sys.argv[3])
                notes = sys.argv[4] if len(sys.argv) > 4 else ""
                date_obj = datetime.strptime(date_str, "%Y-%m-%d")
                log_test_result(date_obj, equity, notes=notes)
                print(f"✓ Logged: {date_str} - ${equity:,.2f}")
        else:
            print("Usage:")
            print("  python test_combo_2week.py checkpoint  - Record daily checkpoint")
            print("  python test_combo_2week.py summary     - Show test summary")
            print("  python test_combo_2week.py log DATE EQUITY [NOTES]  - Manual log")
    else:
        print_test_summary()
