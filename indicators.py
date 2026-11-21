import pandas as pd

import config


def detect_market_regime(df: pd.DataFrame) -> str:
    if len(df) < 55:
        return "chop"

    latest_row = df.iloc[-1]
    close = float(latest_row.get("close", 0.0) or 0.0)
    ema20 = float(latest_row.get("ema20", close) or close)
    ema50 = float(latest_row.get("ema50", close) or close)

    if close >= ema50 and ema20 >= ema50:
        return "bull"
    if close <= ema50 and ema20 <= ema50:
        return "bear"
    return "chop"


def _regime_thresholds(regime: str):
    if not config.ENABLE_REGIME_SWITCH:
        return {
            "entry_rsi_min": config.ENTRY_RSI_MIN,
            "entry_rsi_max": config.ENTRY_RSI_MAX,
            "entry_rvol_min": config.ENTRY_RVOL_MIN,
            "exit_rsi_min": config.EXIT_RSI_MIN,
        }

    if regime == "bull":
        return {
            "entry_rsi_min": config.BULL_ENTRY_RSI_MIN,
            "entry_rsi_max": config.BULL_ENTRY_RSI_MAX,
            "entry_rvol_min": config.BULL_ENTRY_RVOL_MIN,
            "exit_rsi_min": config.BULL_EXIT_RSI_MIN,
        }
    if regime == "bear":
        return {
            "entry_rsi_min": config.BEAR_ENTRY_RSI_MIN,
            "entry_rsi_max": config.BEAR_ENTRY_RSI_MAX,
            "entry_rvol_min": config.BEAR_ENTRY_RVOL_MIN,
            "exit_rsi_min": config.BEAR_EXIT_RSI_MIN,
        }
    return {
        "entry_rsi_min": config.CHOP_ENTRY_RSI_MIN,
        "entry_rsi_max": config.CHOP_ENTRY_RSI_MAX,
        "entry_rvol_min": config.CHOP_ENTRY_RVOL_MIN,
        "exit_rsi_min": config.CHOP_EXIT_RSI_MIN,
    }

def calculate_technical_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Calculates RSI, Relative Volume, and Average True Range (ATR) with TradotX Core math parameters."""
    # 1. RSI Calculation Matrix
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / (loss + 1e-9)
    df['rsi'] = 100 - (100 / (1 + rs))
    
    # 2. RVOL Calculation (Institutional Tracking)
    df['volume_sma20'] = df['volume'].rolling(window=20).mean()
    df['rvol'] = df['volume'] / df['volume_sma20']
    
    # 3. ATR Calculation Matrix (Noise Dampening Shields)
    high_low = df['high'] - df['low']
    high_cp = abs(df['high'] - df['close'].shift())
    low_cp = abs(df['low'] - df['close'].shift())
    df['true_range'] = pd.concat([high_low, high_cp, low_cp], axis=1).max(axis=1)
    df['atr'] = df['true_range'].rolling(window=14).mean()

    # Trend filters for reducing knife-catch entries.
    df['ema20'] = df['close'].ewm(span=20, adjust=False).mean()
    df['ema50'] = df['close'].ewm(span=50, adjust=False).mean()
    df['rsi_delta'] = df['rsi'].diff()
    
    return df

def is_high_probability_setup(df: pd.DataFrame, regime: str | None = None, risk_mode: str = "normal") -> bool:
    """Verifies that an asset is oversold and receiving institutional buying pressure."""
    if len(df) < 30:
        return False
    latest_row = df.iloc[-1]

    rsi = float(latest_row['rsi'])
    rvol = float(latest_row['rvol'])
    close = float(latest_row['close'])
    ema20 = float(latest_row.get('ema20', close))
    ema50 = float(latest_row.get('ema50', close))
    rsi_delta = float(latest_row.get('rsi_delta', 0.0) or 0.0)

    selected_regime = regime or detect_market_regime(df)
    thresholds = _regime_thresholds(selected_regime)

    entry_rsi_min = thresholds["entry_rsi_min"]
    entry_rsi_max = thresholds["entry_rsi_max"]
    entry_rvol_min = thresholds["entry_rvol_min"]

    if risk_mode == "defensive":
        entry_rvol_min += 0.10
        entry_rsi_max = max(entry_rsi_min + 1.0, entry_rsi_max - 2.0)

    rsi_band_ok = entry_rsi_min <= rsi <= entry_rsi_max
    volume_ok = rvol >= entry_rvol_min
    uptrend_ok = (close >= ema50 and ema20 >= ema50) if config.REQUIRE_UPTREND else True
    rsi_recovery_ok = (rsi_delta >= config.RSI_RECOVERY_DELTA_MIN) if config.REQUIRE_RSI_RECOVERY else True
    return rsi_band_ok and volume_ok and uptrend_ok and rsi_recovery_ok


def is_exit_setup(df: pd.DataFrame, regime: str | None = None, risk_mode: str = "normal") -> bool:
    """Exit when momentum is overextended or participation fades after entry."""
    if len(df) < 20:
        return False
    latest_row = df.iloc[-1]
    rsi = float(latest_row['rsi'])
    rvol = float(latest_row['rvol'])
    close = float(latest_row['close'])
    ema20 = float(latest_row.get('ema20', close))

    selected_regime = regime or detect_market_regime(df)
    thresholds = _regime_thresholds(selected_regime)
    exit_rsi_min = thresholds["exit_rsi_min"]
    if risk_mode == "defensive":
        exit_rsi_min = max(45.0, exit_rsi_min - 2.0)

    momentum_exit = rsi > exit_rsi_min or rvol < config.EXIT_RVOL_MAX
    hard_profit_take = rsi > config.HARD_EXIT_RSI_MIN
    trend_break_exit = close < ema20 and rsi < 50
    return momentum_exit or hard_profit_take or trend_break_exit


def should_hold_for_profit_run(
    df: pd.DataFrame,
    entry_price: float,
    current_price: float,
    atr: float,
    peak_price: float,
) -> bool:
    """Keep holding if trade is above target and momentum remains strong above a trailing stop."""
    if not config.ALLOW_PROFIT_RUN_AFTER_TARGET:
        return False
    if entry_price <= 0:
        return False
    if len(df) < 20:
        return False

    latest = df.iloc[-1]
    rsi = float(latest.get("rsi", 0.0) or 0.0)
    rvol = float(latest.get("rvol", 0.0) or 0.0)
    ema20 = float(latest.get("ema20", current_price) or current_price)

    unrealized_pct = (current_price - entry_price) / entry_price
    if unrealized_pct < config.PROFIT_RUN_TARGET_PCT:
        return False

    atr_floor = max(float(atr or 0.0), current_price * config.MIN_ATR_PCT)
    trailing_stop = float(peak_price) - (atr_floor * config.PROFIT_RUN_TRAIL_ATR_MULTIPLIER)

    momentum_strong = rvol >= config.PROFIT_RUN_MIN_RVOL and current_price >= ema20 and rsi >= config.EXIT_RSI_MIN
    above_trailing = current_price > trailing_stop
    return momentum_strong and above_trailing

def market_stress(spy_closes: pd.Series) -> tuple[bool, float, float]:
    """(stressed, drawdown_from_60d_high, 20d_annualised_vol) from SPY daily closes up to the prior
    close. Replay over 2 years: swing entries lost money in these conditions in both halves of the
    history (geopolitical/macro shocks show up here first)."""
    closes = spy_closes.dropna()
    if len(closes) < 61:
        return False, 0.0, 0.0
    drawdown = float(closes.iloc[-1] / closes.iloc[-60:].max() - 1)
    vol = float(closes.pct_change().iloc[-20:].std() * (252 ** 0.5))
    stressed = drawdown <= -config.SWING_STRESS_DRAWDOWN_PCT or vol > config.SWING_STRESS_VOL
    return stressed, drawdown, vol
