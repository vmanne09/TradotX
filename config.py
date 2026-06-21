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

# Entry/exit signal tuning knobs.
ENTRY_RSI_MAX = float(os.getenv("TRADOTX_ENTRY_RSI_MAX", "52"))
ENTRY_RVOL_MIN = float(os.getenv("TRADOTX_ENTRY_RVOL_MIN", "1.0"))
EXIT_RSI_MIN = float(os.getenv("TRADOTX_EXIT_RSI_MIN", "60"))
EXIT_RVOL_MAX = float(os.getenv("TRADOTX_EXIT_RVOL_MAX", "0.95"))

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