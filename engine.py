import math

import config

from alpaca.trading.requests import MarketOrderRequest, StopLossRequest, TakeProfitRequest
from alpaca.trading.enums import OrderSide, TimeInForce, OrderClass

BLACKLISTED_TICKERS = ["CAT"] # Dynamic compliance guard block for Caterpillar employee protection


def can_execute_order(account_info, market_clock=None) -> bool:
    """Return True only when the account is eligible and the market is open."""
    if getattr(account_info, "trading_blocked", False):
        return False
    if getattr(account_info, "account_blocked", False):
        return False
    if getattr(account_info, "trade_suspended_by_user", False):
        return False

    equity = float(getattr(account_info, "equity", 0) or 0)
    daytrade_count = int(getattr(account_info, "daytrade_count", 0) or 0)
    pattern_day_trader = bool(getattr(account_info, "pattern_day_trader", False))

    if config.ENFORCE_PDT_RULE and equity < 25000.00 and (pattern_day_trader or daytrade_count >= 3):
        return False

    if config.ENFORCE_MARKET_HOURS and market_clock is not None and not bool(getattr(market_clock, "is_open", False)):
        return False

    return True


def can_open_new_position(open_position_count: int) -> bool:
    return int(open_position_count or 0) < max(1, config.MAX_OPEN_POSITIONS)


def can_execute_exit_order(account_info, market_clock=None) -> bool:
    """Return True when account is eligible to EXIT (less strict than entry compliance)."""
    if getattr(account_info, "trading_blocked", False):
        return False
    if getattr(account_info, "account_blocked", False):
        return False
    if getattr(account_info, "trade_suspended_by_user", False):
        return False

    # Exits are risk-reducing and should not be blocked by PDT or market-hours entry rules.
    return True


def calculate_order_plan(symbol: str, current_price: float, atr: float, account_info, market_clock=None,
                        max_notional: float | None = None):
    """max_notional caps the order's dollar size (probe trades); None keeps the normal sizing."""
    symbol_upper = symbol.upper()

    if not can_execute_order(account_info, market_clock):
        return None

    if symbol_upper in BLACKLISTED_TICKERS:
        print(f"[TRADOTX COMPLIANCE] Defensively blocked execution on {symbol_upper} for safety.")
        return None

    cash = float(getattr(account_info, "cash", 0) or 0)
    buying_power = float(getattr(account_info, "buying_power", cash) or cash)
    equity = float(getattr(account_info, "equity", config.BASE_CAPITAL) or config.BASE_CAPITAL)

    # Size entries from spendable buying power, not raw cash (raw cash can be inflated by short proceeds).
    spendable_capital = max(0.0, min(cash if cash > 0 else buying_power, buying_power))
    budget_by_cash = spendable_capital * config.ENTRY_BUDGET_FRACTION
    budget_by_symbol_limit = equity * config.MAX_SYMBOL_EXPOSURE_PCT
    investment_budget = min(budget_by_cash, budget_by_symbol_limit)
    if investment_budget < config.MIN_ENTRY_BUDGET_DOLLARS:
        print(f"[RISK MANAGER] Balance pool too low to deploy a ${config.MIN_ENTRY_BUDGET_DOLLARS:,.2f} minimum entry budget.")
        return None

    stop_loss_price = current_price * (1.0 - config.EXIT_INITIAL_STOP_PCT)
    take_profit_price = current_price * (1.0 + config.EXIT_TAKE_PROFIT_PCT)

    capital_reference = equity
    if not config.COMPOUND_WITH_EQUITY:
        capital_reference = config.BASE_CAPITAL
    target_weekly_pnl = capital_reference * config.TARGET_WEEKLY_RETURN_PCT

    expected_profit_per_share = max(0.01, take_profit_price - current_price)
    shares_by_target = max(1, math.floor(target_weekly_pnl / expected_profit_per_share))
    shares_by_budget = max(1, math.floor(investment_budget / current_price))
    shares = max(1, min(shares_by_target, shares_by_budget))
    if max_notional is not None:
        cap = math.floor(max_notional / current_price) if current_price > 0 else 0
        if cap < 1:
            return None  # one share costs more than the cap
        shares = min(shares, cap)

    return {
        "symbol": symbol_upper,
        "qty": round(shares, 4),
        "take_profit": round(take_profit_price, 2),
        "stop_loss": round(stop_loss_price, 2),
        "target_weekly_pnl": round(target_weekly_pnl, 2),
    }


def verify_commercial_compliance(symbol: str, current_price: float, atr: float, account_info, market_clock=None,
                                 max_notional: float | None = None) -> MarketOrderRequest:
    plan = calculate_order_plan(symbol, current_price, atr, account_info, market_clock, max_notional)
    if plan is None:
        return None

    # Assemble bracket order packet for Alpaca.
    order_request = MarketOrderRequest(
        symbol=plan["symbol"],
        qty=plan["qty"],
        side=OrderSide.BUY,
        time_in_force=TimeInForce.DAY,
        order_class=OrderClass.BRACKET,
        take_profit=TakeProfitRequest(limit_price=plan["take_profit"]),
        stop_loss=StopLossRequest(stop_price=plan["stop_loss"])
    )
    return order_request