# TradotX

Automated paper-trading bot for Alpaca with a desktop dashboard.

## Strategies (run together in one background process)
| Strategy | What it trades | When | Code |
|---|---|---|---|
| Swing | 40-stock watchlist (`config.TARGET_WATCHLIST`), RSI pullbacks, bracket orders | Market hours | `main.py`, `indicators.py`, `engine.py` |
| Momentum | Top gainers from a full-market scan (~6k common stocks), intraday | 09:32-11:00 ET entries, flat by 15:50 | `scanner.py`, `quote_stream.py`, `momentum.py` |
| Steady Uptrend | Top 5 of the daily Steady Uptrend ranking (`models/top_odds.json`), fractional shares, held 21 trading days, wide volatility-based stop | Buys after 09:45 ET; pauses if the ranking is stale or stops beating the average stock out of sample | `uptrend.py`, `research/top_odds.py` |
| Crypto | USD pairs, 4h breakouts, server-side stops | 24/7 (off by default: `TRADOTX_CRYPTO_ENABLED`) | `crypto.py` |

The dashboard's **Results** tab compares the account with SPY since the first trade and scores each strategy's closed trades (win rate, average return, SPY over the same dates, total P&L), built from Alpaca's filled orders.

Risk limits shared across strategies: weekly profit lock and drawdown brake (`main.py`), plus per-strategy
position caps and budgets (`config.py`, all overridable with `TRADOTX_*` variables in `.env`).

## Setup
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # then add your Alpaca paper keys
powershell -ExecutionPolicy Bypass -File desktop\install.ps1 -AutoStart
```
`install.ps1` creates the **TradotX** desktop shortcut; `-AutoStart` runs the bot hidden at Windows sign-in
(`-RemoveAutoStart` undoes it).

## Running
- **Desktop app:** double-click **TradotX**. It starts the bot if needed, opens the dashboard in its own
  window, and stops the dashboard (not the bot) when closed.
- **Bot only:** `.\.venv\Scripts\python.exe main.py`. Only one bot can run at a time (localhost port lock).
- **Dashboard only:** `.\.venv\Scripts\python.exe -m streamlit run dashboard.py`
- **Docker:** opt-in alternative (`docker compose --profile docker up -d`). Don't run it alongside the
  Windows bot.

Runtime data lives outside the OneDrive-synced repo, in `%USERPROFILE%\.tradotx` (override with `TRADOTX_DATA_DIR`): logs `logs\bot.log` and `logs\dashboard.log` (each capped at ~5 MB plus one previous file), trades and state in `tradotx.db`, and the research cache in `data_cache\`.

## Tests
```powershell
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
