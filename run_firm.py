"""Run the TradotX Firm against Alpaca.

Safe by default:
  * TRADOTX_FIRM_LIVE_TRADING=false (default) -> decisions are logged, NO orders are sent.
  * TRADOTX_FIRM_LIVE_TRADING=true            -> orders go to Alpaca PAPER.
  * Real money additionally needs TRADOTX_FIRM_PAPER=false AND the --real-money flag.

Usage:
    python run_firm.py            # loop all session, one cycle per completed 5-min bar
    python run_firm.py --once     # single cycle, then exit
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import pandas as pd
from dotenv import load_dotenv

from firm.firm import TZ, TradingFirm
from firm.ledger import Ledger
from firm.settings import FirmSettings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--real-money", action="store_true", help="required in addition to TRADOTX_FIRM_PAPER=false")
    args = parser.parse_args()

    load_dotenv()
    settings = FirmSettings.from_env()
    if not settings.paper and not args.real_money:
        print("Refusing to start: TRADOTX_FIRM_PAPER=false but --real-money was not given.")
        return 2

    key, secret = os.getenv("ALPACA_API_KEY"), os.getenv("ALPACA_SECRET_KEY")
    if not key or not secret:
        print("Missing ALPACA_API_KEY / ALPACA_SECRET_KEY in environment or .env")
        return 2

    from firm.alpaca_adapter import AlpacaBroker, AlpacaData

    broker = AlpacaBroker(key, secret, settings)
    data = AlpacaData(key, secret, settings)
    firm = TradingFirm(settings, broker, data, Ledger(settings.db_path))

    mode = "LIVE MONEY" if not settings.paper and settings.live_trading else \
        "PAPER ORDERS" if settings.live_trading else "DRY RUN (no orders)"
    print(f"TradotX Firm online | mode: {mode} | daily stretch goal {settings.daily_goal_pct:.0%} | "
          f"risk/trade {settings.risk_per_trade_pct:.1%} | daily loss limit {settings.max_daily_loss_pct:.1%}")

    bar = settings.bar_minutes * 60
    while True:
        try:
            firm.run_cycle(pd.Timestamp.now(tz=TZ))
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # keep the desk alive; the broker-side stops still protect positions
            print(f"[firm] cycle error: {exc}")
        if args.once:
            return 0
        # Sleep until 8 seconds after the next bar boundary so that bar is complete.
        now = time.time()
        time.sleep(max(5.0, bar - (now % bar) + 8))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nStopped. Open positions keep their broker-side stop and target orders.")
