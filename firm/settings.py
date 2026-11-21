"""Firm-wide settings. Every value can be overridden with a TRADOTX_FIRM_* environment variable."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from datetime import time


def _env(name: str, default):
    raw = os.getenv(f"TRADOTX_FIRM_{name.upper()}")
    if raw is None or raw == "":
        return default
    if isinstance(default, bool):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(default, int):
        return int(raw)
    if isinstance(default, float):
        return float(raw)
    if isinstance(default, time):
        hh, mm = raw.strip().split(":")
        return time(int(hh), int(mm))
    if isinstance(default, tuple):
        return tuple(s.strip().upper() for s in raw.split(",") if s.strip())
    return raw


DEFAULT_FALLBACK_UNIVERSE = (
    # Liquid, high-volume names that usually have enough intraday range to day-trade.
    "SPY", "QQQ", "IWM", "AAPL", "MSFT", "NVDA", "AMD", "TSLA", "META", "AMZN",
    "GOOGL", "NFLX", "AVGO", "MU", "PLTR", "COIN", "SMCI", "UBER", "SHOP", "SOFI",
    "INTC", "BAC", "XOM", "MARA", "RIOT", "HOOD", "ARM", "CRWD", "SNOW", "DKNG",
)


@dataclass
class FirmSettings:
    # --- Capital & goal -------------------------------------------------------
    starting_capital: float = 1000.0
    # Stretch goal. Reaching it LOCKS the day (no new entries). It never increases size.
    daily_goal_pct: float = 0.05

    # --- Risk desk -------------------------------------------------------------
    risk_per_trade_pct: float = 0.01        # max $ lost if a stop is hit = 1% of equity
    max_daily_loss_pct: float = 0.02        # halt new entries for the day at -2%
    max_position_pct: float = 0.50          # one position can use at most 50% of equity
    max_open_positions: int = 3
    max_trades_per_day: int = 6
    max_consecutive_losses: int = 3         # halt after 3 losers in a row
    reward_risk: float = 2.0                # take-profit at 2R
    min_stop_pct: float = 0.004             # stops tighter than 0.4% are noise -> widen
    max_stop_pct: float = 0.04              # stops wider than 4% -> skip trade
    symbol_cooldown_minutes: int = 60       # after a stop-out, leave that symbol alone

    # --- Session timing (US/Eastern) ------------------------------------------
    opening_range_minutes: int = 15
    no_entry_before: time = time(9, 45)
    no_entry_after: time = time(15, 0)
    flatten_at: time = time(15, 50)
    bar_minutes: int = 5

    # --- Research / universe ---------------------------------------------------
    universe_size: int = 12
    min_price: float = 5.0
    max_price: float = 600.0
    min_avg_daily_volume: float = 1_000_000
    min_atr_pct: float = 0.02               # needs at least ~2% daily range to be worth it
    fallback_universe: tuple = DEFAULT_FALLBACK_UNIVERSE
    blacklist: tuple = ("CAT",)
    use_market_filter: bool = True          # skip new longs while SPY trades below its VWAP
    market_symbol: str = "SPY"

    # --- Strategy desk ---------------------------------------------------------
    enable_orb: bool = True
    enable_vwap_reclaim: bool = True
    orb_min_rvol: float = 1.5               # breakout bar volume vs average bar volume today
    vwap_min_rvol: float = 1.2

    # --- Compliance / account --------------------------------------------------
    # Cash account: purchases per day cannot exceed start-of-day settled cash
    # (sale proceeds settle T+1, so they cannot be reused the same day).
    cash_account_mode: bool = True
    allow_short: bool = False

    # --- Execution -------------------------------------------------------------
    slippage_pct: float = 0.0005            # used by the simulator
    commission_per_share: float = 0.0

    # --- Plumbing --------------------------------------------------------------
    db_path: str = "tradotx_firm.db"
    data_feed: str = "iex"
    live_trading: bool = False              # False = log decisions only, send nothing
    paper: bool = True

    @classmethod
    def from_env(cls, **overrides) -> "FirmSettings":
        base = cls()
        values = {f.name: _env(f.name, getattr(base, f.name)) for f in fields(cls)}
        values.update(overrides)
        settings = cls(**values)
        settings.validate()
        return settings

    def validate(self) -> None:
        if not (0 < self.risk_per_trade_pct <= 0.05):
            raise ValueError("risk_per_trade_pct must be between 0 and 5%.")
        if not (0 < self.max_daily_loss_pct <= 0.20):
            raise ValueError("max_daily_loss_pct must be between 0 and 20%.")
        if self.max_daily_loss_pct < self.risk_per_trade_pct:
            raise ValueError("max_daily_loss_pct must be >= risk_per_trade_pct.")
        if not (0 < self.max_position_pct <= 1.0):
            raise ValueError("max_position_pct must be in (0, 1]. No leverage in this firm.")
        if self.no_entry_before >= self.no_entry_after or self.no_entry_after >= self.flatten_at:
            raise ValueError("Session times must satisfy no_entry_before < no_entry_after < flatten_at.")
        if self.reward_risk <= 0:
            raise ValueError("reward_risk must be positive.")
