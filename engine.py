import math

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

    if equity < 25000.00 and (pattern_day_trader or daytrade_count >= 3):
        return False

    if market_clock is not None and not bool(getattr(market_clock, "is_open", False)):
        return False

    return True


def verify_commercial_compliance(symbol: str, current_price: float, atr: float, account_info, market_clock=None) -> MarketOrderRequest:
    symbol_upper = symbol.upper()

    if not can_execute_order(account_info, market_clock):
        return None

    # 1. INSIDER TRADING FILTER ENGINE
    if symbol_upper in BLACKLISTED_TICKERS:
        print(f"[TRADOTX COMPLIANCE] Defensively blocked execution on {symbol_upper} for safety.")
        return None

    # 2. FINRA REGULATORY DAY TRADING LIMIT TRIPS
    if float(account_info.equity) < 25000.00 and account_info.daytrade_count >= 3:
        print(f"[TRADOTX COMPLIANCE] Blocked trade for {symbol_upper} to avoid Broker PDT suspension.")
        return None

    # 3. BETA SAFETY BUDGET: limit each paper-trade entry to 10% of available cash
    available_cash = float(account_info.cash)
    investment_budget = available_cash * 0.10
    
    if investment_budget < 50.00:
        print("[RISK MANAGER] Balance pool too low to safely deploy a 50% leg.")
        return None

    # 4. ATR-INSULATED NOISE CUSHIONS (2x ATR Stop-Loss / 10x ATR Profit Target)
    stop_loss_price = current_price - (atr * 2.0)
    take_profit_price = current_price + (atr * 10.0)
    shares = max(1, math.floor(investment_budget / current_price))

    # 5. ASSEMBLE SERVER BRACKET METRICS PACKET
    order_request = MarketOrderRequest(
        symbol=symbol_upper,
        qty=round(shares, 4),
        side=OrderSide.BUY,
        time_in_force=TimeInForce.DAY,
        order_class=OrderClass.BRACKET,
        take_profit=TakeProfitRequest(limit_price=round(take_profit_price, 2)),
        stop_loss=StopLossRequest(stop_price=round(stop_loss_price, 2))
    )
    return order_request