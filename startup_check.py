#!/usr/bin/env python3
"""
Quick startup script for Combo 2-Week Test
Validates environment and starts the bot
"""

import os
import sys
import sqlite3
from pathlib import Path
from datetime import datetime

def check_env():
    """Verify required environment variables."""
    required = [
        "ALPACA_API_KEY",
        "ALPACA_SECRET_KEY",
        "TRADOTX_DATA_API_KEY",
        "TRADOTX_DATA_SECRET_KEY"
    ]
    
    missing = [key for key in required if not os.getenv(key)]
    
    if missing:
        print("⚠️  Missing environment variables:")
        for key in missing:
            print(f"   - {key}")
        return False
    
    print("✓ All required environment variables found")
    return True


def check_database():
    """Verify database exists and is initialized."""
    try:
        import database
        db_name = database.DB_NAME
        if os.path.exists(db_name):
            conn = sqlite3.connect(db_name, timeout=5)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' LIMIT 1")
            has_tables = cur.fetchone() is not None
            conn.close()
            if has_tables:
                print(f"✓ Database initialized: {db_name}")
                return True
        print(f"⚠️  Database needs initialization: {db_name}")
        return True  # It will auto-initialize on first run
    except Exception as e:
        print(f"✗ Database check failed: {e}")
        return False


def check_broker():
    """Verify broker connection."""
    try:
        import config
        import broker
        test_broker = broker.create_broker(config.API_KEY, config.SECRET_KEY)
        account = test_broker.get_account()
        equity = float(getattr(account, 'equity', 0))
        trading_mode = "PAPER" if config.ALPACA_PAPER else "LIVE"
        print(f"✓ Broker connected ({trading_mode} mode)")
        print(f"   Account Equity: ${equity:,.2f}")
        return True
    except Exception as e:
        print(f"✗ Broker connection failed: {e}")
        return False


def show_deployment_summary():
    """Display deployment configuration."""
    print("\n" + "="*70)
    print("COMBO 2-WEEK TEST - DEPLOYMENT SUMMARY")
    print("="*70)
    
    try:
        import config
        print(f"\n📊 Strategy Configuration:")
        print(f"   Entry RSI Range: {config.ENTRY_RSI_MIN} - {config.ENTRY_RSI_MAX}")
        print(f"   Entry RVol Min: {config.ENTRY_RVOL_MIN}")
        print(f"   Exit RSI Min: {config.EXIT_RSI_MIN}")
        print(f"   Exit RVol Max: {config.EXIT_RVOL_MAX}")
        print(f"   RSI Recovery Delta: {config.RSI_RECOVERY_DELTA_MIN}")
        print(f"   Require Uptrend: {config.REQUIRE_UPTREND}")
        
        print(f"\n💰 Risk Configuration:")
        print(f"   Base Capital: ${config.BASE_CAPITAL:,.2f}")
        print(f"   Target Weekly Return: {config.TARGET_WEEKLY_RETURN_PCT*100:.1f}%")
        print(f"   Max Open Positions: {config.MAX_OPEN_POSITIONS}")
        print(f"   Max Symbol Exposure: {config.MAX_SYMBOL_EXPOSURE_PCT*100:.1f}%")
        print(f"   Max Weekly Drawdown: {config.MAX_WEEKLY_DRAWDOWN_PCT*100:.1f}%")
        
        print(f"\n🎯 Test Schedule:")
        print(f"   Start: 2026-06-21")
        print(f"   End: 2026-07-05")
        print(f"   Duration: 2 weeks")
        print(f"   Expected Weekly P&L: $37-50")
        print(f"   Total 2-Week Target: $75-100")
        
    except Exception as e:
        print(f"⚠️  Could not load config: {e}")


def main():
    """Run pre-flight checks."""
    print("\n" + "="*70)
    print("COMBO 2-WEEK TEST - PRE-FLIGHT CHECK")
    print("="*70 + "\n")
    
    checks = [
        ("Environment Variables", check_env),
        ("Database", check_database),
        ("Broker Connection", check_broker),
    ]
    
    results = []
    for name, check_func in checks:
        print(f"\n📋 Checking {name}...")
        try:
            result = check_func()
            results.append((name, result))
        except Exception as e:
            print(f"✗ {name} check failed: {e}")
            results.append((name, False))
    
    show_deployment_summary()
    
    print("\n" + "="*70)
    print("PRE-FLIGHT CHECK RESULTS")
    print("="*70)
    
    all_passed = all(result for _, result in results)
    for name, result in results:
        status = "✓ PASS" if result else "✗ FAIL"
        print(f"{status}: {name}")
    
    print("="*70)
    
    if all_passed:
        print("\n✅ Ready to launch! Start bot with:")
        print("   python main.py")
        print("\n   Monitor with:")
        print("   python test_combo_2week.py summary")
        return 0
    else:
        print("\n❌ Pre-flight checks failed. Fix issues above before starting.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
