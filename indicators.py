import pandas as pd

import config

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
    
    return df

def is_high_probability_setup(df: pd.DataFrame) -> bool:
    """Verifies that an asset is oversold and receiving institutional buying pressure."""
    if len(df) < 20:
        return False
    latest_row = df.iloc[-1]
    return latest_row['rsi'] < config.ENTRY_RSI_MAX and latest_row['rvol'] > config.ENTRY_RVOL_MIN


def is_exit_setup(df: pd.DataFrame) -> bool:
    """Exit when momentum is overextended or participation fades after entry."""
    if len(df) < 20:
        return False
    latest_row = df.iloc[-1]
    return latest_row['rsi'] > config.EXIT_RSI_MIN or latest_row['rvol'] < config.EXIT_RVOL_MAX