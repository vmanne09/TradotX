import datetime as dt
from types import SimpleNamespace

import config
import engine
from alpaca.trading.client import TradingClient


class BaseBroker:
    def get_account(self):
        raise NotImplementedError()

    def get_clock(self):
        raise NotImplementedError()

    def get_all_positions(self):
        raise NotImplementedError()

    def submit_entry_order(self, symbol, current_price, atr, account_info, market_clock):
        raise NotImplementedError()

    def submit_exit_order(self, symbol, qty):
        raise NotImplementedError()

    def get_open_exit_order_symbols(self):
        return set()


class AlpacaBroker(BaseBroker):
    def __init__(self, api_key, secret_key):
        self.client = TradingClient(api_key, secret_key, paper=config.ALPACA_PAPER)

    def get_account(self):
        return self.client.get_account()

    def get_clock(self):
        return self.client.get_clock()

    def get_all_positions(self):
        return self.client.get_all_positions()

    def submit_entry_order(self, symbol, current_price, atr, account_info, market_clock):
        order_request = engine.verify_commercial_compliance(symbol, current_price, atr, account_info, market_clock)
        if order_request is None:
            return None
        submitted_order = self.client.submit_order(order_request)
        take_profit = getattr(order_request.take_profit, "limit_price", None)
        stop_loss = getattr(order_request.stop_loss, "stop_price", None)
        return SimpleNamespace(
            id=getattr(submitted_order, "id", ""),
            qty=float(getattr(order_request, "qty", 0) or 0),
            take_profit=take_profit,
            stop_loss=stop_loss,
        )

    def submit_exit_order(self, symbol, qty):
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        try:
            market_clock = self.get_clock()
            if not market_clock or not getattr(market_clock, 'is_open', False):
                time_in_force = TimeInForce.OPG
            else:
                time_in_force = TimeInForce.DAY
        except Exception:
            time_in_force = TimeInForce.DAY

        req = MarketOrderRequest(symbol=symbol, qty=round(float(qty), 4), side=OrderSide.SELL, time_in_force=time_in_force)
        return self.client.submit_order(req)

    def get_open_exit_order_symbols(self):
        from alpaca.trading.enums import OrderSide, QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        try:
            request = GetOrdersRequest(status=QueryOrderStatus.OPEN, side=OrderSide.SELL)
            open_orders = self.client.get_orders(filter=request) or []
            return {
                str(getattr(order, "symbol", "")).upper()
                for order in open_orders
                if getattr(order, "symbol", None)
            }
        except Exception:
            return set()


class RobinhoodBroker(BaseBroker):
    def __init__(self):
        try:
            import robin_stocks.robinhood as rh
        except ModuleNotFoundError as exc:
            raise RuntimeError("robin_stocks is required for Robinhood integration. Install with pip install robin-stocks.") from exc

        self.rh = rh
        if not config.ROBINHOOD_USERNAME or not config.ROBINHOOD_PASSWORD:
            raise RuntimeError("Missing Robinhood credentials. Set ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD.")

        login_kwargs = {}
        if config.ROBINHOOD_MFA_CODE:
            login_kwargs["mfa_code"] = config.ROBINHOOD_MFA_CODE
        self.rh.authentication.login(config.ROBINHOOD_USERNAME, config.ROBINHOOD_PASSWORD, store_session=True, **login_kwargs)

    def _is_market_open_et(self):
        now_utc = dt.datetime.now(dt.timezone.utc)
        now_et = now_utc - dt.timedelta(hours=4)
        if now_et.weekday() >= 5:
            return False
        market_open = now_et.replace(hour=9, minute=30, second=0, microsecond=0)
        market_close = now_et.replace(hour=16, minute=0, second=0, microsecond=0)
        return market_open <= now_et <= market_close

    def get_account(self):
        profile = self.rh.profiles.load_account_profile()
        portfolio = self.rh.profiles.load_portfolio_profile()

        equity = float(portfolio.get("equity") or profile.get("portfolio_cash") or config.BASE_CAPITAL)
        cash = float(profile.get("buying_power") or profile.get("cash_available_for_withdrawal") or 0)
        daytrade_count = int(float(profile.get("day_trade_count") or 0))
        pattern_day_trader = str(profile.get("pattern_day_trader") or "false").lower() == "true"

        return SimpleNamespace(
            equity=equity,
            cash=cash,
            daytrade_count=daytrade_count,
            pattern_day_trader=pattern_day_trader,
            trading_blocked=False,
            account_blocked=False,
            trade_suspended_by_user=False,
        )

    def get_clock(self):
        return SimpleNamespace(is_open=self._is_market_open_et())

    def get_all_positions(self):
        holdings = self.rh.account.build_holdings() or {}
        positions = []
        for symbol, details in holdings.items():
            positions.append(
                SimpleNamespace(
                    symbol=symbol,
                    qty=float(details.get("quantity") or 0),
                    current_price=float(details.get("price") or 0),
                    unrealized_pl=float(details.get("equity_change") or 0),
                )
            )
        return positions

    def submit_entry_order(self, symbol, current_price, atr, account_info, market_clock):
        plan = engine.calculate_order_plan(symbol, current_price, atr, account_info, market_clock)
        if plan is None:
            return None

        order = self.rh.orders.order_buy_market(symbol, int(plan["qty"]), timeInForce="gfd", extendedHours=False)
        return SimpleNamespace(
            id=(order or {}).get("id", ""),
            qty=float(plan["qty"]),
            take_profit=plan["take_profit"],
            stop_loss=plan["stop_loss"],
        )

    def submit_exit_order(self, symbol, qty):
        return self.rh.orders.order_sell_market(symbol, int(float(qty)), timeInForce="gfd", extendedHours=False)

    def get_open_exit_order_symbols(self):
        return set()


def create_broker(api_key, secret_key):
    if config.BROKER == "robinhood":
        return RobinhoodBroker()
    return AlpacaBroker(api_key, secret_key)
