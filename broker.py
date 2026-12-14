from types import SimpleNamespace

import config
import engine
from alpaca.trading.client import TradingClient


class AlpacaBroker:
    def __init__(self, api_key, secret_key):
        self.client = TradingClient(api_key, secret_key, paper=config.ALPACA_PAPER)

    def get_account(self):
        return self.client.get_account()

    def get_clock(self):
        return self.client.get_clock()

    def get_all_positions(self):
        return self.client.get_all_positions()

    def submit_entry_order(self, symbol, current_price, atr, account_info, market_clock, max_notional=None):
        order_request = engine.verify_commercial_compliance(symbol, current_price, atr, account_info, market_clock,
                                                            max_notional)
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

    def submit_exit_order(self, symbol, qty, position_side=None):
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest

        qty_value = float(qty or 0)
        qty_abs = round(abs(qty_value), 4)
        if qty_abs <= 0:
            raise ValueError(f"Invalid exit quantity for {symbol}: {qty}")

        side_hint = str(position_side or "").strip().lower()
        if side_hint == "short" or qty_value < 0:
            order_side = OrderSide.BUY
        else:
            order_side = OrderSide.SELL

        try:
            market_clock = self.get_clock()
            market_is_open = bool(market_clock and getattr(market_clock, 'is_open', False))
        except Exception:
            market_is_open = False

        # Bracket stop/target legs reserve the shares, so a market exit would be rejected
        # until they're cancelled. Only do this while the market is open, so a position
        # is never left without its protective stop overnight.
        if market_is_open:
            self._cancel_protective_legs(symbol)

        # Outside market hours, DAY is generally the most permissive queued order type.
        tif_candidates = [TimeInForce.DAY] if market_is_open else [TimeInForce.DAY, TimeInForce.OPG]

        last_exc = None
        for tif in tif_candidates:
            try:
                req = MarketOrderRequest(symbol=symbol, qty=qty_abs, side=order_side, time_in_force=tif)
                return self.client.submit_order(req)
            except Exception as exc:
                last_exc = exc

        raise last_exc or RuntimeError(f"Exit submission failed for {symbol}")

    def _open_orders(self, symbols=None):
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        request = GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=symbols)
        return self.client.get_orders(filter=request) or []

    def _cancel_protective_legs(self, symbol):
        import time
        from alpaca.trading.enums import OrderSide

        def sell_legs():
            return [o for o in self._open_orders([symbol]) if o.side == OrderSide.SELL]

        legs = sell_legs()
        for order in legs:
            self.client.cancel_order_by_id(order.id)
        for _ in range(20):
            if not legs or not sell_legs():
                return
            time.sleep(0.1)

    def get_open_exit_order_symbols(self):
        """Symbols with a standalone exit already working.

        Only market SELL orders count. Bracket stop/target legs are resting protection,
        not an exit in progress; counting them made the swing strategy skip every
        bracket position's breakeven, timeout and signal exits.
        """
        from alpaca.trading.enums import OrderSide, OrderType

        try:
            return {
                str(order.symbol).upper()
                for order in self._open_orders()
                if order.symbol and order.side == OrderSide.SELL and order.order_type == OrderType.MARKET
            }
        except Exception:
            return set()


def create_broker(api_key, secret_key):
    return AlpacaBroker(api_key, secret_key)
