import unittest
from types import SimpleNamespace

from alpaca.trading.enums import OrderSide, OrderType

import broker


def order(oid, symbol, side, otype):
    return SimpleNamespace(id=oid, symbol=symbol, side=side, order_type=otype)


class FakeClient:
    def __init__(self, orders, is_open=True):
        self.orders = list(orders)
        self.is_open = is_open
        self.cancelled = []
        self.submitted = []

    def get_orders(self, filter=None):
        symbols = getattr(filter, "symbols", None)
        return [o for o in self.orders if not symbols or o.symbol in symbols]

    def cancel_order_by_id(self, oid):
        self.cancelled.append(oid)
        self.orders = [o for o in self.orders if o.id != oid]

    def get_clock(self):
        return SimpleNamespace(is_open=self.is_open)

    def submit_order(self, req):
        self.submitted.append(req)
        return SimpleNamespace(id="exit-1")


def make_broker(client):
    b = broker.AlpacaBroker.__new__(broker.AlpacaBroker)
    b.client = client
    return b


class SwingExitTests(unittest.TestCase):
    def test_bracket_legs_are_not_pending_exits(self):
        client = FakeClient([
            order("tp", "AAPL", OrderSide.SELL, OrderType.LIMIT),
            order("sl", "AAPL", OrderSide.SELL, OrderType.STOP),
            order("buy", "MSFT", OrderSide.BUY, OrderType.MARKET),
            order("exit", "NVDA", OrderSide.SELL, OrderType.MARKET),
        ])
        self.assertEqual(make_broker(client).get_open_exit_order_symbols(), {"NVDA"})

    def test_exit_cancels_bracket_legs_first_when_market_open(self):
        client = FakeClient([
            order("tp", "AAPL", OrderSide.SELL, OrderType.LIMIT),
            order("sl", "AAPL", OrderSide.SELL, OrderType.STOP),
            order("other", "MSFT", OrderSide.SELL, OrderType.STOP),
        ])
        make_broker(client).submit_exit_order("AAPL", 3)
        self.assertEqual(sorted(client.cancelled), ["sl", "tp"])
        self.assertEqual(len(client.submitted), 1)
        self.assertEqual(client.submitted[0].side, OrderSide.SELL)

    def test_exit_keeps_protective_stop_when_market_closed(self):
        client = FakeClient([order("sl", "AAPL", OrderSide.SELL, OrderType.STOP)], is_open=False)
        make_broker(client).submit_exit_order("AAPL", 3)
        self.assertEqual(client.cancelled, [])


if __name__ == "__main__":
    unittest.main()
