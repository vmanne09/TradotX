import os
from dotenv import load_dotenv

# Load key pairs out of the secure .env storage layer
load_dotenv()

API_KEY = os.getenv("ALPACA_API_KEY")
SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")
BASE_URL = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

DATA_API_KEY = os.getenv("TRADOTX_DATA_API_KEY", API_KEY)
DATA_SECRET_KEY = os.getenv("TRADOTX_DATA_SECRET_KEY", SECRET_KEY)

if not DATA_API_KEY or not DATA_SECRET_KEY:
    raise ValueError("[CRITICAL] Missing market data API credentials. Configure TRADOTX_DATA_API_KEY/TRADOTX_DATA_SECRET_KEY or Alpaca keys.")

# Optional Portfolio Mode feature switch (False = absolute autopilot)
APPROVAL_REQUIRED = False

# Broker routing: alpaca | robinhood
BROKER = os.getenv("TRADOTX_BROKER", "alpaca").strip().lower()
if BROKER not in {"alpaca", "robinhood"}:
    raise ValueError("[CRITICAL] TRADOTX_BROKER must be 'alpaca' or 'robinhood'.")

ALPACA_PAPER = os.getenv("TRADOTX_ALPACA_PAPER", "true").strip().lower() == "true"
ENABLE_LIVE_TRADING = os.getenv("TRADOTX_ENABLE_LIVE_TRADING", "false").strip().lower() == "true"

# Default-safe deployment lock: keep system on Alpaca paper mode until explicitly disabled.
FORCE_PAPER_MODE = os.getenv("TRADOTX_FORCE_PAPER_MODE", "true").strip().lower() == "true"
if FORCE_PAPER_MODE:
    BROKER = "alpaca"
    ALPACA_PAPER = True
    ENABLE_LIVE_TRADING = False

# Robinhood credentials (used only when TRADOTX_BROKER=robinhood).
ROBINHOOD_USERNAME = os.getenv("ROBINHOOD_USERNAME", "")
ROBINHOOD_PASSWORD = os.getenv("ROBINHOOD_PASSWORD", "")
ROBINHOOD_MFA_CODE = os.getenv("ROBINHOOD_MFA_CODE", "")

# Strategy profile: target 5% weekly growth on a $1,000 base account.
BASE_CAPITAL = float(os.getenv("TRADOTX_BASE_CAPITAL", "1000"))
TARGET_WEEKLY_RETURN_PCT = float(os.getenv("TRADOTX_TARGET_WEEKLY_RETURN_PCT", "0.05"))
COMPOUND_WITH_EQUITY = os.getenv("TRADOTX_COMPOUND_WITH_EQUITY", "true").strip().lower() == "true"

# Entry/exit signal tuning knobs - BEST COMBO FROM OPTIMIZER
ENTRY_RSI_MIN = float(os.getenv("TRADOTX_ENTRY_RSI_MIN", "35.0"))
ENTRY_RSI_MAX = float(os.getenv("TRADOTX_ENTRY_RSI_MAX", "50.0"))
ENTRY_RVOL_MIN = float(os.getenv("TRADOTX_ENTRY_RVOL_MIN", "0.95"))
EXIT_RSI_MIN = float(os.getenv("TRADOTX_EXIT_RSI_MIN", "58.0"))
EXIT_RVOL_MAX = float(os.getenv("TRADOTX_EXIT_RVOL_MAX", "0.9"))
HARD_EXIT_RSI_MIN = float(os.getenv("TRADOTX_HARD_EXIT_RSI_MIN", "68"))

# Regime-aware strategy controls.
ENABLE_REGIME_SWITCH = os.getenv("TRADOTX_ENABLE_REGIME_SWITCH", "true").strip().lower() == "true"
ALLOW_BEAR_ENTRIES = os.getenv("TRADOTX_ALLOW_BEAR_ENTRIES", "false").strip().lower() == "true"

BULL_ENTRY_RSI_MIN = float(os.getenv("TRADOTX_BULL_ENTRY_RSI_MIN", "40"))
BULL_ENTRY_RSI_MAX = float(os.getenv("TRADOTX_BULL_ENTRY_RSI_MAX", "56"))
BULL_ENTRY_RVOL_MIN = float(os.getenv("TRADOTX_BULL_ENTRY_RVOL_MIN", "0.90"))
BULL_EXIT_RSI_MIN = float(os.getenv("TRADOTX_BULL_EXIT_RSI_MIN", "62"))

CHOP_ENTRY_RSI_MIN = float(os.getenv("TRADOTX_CHOP_ENTRY_RSI_MIN", "38"))
CHOP_ENTRY_RSI_MAX = float(os.getenv("TRADOTX_CHOP_ENTRY_RSI_MAX", "52"))
CHOP_ENTRY_RVOL_MIN = float(os.getenv("TRADOTX_CHOP_ENTRY_RVOL_MIN", "0.95"))
CHOP_EXIT_RSI_MIN = float(os.getenv("TRADOTX_CHOP_EXIT_RSI_MIN", "58"))

BEAR_ENTRY_RSI_MIN = float(os.getenv("TRADOTX_BEAR_ENTRY_RSI_MIN", "30"))
BEAR_ENTRY_RSI_MAX = float(os.getenv("TRADOTX_BEAR_ENTRY_RSI_MAX", "45"))
BEAR_ENTRY_RVOL_MIN = float(os.getenv("TRADOTX_BEAR_ENTRY_RVOL_MIN", "1.15"))
BEAR_EXIT_RSI_MIN = float(os.getenv("TRADOTX_BEAR_EXIT_RSI_MIN", "54"))

# Entry quality filters - BEST COMBO FROM OPTIMIZER
REQUIRE_UPTREND = os.getenv("TRADOTX_REQUIRE_UPTREND", "false").strip().lower() == "true"
REQUIRE_RSI_RECOVERY = os.getenv("TRADOTX_REQUIRE_RSI_RECOVERY", "true").strip().lower() == "true"
RSI_RECOVERY_DELTA_MIN = float(os.getenv("TRADOTX_RSI_RECOVERY_DELTA_MIN", "0.0"))

# Capital-at-risk controls per new entry.
ENTRY_BUDGET_FRACTION = float(os.getenv("TRADOTX_ENTRY_BUDGET_FRACTION", "0.25"))
MIN_ENTRY_BUDGET_DOLLARS = float(os.getenv("TRADOTX_MIN_ENTRY_BUDGET_DOLLARS", "20"))

# Bracket distance multipliers (relative to ATR).
STOP_LOSS_ATR_MULTIPLIER = float(os.getenv("TRADOTX_STOP_LOSS_ATR_MULTIPLIER", "1.5"))
TAKE_PROFIT_ATR_MULTIPLIER = float(os.getenv("TRADOTX_TAKE_PROFIT_ATR_MULTIPLIER", "4.0"))
MIN_ATR_PCT = float(os.getenv("TRADOTX_MIN_ATR_PCT", "0.005"))

# Risk limits and conservative compliance defaults.
MAX_OPEN_POSITIONS = int(os.getenv("TRADOTX_MAX_OPEN_POSITIONS", "8"))
MAX_SYMBOL_EXPOSURE_PCT = float(os.getenv("TRADOTX_MAX_SYMBOL_EXPOSURE_PCT", "0.35"))

# Weekly account-level governor.
ENABLE_WEEKLY_GOVERNOR = os.getenv("TRADOTX_ENABLE_WEEKLY_GOVERNOR", "true").strip().lower() == "true"
WEEKLY_PROFIT_LOCK_MULTIPLIER = float(os.getenv("TRADOTX_WEEKLY_PROFIT_LOCK_MULTIPLIER", "1.0"))
MAX_WEEKLY_DRAWDOWN_PCT = float(os.getenv("TRADOTX_MAX_WEEKLY_DRAWDOWN_PCT", "0.03"))
BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK = os.getenv("TRADOTX_BLOCK_NEW_ENTRIES_AFTER_PROFIT_LOCK", "true").strip().lower() == "true"
BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN = os.getenv("TRADOTX_BLOCK_NEW_ENTRIES_AFTER_DRAWDOWN", "true").strip().lower() == "true"
DEFENSIVE_MODE_TRIGGER_PCT = float(os.getenv("TRADOTX_DEFENSIVE_MODE_TRIGGER_PCT", "0.40"))
MAX_HOLD_DAYS = int(os.getenv("TRADOTX_MAX_HOLD_DAYS", "5"))

# Exit validation cycle: 3% initial stop, move to breakeven after +3%, target 10%.
EXIT_VALIDATION_MODE = os.getenv("TRADOTX_EXIT_VALIDATION_MODE", "true").strip().lower() == "true"
EXIT_VALIDATION_DAYS = int(os.getenv("TRADOTX_EXIT_VALIDATION_DAYS", "5"))
EXIT_INITIAL_STOP_PCT = float(os.getenv("TRADOTX_EXIT_INITIAL_STOP_PCT", "0.03"))
EXIT_BREAKEVEN_TRIGGER_PCT = float(os.getenv("TRADOTX_EXIT_BREAKEVEN_TRIGGER_PCT", "0.03"))
EXIT_TAKE_PROFIT_PCT = float(os.getenv("TRADOTX_EXIT_TAKE_PROFIT_PCT", "0.10"))

# Let winners run after hitting target while protecting gains.
ALLOW_PROFIT_RUN_AFTER_TARGET = os.getenv("TRADOTX_ALLOW_PROFIT_RUN_AFTER_TARGET", "true").strip().lower() == "true"
PROFIT_RUN_TARGET_PCT = float(os.getenv("TRADOTX_PROFIT_RUN_TARGET_PCT", "0.05"))
PROFIT_RUN_MIN_RVOL = float(os.getenv("TRADOTX_PROFIT_RUN_MIN_RVOL", "1.0"))
PROFIT_RUN_TRAIL_ATR_MULTIPLIER = float(os.getenv("TRADOTX_PROFIT_RUN_TRAIL_ATR_MULTIPLIER", "1.2"))

# Compliance behavior.
ENFORCE_PDT_RULE = os.getenv("TRADOTX_ENFORCE_PDT_RULE", "false").strip().lower() == "true"
ENFORCE_MARKET_HOURS = os.getenv("TRADOTX_ENFORCE_MARKET_HOURS", "true").strip().lower() == "true"

# Dashboard access controls.
ENABLE_DASHBOARD_AUTH = os.getenv("TRADOTX_ENABLE_DASHBOARD_AUTH", "false").strip().lower() == "true"
DASHBOARD_PASSWORD_HASH = os.getenv("TRADOTX_DASHBOARD_PASSWORD_HASH", "")

# Swing strategy watchlist (shared by the bot and the dashboard).
TARGET_WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMD", "AVGO", "INTC", "QCOM", "CSCO", "ORCL", "IBM",
    "ACN", "ADBE", "CRM", "TXN", "MA", "V", "PYPL", "NOW", "MU", "NFLX",
    "XOM", "CVX", "COP", "EOG", "SLB", "OXY", "PSX", "MPC", "KMI", "PXD",
    "JNJ", "UNH", "PFE", "MRK", "LLY", "ABBV", "TMO", "DHR", "BMY", "CVS"
]

# Stress pause: no new swing entries while SPY is in a drawdown or volatile (validated by replay).
SWING_STRESS_PAUSE = os.getenv("TRADOTX_SWING_STRESS_PAUSE", "true").strip().lower() == "true"
SWING_STRESS_DRAWDOWN_PCT = float(os.getenv("TRADOTX_SWING_STRESS_DRAWDOWN_PCT", "0.05"))
SWING_STRESS_VOL = float(os.getenv("TRADOTX_SWING_STRESS_VOL", "0.20"))

# Main loop cadence.
SWING_CYCLE_SEC = float(os.getenv("TRADOTX_SWING_CYCLE_SEC", "30"))
# Daily bars don't change while the market is closed, so the swing scan slows right down.
SWING_CYCLE_CLOSED_SEC = float(os.getenv("TRADOTX_SWING_CYCLE_CLOSED_SEC", "900"))
# Momentum ticks fast only in the entry window; brackets live on Alpaca's servers the rest of the day.
MOMENTUM_IDLE_TICK_SEC = float(os.getenv("TRADOTX_MOMENTUM_IDLE_TICK_SEC", "15"))
# Localhost port used as a single-instance lock so two bots can never trade the same account.
BOT_LOCK_PORT = int(os.getenv("TRADOTX_BOT_LOCK_PORT", "47650"))

# Market data feed: "iex" (free) or "sip" (Algo Trader Plus, full market).
DATA_FEED = os.getenv("TRADOTX_DATA_FEED", "iex").strip().lower()
if DATA_FEED not in {"iex", "sip"}:
    raise ValueError("[CRITICAL] TRADOTX_DATA_FEED must be 'iex' or 'sip'.")
# Share of US volume IEX prints; used to estimate full-market volume from IEX bars.
IEX_VOLUME_SHARE = float(os.getenv("TRADOTX_IEX_VOLUME_SHARE", "0.025"))

# Market-wide momentum (top gainers) strategy, runs alongside the swing strategy.
MOMENTUM_ENABLED = os.getenv("TRADOTX_MOMENTUM_ENABLED", "true").strip().lower() == "true"
MOMENTUM_TICK_SEC = float(os.getenv("TRADOTX_MOMENTUM_TICK_SEC", "3"))
MOMENTUM_SCAN_INTERVAL_SEC = float(os.getenv("TRADOTX_MOMENTUM_SCAN_INTERVAL_SEC", "30"))
MOMENTUM_ENTRY_START = os.getenv("TRADOTX_MOMENTUM_ENTRY_START", "09:32")  # ET
MOMENTUM_ENTRY_END = os.getenv("TRADOTX_MOMENTUM_ENTRY_END", "11:00")  # ET
MOMENTUM_FLATTEN_AT = os.getenv("TRADOTX_MOMENTUM_FLATTEN_AT", "15:50")  # ET
# Filters
MOMENTUM_MIN_PRICE = float(os.getenv("TRADOTX_MOMENTUM_MIN_PRICE", "2"))
MOMENTUM_MAX_PRICE = float(os.getenv("TRADOTX_MOMENTUM_MAX_PRICE", "200"))
MOMENTUM_MAX_PRICE_EQUITY_PCT = float(os.getenv("TRADOTX_MOMENTUM_MAX_PRICE_EQUITY_PCT", "0.20"))
MOMENTUM_MIN_GAP_PCT = float(os.getenv("TRADOTX_MOMENTUM_MIN_GAP_PCT", "0.04"))
MOMENTUM_MAX_GAP_PCT = float(os.getenv("TRADOTX_MOMENTUM_MAX_GAP_PCT", "0.40"))
MOMENTUM_MIN_DOLLAR_VOLUME = float(os.getenv("TRADOTX_MOMENTUM_MIN_DOLLAR_VOLUME", "1000000"))
MOMENTUM_MIN_SHARE_VOLUME = float(os.getenv("TRADOTX_MOMENTUM_MIN_SHARE_VOLUME", "100000"))
MOMENTUM_MAX_SPREAD_PCT = float(os.getenv("TRADOTX_MOMENTUM_MAX_SPREAD_PCT", "0.005"))
MOMENTUM_ALLOW_ETFS = os.getenv("TRADOTX_MOMENTUM_ALLOW_ETFS", "false").strip().lower() == "true"
# Entry confirmation
MOMENTUM_REQUIRE_ABOVE_VWAP = os.getenv("TRADOTX_MOMENTUM_REQUIRE_ABOVE_VWAP", "true").strip().lower() == "true"
MOMENTUM_MAX_PULLBACK_FROM_HIGH_PCT = float(os.getenv("TRADOTX_MOMENTUM_MAX_PULLBACK_FROM_HIGH_PCT", "0.01"))
MOMENTUM_STREAM_SYMBOLS = int(os.getenv("TRADOTX_MOMENTUM_STREAM_SYMBOLS", "15"))  # x2 (quotes + trades) must stay within the free plan's 30
MOMENTUM_MAX_QUOTE_AGE_SEC = float(os.getenv("TRADOTX_MOMENTUM_MAX_QUOTE_AGE_SEC", "3"))
# Orders and risk
MOMENTUM_LIMIT_BUFFER_PCT = float(os.getenv("TRADOTX_MOMENTUM_LIMIT_BUFFER_PCT", "0.002"))
MOMENTUM_ORDER_TIMEOUT_SEC = float(os.getenv("TRADOTX_MOMENTUM_ORDER_TIMEOUT_SEC", "5"))
MOMENTUM_MAX_POSITIONS = int(os.getenv("TRADOTX_MOMENTUM_MAX_POSITIONS", "2"))
MOMENTUM_MAX_TRADES_PER_DAY = int(os.getenv("TRADOTX_MOMENTUM_MAX_TRADES_PER_DAY", "4"))
MOMENTUM_BUDGET_FRACTION = float(os.getenv("TRADOTX_MOMENTUM_BUDGET_FRACTION", "0.25"))
MOMENTUM_STOP_PCT = float(os.getenv("TRADOTX_MOMENTUM_STOP_PCT", "0.02"))
MOMENTUM_TAKE_PROFIT_PCT = float(os.getenv("TRADOTX_MOMENTUM_TAKE_PROFIT_PCT", "0.04"))
MOMENTUM_BREAKEVEN_TRIGGER_PCT = float(os.getenv("TRADOTX_MOMENTUM_BREAKEVEN_TRIGGER_PCT", "0.02"))
# Expected-value filter: skip setups whose historical bucket EV (models/momentum_ev.json) is below this.
MOMENTUM_EV_FILTER = os.getenv("TRADOTX_MOMENTUM_EV_FILTER", "true").strip().lower() == "true"
MOMENTUM_MIN_EV_PCT = float(os.getenv("TRADOTX_MOMENTUM_MIN_EV_PCT", "0.001"))  # +0.10% per trade after costs

# Steady Uptrend strategy (uptrend.py): holds the top-ranked names from models/top_odds.json for a month.
UPTREND_ENABLED = os.getenv("TRADOTX_UPTREND_ENABLED", "true").strip().lower() == "true"
UPTREND_MAX_POSITIONS = int(os.getenv("TRADOTX_UPTREND_MAX_POSITIONS", "5"))
UPTREND_BUDGET_FRACTION = float(os.getenv("TRADOTX_UPTREND_BUDGET_FRACTION", "0.50"))  # of equity, all slots
UPTREND_HOLD_SESSIONS = int(os.getenv("TRADOTX_UPTREND_HOLD_SESSIONS", "21"))  # the validated 1-month horizon
UPTREND_STOP_SIGMA = float(os.getenv("TRADOTX_UPTREND_STOP_SIGMA", "2.0"))  # x the stock's typical monthly move
UPTREND_STOP_MIN_PCT = float(os.getenv("TRADOTX_UPTREND_STOP_MIN_PCT", "0.08"))
UPTREND_STOP_MAX_PCT = float(os.getenv("TRADOTX_UPTREND_STOP_MAX_PCT", "0.20"))
UPTREND_ENTRY_AFTER = os.getenv("TRADOTX_UPTREND_ENTRY_AFTER", "09:45")  # ET; skip the opening auction swings
UPTREND_EXIT_AFTER = os.getenv("TRADOTX_UPTREND_EXIT_AFTER", "15:30")    # ET; sell near the close on the due date
UPTREND_MAX_LIST_AGE_DAYS = int(os.getenv("TRADOTX_UPTREND_MAX_LIST_AGE_DAYS", "4"))
UPTREND_REQUIRE_PROVEN = os.getenv("TRADOTX_UPTREND_REQUIRE_PROVEN", "true").strip().lower() == "true"
UPTREND_STRESS_PAUSE = os.getenv("TRADOTX_UPTREND_STRESS_PAUSE", "false").strip().lower() == "true"
UPTREND_MAX_PRICE_DRIFT_PCT = float(os.getenv("TRADOTX_UPTREND_MAX_PRICE_DRIFT_PCT", "0.15"))
UPTREND_MIN_ORDER_USD = float(os.getenv("TRADOTX_UPTREND_MIN_ORDER_USD", "20"))

# --- Session simulator (Results tab): replays the momentum rules after each close, no orders ---
SIM_ENABLED = os.getenv("TRADOTX_SIM_ENABLED", "true").strip().lower() == "true"
SIM_EQUITY = float(os.getenv("TRADOTX_SIM_EQUITY", "1000"))  # simulated account per session
SIM_LOOKBACK_DAYS = int(os.getenv("TRADOTX_SIM_LOOKBACK_DAYS", "20"))  # history kept filled in

# --- Probe trades: small paper trades let through while Swing/Momentum are blocked (see probes.py) ---
PROBES_ENABLED = os.getenv("TRADOTX_PROBES_ENABLED", "true").strip().lower() == "true"
PROBE_DAILY_GOAL_PCT = float(os.getenv("TRADOTX_PROBE_DAILY_GOAL_PCT", "0.01"))   # stop for the day at +1%
PROBE_DAILY_LOSS_PCT = float(os.getenv("TRADOTX_PROBE_DAILY_LOSS_PCT", "0.005"))  # or at -0.5%
PROBE_MAX_PER_DAY = int(os.getenv("TRADOTX_PROBE_MAX_PER_DAY", "1"))              # per strategy
PROBE_MAX_OPEN_SWING = int(os.getenv("TRADOTX_PROBE_MAX_OPEN_SWING", "3"))
PROBE_TRADE_FRACTION = float(os.getenv("TRADOTX_PROBE_TRADE_FRACTION", "0.25"))   # of equity per probe

# --- Reversal agent: paper test of research idea Q1 (see reversal.py) ---
REVERSAL_ENABLED = os.getenv("TRADOTX_REVERSAL_ENABLED", "true").strip().lower() == "true"
REVERSAL_BUDGET_FRACTION = float(os.getenv("TRADOTX_REVERSAL_BUDGET_FRACTION", "0.25"))  # whole basket
REVERSAL_TOP_N = int(os.getenv("TRADOTX_REVERSAL_TOP_N", "10"))
REVERSAL_HOLD_SESSIONS = int(os.getenv("TRADOTX_REVERSAL_HOLD_SESSIONS", "5"))
REVERSAL_TRADE_AFTER = os.getenv("TRADOTX_REVERSAL_TRADE_AFTER", "15:45")  # ET; buys/sells until 15:58
REVERSAL_MIN_ORDER_USD = float(os.getenv("TRADOTX_REVERSAL_MIN_ORDER_USD", "2"))
REVERSAL_REQUIRE_EDGE = os.getenv("TRADOTX_REVERSAL_REQUIRE_EDGE", "true").strip().lower() == "true"

# --- Under-$10 movers list (Ticker Lookup tab, display only; see movers.py) ---
MOVERS_MAX_PRICE = float(os.getenv("TRADOTX_MOVERS_MAX_PRICE", "10"))
MOVERS_MIN_PRICE = float(os.getenv("TRADOTX_MOVERS_MIN_PRICE", "1"))  # skips sub-$1 penny/warrant noise
MOVERS_MIN_VOLUME = float(os.getenv("TRADOTX_MOVERS_MIN_VOLUME", "1000000"))  # shares traded today
MOVERS_REFRESH_SEC = int(os.getenv("TRADOTX_MOVERS_REFRESH_SEC", "300"))

# 24/7 crypto breakout strategy (Alpaca crypto, USD pairs). Separate budget and daily brake.
CRYPTO_ENABLED = os.getenv("TRADOTX_CRYPTO_ENABLED", "true").strip().lower() == "true"
CRYPTO_PAIRS = [p.strip() for p in os.getenv("TRADOTX_CRYPTO_PAIRS", "").split(",") if p.strip()]  # empty = all
CRYPTO_TICK_SEC = float(os.getenv("TRADOTX_CRYPTO_TICK_SEC", "10"))
CRYPTO_SCAN_INTERVAL_SEC = float(os.getenv("TRADOTX_CRYPTO_SCAN_INTERVAL_SEC", "300"))  # new 5-min bar
CRYPTO_BREAKOUT_LOOKBACK_MIN = float(os.getenv("TRADOTX_CRYPTO_BREAKOUT_LOOKBACK_MIN", "240"))
CRYPTO_MIN_DOLLAR_VOLUME = float(os.getenv("TRADOTX_CRYPTO_MIN_DOLLAR_VOLUME", "50000"))  # Alpaca venue, 24h
CRYPTO_MAX_SPREAD_PCT = float(os.getenv("TRADOTX_CRYPTO_MAX_SPREAD_PCT", "0.0025"))
CRYPTO_MIN_CHANGE_PCT = float(os.getenv("TRADOTX_CRYPTO_MIN_CHANGE_PCT", "0.01"))
CRYPTO_MAX_CHANGE_PCT = float(os.getenv("TRADOTX_CRYPTO_MAX_CHANGE_PCT", "0.25"))
CRYPTO_MIN_VOLUME_RATIO = float(os.getenv("TRADOTX_CRYPTO_MIN_VOLUME_RATIO", "1.5"))
CRYPTO_MAX_QUOTE_AGE_SEC = float(os.getenv("TRADOTX_CRYPTO_MAX_QUOTE_AGE_SEC", "10"))
CRYPTO_LIMIT_BUFFER_PCT = float(os.getenv("TRADOTX_CRYPTO_LIMIT_BUFFER_PCT", "0.0015"))
CRYPTO_BUDGET_FRACTION = float(os.getenv("TRADOTX_CRYPTO_BUDGET_FRACTION", "0.10"))
CRYPTO_MAX_POSITIONS = int(os.getenv("TRADOTX_CRYPTO_MAX_POSITIONS", "2"))
CRYPTO_MAX_TRADES_PER_DAY = int(os.getenv("TRADOTX_CRYPTO_MAX_TRADES_PER_DAY", "6"))
CRYPTO_MAX_DAILY_LOSS_PCT = float(os.getenv("TRADOTX_CRYPTO_MAX_DAILY_LOSS_PCT", "0.02"))
CRYPTO_REENTRY_COOLDOWN_MIN = float(os.getenv("TRADOTX_CRYPTO_REENTRY_COOLDOWN_MIN", "120"))
CRYPTO_STOP_PCT = float(os.getenv("TRADOTX_CRYPTO_STOP_PCT", "0.025"))
CRYPTO_STOP_LIMIT_SLIPPAGE_PCT = float(os.getenv("TRADOTX_CRYPTO_STOP_LIMIT_SLIPPAGE_PCT", "0.005"))
CRYPTO_TAKE_PROFIT_PCT = float(os.getenv("TRADOTX_CRYPTO_TAKE_PROFIT_PCT", "0.05"))
CRYPTO_LET_WINNERS_TRAIL = os.getenv("TRADOTX_CRYPTO_LET_WINNERS_TRAIL", "false").strip().lower() == "true"
CRYPTO_BREAKEVEN_TRIGGER_PCT = float(os.getenv("TRADOTX_CRYPTO_BREAKEVEN_TRIGGER_PCT", "0.02"))
CRYPTO_FEE_BUFFER_PCT = float(os.getenv("TRADOTX_CRYPTO_FEE_BUFFER_PCT", "0.005"))
CRYPTO_TRAIL_START_PCT = float(os.getenv("TRADOTX_CRYPTO_TRAIL_START_PCT", "0.03"))
CRYPTO_TRAIL_PCT = float(os.getenv("TRADOTX_CRYPTO_TRAIL_PCT", "0.015"))
CRYPTO_STOP_UPDATE_MIN_PCT = float(os.getenv("TRADOTX_CRYPTO_STOP_UPDATE_MIN_PCT", "0.0025"))
CRYPTO_MAX_HOLD_HOURS = float(os.getenv("TRADOTX_CRYPTO_MAX_HOLD_HOURS", "24"))

if ENTRY_RSI_MIN >= ENTRY_RSI_MAX:
    raise ValueError("[CRITICAL] TRADOTX_ENTRY_RSI_MIN must be lower than TRADOTX_ENTRY_RSI_MAX.")
if MAX_HOLD_DAYS < 1:
    raise ValueError("[CRITICAL] TRADOTX_MAX_HOLD_DAYS must be >= 1.")