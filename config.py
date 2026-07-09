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

if ENTRY_RSI_MIN >= ENTRY_RSI_MAX:
    raise ValueError("[CRITICAL] TRADOTX_ENTRY_RSI_MIN must be lower than TRADOTX_ENTRY_RSI_MAX.")
if MAX_HOLD_DAYS < 1:
    raise ValueError("[CRITICAL] TRADOTX_MAX_HOLD_DAYS must be >= 1.")