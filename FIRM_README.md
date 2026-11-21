# TradotX Firm: intraday trading desk

An intraday, long-only, day-trading bot organised like a small trading firm. Each "agent" has one job, and **every trade has to pass compliance and risk before it can be sent**.

```
            ┌──────────────┐
  9:35 ET → │  Research    │  picks 12 liquid, moving stocks (gap + ATR%, price/volume filters)
            └──────┬───────┘
every 5-min bar    ▼
            ┌──────────────┐
            │ Strategists  │  ORB breakout · VWAP reclaim   (completed bars only)
            └──────┬───────┘
                   ▼
            ┌──────────────┐
            │ Portfolio Mgr│  best idea per symbol, rank by score, fill open slots, SPY-below-VWAP = stand aside
            └──────┬───────┘
                   ▼
            ┌──────────────┐
            │ Compliance   │  market hours, entry window, blacklist, cash-account T+1, one setup/symbol/day
            └──────┬───────┘
                   ▼
            ┌──────────────┐
            │ Risk Manager │  size = 1% equity ÷ stop distance; daily loss −2% halt; 3 losses halt; goal lock
            └──────┬───────┘
                   ▼
            ┌──────────────┐
            │ Execution    │  bracket order (stop + 2R target), flatten everything at 15:50
            └──────┬───────┘
                   ▼
            ┌──────────────┐
            │ Back office  │  SQLite ledger: day state, every decision, every trade (restart-safe)
            └──────────────┘
```

## The 5% goal

`daily_goal_pct = 0.05` is a **stretch goal**. When the day's P&L reaches it, the firm **stops opening new trades** for that day. It never makes trades bigger. For context: 5% a day compounded over 252 trading days is about 219,000× ($1,000 → ~$219M). No strategy does that reliably, so the firm is built to survive first.

Expect most days to end between −2% and +2%. With $1,000, the 50% position cap and 1% risk per trade usually mean only a few dollars are at risk on each trade.

## Run it

```bash
pip install -r requirements.txt

# 1) Prove the plumbing (random data, so expect roughly break-even)
python backtest_firm.py --synthetic

# 2) Real backtest on Alpaca 5-minute history (tune on one period, confirm on a later one)
python backtest_firm.py --alpaca --start 2026-06-01 --end 2026-09-01 --trades-out trades_train.csv
python backtest_firm.py --alpaca --start 2026-09-01 --end 2026-11-20 --trades-out trades_test.csv

# 3) Dry run against the live market: logs decisions, sends NO orders
python run_firm.py

# 4) Paper orders (Alpaca paper account)
TRADOTX_FIRM_LIVE_TRADING=true python run_firm.py

# Tests
python -m pytest tests/test_firm.py -q
```

Real money needs `TRADOTX_FIRM_PAPER=false`, `TRADOTX_FIRM_LIVE_TRADING=true` **and** the `--real-money` flag. Don't use it until the system has at least 2–3 months of paper results that match the backtest.

## Settings (env var `TRADOTX_FIRM_<NAME>`)

| Setting | Default | Meaning |
|---|---|---|
| STARTING_CAPITAL | 1000 | backtest starting cash |
| DAILY_GOAL_PCT | 0.05 | stretch goal; locks the day when reached |
| RISK_PER_TRADE_PCT | 0.01 | $ lost if a stop is hit, as % of equity |
| MAX_DAILY_LOSS_PCT | 0.02 | no new entries after −2% on the day |
| MAX_POSITION_PCT | 0.50 | max % of equity in one stock (no leverage) |
| MAX_OPEN_POSITIONS | 3 | |
| MAX_TRADES_PER_DAY | 6 | |
| MAX_CONSECUTIVE_LOSSES | 3 | |
| REWARD_RISK | 2.0 | target = entry + 2 × stop distance |
| NO_ENTRY_BEFORE / NO_ENTRY_AFTER / FLATTEN_AT | 09:45 / 15:00 / 15:50 | US/Eastern |
| CASH_ACCOUNT_MODE | true | daily purchases ≤ start-of-day cash (T+1 settlement) |
| USE_MARKET_FILTER | true | no new longs while SPY < VWAP |
| BLACKLIST | CAT | comma separated restricted symbols |
| DATA_FEED | iex | `sip` if your Alpaca plan includes it |
| LIVE_TRADING | false | false = dry run |
| PAPER | true | |

## Rules notes

* FINRA replaced the Pattern Day Trader rule ($25k minimum) in June 2026. A **margin** account still needs $2,000, so a $1,000 account is a cash account: sale proceeds settle T+1 and can't be reused the same day. `CASH_ACCOUNT_MODE` enforces this.
* Long-only: short selling isn't possible in a cash account.

## Files

`firm/settings.py` · `firm/models.py` · `firm/indicators.py` · `firm/agents/*` (one file per desk) · `firm/firm.py` (orchestrator) · `firm/ledger.py` · `firm/sim.py` (simulated broker + data) · `firm/backtest.py` · `firm/reporting.py` · `firm/alpaca_adapter.py` · `run_firm.py` · `backtest_firm.py` · `tests/test_firm.py`

The legacy bot (`main.py`, `engine.py`, …) is untouched.
